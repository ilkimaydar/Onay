"""The listing of a preview against what the database itself does.

The oracle is SQLite: the statement is run on a copy of the database with RETURNING, and for ORDER BY ... LIMIT the rows are asked
from SQLite with the same order. The listing must name exactly these rows and show their new values. Further down, many open previews
are watched at once and compared after every change with previews computed again from the tables. At the end: every way of writing
ORDER BY and LIMIT is either followed as SQLite reads it or refused, never read in part."""
import os, sqlite3, sys, time

import pytest
from hypothesis import given, settings, strategies as st

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, "..")]
from watch.hosts import SQLiteHost, Watch
from watch.plan import Down, Plan, Refused

S = {"bug": ("id", ["id", "owner", "status", "prio"]), "person": ("id", ["id", "name", "gone"])}
DDL = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT);"
QUICK = settings(max_examples=60, deadline=None, derandomize=True, database=None)

bug_row = st.tuples(st.sampled_from(["ann", "ben", None]), st.sampled_from(["open", "done", None]), st.sampled_from([0, 1, 2, 3, None]))
person_row = st.tuples(st.sampled_from(["ann", "ben", "cy", None]), st.sampled_from([0, 1]))
bugs_ = st.dictionaries(st.integers(1, 6), bug_row, max_size=6)
persons_ = st.dictionaries(st.sampled_from([-1, 1, 2, 3]), person_row, max_size=4)


def database(bugs, persons):
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript(DDL)
    db.executemany("INSERT INTO bug VALUES (?,?,?,?)", [(k, *v) for k, v in sorted(bugs.items())])
    db.executemany("INSERT INTO person VALUES (?,?,?)", [(k, *v) for k, v in sorted(persons.items())])
    return db


def runner(db):
    return lambda q, a=(): db.execute(q, a).fetchall()


def copy_of(db):
    c = sqlite3.connect(":memory:", isolation_level=None); db.backup(c); return c


def brute_force_effect(db, sql):
    """SQLite runs the statement on a copy: {key: the row it returns} (new values for UPDATE, the removed row for DELETE)"""
    return {r[0]: r for r in copy_of(db).execute(sql + " RETURNING id, owner, status, prio").fetchall()}


def target_rows(rows):
    """listing rows of the target table (rows that only report a looked-up value begin with a text label)"""
    return [r for r in rows if not (isinstance(r[0], str) and r[0].endswith(" of row"))]


# statement, class
STATEMENTS = [
    ("UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'", "row"),
    ("UPDATE bug SET prio = prio + 1, status = 'x' WHERE prio < 2 OR owner IS NULL", "row"),
    ("DELETE FROM bug WHERE NOT (prio > 1) OR status IS NULL", "row"),
    ("DELETE FROM bug", "row"),
    ("UPDATE bug SET owner = status", "row"),
    ("DELETE FROM bug AS b WHERE b.prio = 1 AND (b.owner = 'ann' AND b.status = 'open')", "row"),
    ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 1)", "lookup"),
    ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = -1)", "lookup"),
    ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE -1 = id)", "chain"),      # a signed number on the left goes the general way
    ("UPDATE bug SET owner = (SELECT name FROM person WHERE 2 = id) WHERE owner = 'ann'", "lookup"),
    ("DELETE FROM bug WHERE prio = (SELECT gone FROM person WHERE id = 3)", "lookup"),
    ("UPDATE bug SET owner = (SELECT owner FROM bug WHERE id = 1) WHERE status = 'open'", "lookup"),      # the same table twice
    ("DELETE FROM bug WHERE owner IN (SELECT owner FROM bug WHERE status = 'done')", "chain"),
    ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", "extreme"),
    ("UPDATE bug SET prio = prio + 1 WHERE prio = (SELECT MAX(prio) FROM bug)", "extreme"),
    ("DELETE FROM bug WHERE (SELECT MIN(prio) FROM bug) = prio", "extreme"),
    ("UPDATE bug SET owner = 'z' WHERE prio = (SELECT MAX(prio) FROM bug WHERE status = 'open') AND status = 'open'", "extreme"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id < 3)", "chain"),
    ("UPDATE bug SET prio = 0 WHERE owner NOT IN (SELECT name FROM person)", "chain"),
    ("DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner)", "chain"),
    ("DELETE FROM bug WHERE EXISTS (SELECT 1 FROM person p WHERE bug.owner = p.name AND p.gone = 1)", "chain"),
    ("DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b JOIN person p ON b.owner = p.name WHERE b.prio > 1) OR status = 'done'", "chain"),
    ("DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b, person p WHERE b.owner = p.name AND p.gone = 1)", "chain"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id IN (SELECT id FROM person WHERE gone = 1))", "chain"),
    ("DELETE FROM bug WHERE owner IN (SELECT p.name FROM person p JOIN person q ON q.id = p.id JOIN bug b ON b.id = q.id WHERE q.gone = 0 AND b.status = 'open')", "chain"),
    ("DELETE FROM bug WHERE status = 'done' AND owner = (SELECT name FROM person WHERE gone = 1 AND id = 2)", "chain"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM person GROUP BY name)", "reads"),
    ("UPDATE bug SET prio = (SELECT COUNT(*) FROM person) WHERE owner = 'ann'", "reads"),
    ("DELETE FROM bug WHERE prio > (SELECT AVG(prio) FROM bug)", "reads"),
    ("UPDATE bug SET owner = p.name FROM person p WHERE p.id = bug.prio AND p.name IS NOT NULL", "reads"),
]


@pytest.mark.parametrize("sql,cls", STATEMENTS)
@QUICK
@given(bugs=bugs_, persons=persons_)
def test_listing_against_brute_force(sql, cls, bugs, persons):
    db = database(bugs, persons)
    plan = Plan(sql, S); assert plan.cls == cls and plan.exact == (cls != "reads")
    rows, parts = plan.preview(runner(db))
    effect = brute_force_effect(db, sql)
    listed = target_rows(rows)
    assert sorted(r[0] for r in listed) == sorted(effect), (sql, bugs, persons)
    if sql.startswith("UPDATE"):                                       # the new values that the approver sees
        cols = [c for c, _ in plan.sets]
        for r in listed:
            if cls == "reads":                                         # key, then old and new value of every changed column
                old = db.execute(f"SELECT {', '.join(cols)} FROM bug WHERE id = ?", (r[0],)).fetchone()
                assert r[1::2] == old, (sql, r)
                new = dict(zip(cols, r[2::2]))
            else:
                names = parts[-1].names; new = {c: r[1 + names.index(c + " new")] for c in cols}
            assert new == {c: effect[r[0]][S["bug"][1].index(c)] for c in cols}, (sql, r)
    # the statement that runs after approval changes the same rows in the same way
    a, b = copy_of(db), copy_of(db); a.execute(sql); b.execute(plan.final(rows))
    assert a.execute("SELECT * FROM bug ORDER BY id").fetchall() == b.execute("SELECT * FROM bug ORDER BY id").fetchall()


ORDERS = ["", "ORDER BY prio", "ORDER BY prio DESC", "ORDER BY owner DESC, prio", "ORDER BY status, prio DESC", "ORDER BY prio DESC, status DESC"]


@settings(max_examples=250, deadline=None, derandomize=True, database=None)
@given(bugs=bugs_, order=st.sampled_from(ORDERS), n=st.integers(0, 7), cond=st.sampled_from(["", "WHERE owner = 'ann'", "WHERE prio < 3"]), update=st.booleans())
def test_first_rows_against_brute_force(bugs, order, n, cond, update):
    db = database(bugs, {})
    sql = f"{'UPDATE bug SET status = 3' if update else 'DELETE FROM bug'} {cond} {order} LIMIT {n}"
    plan = Plan(sql, S); assert plan.cls == "first"
    rows, parts = plan.preview(runner(db))
    by = (order[len("ORDER BY "):] + ", " if order else "") + "id"
    want = [r[0] for r in db.execute(f"SELECT id FROM bug {cond} ORDER BY {by} LIMIT {n}")]            # the brute force answer of SQLite
    assert [r[0] for r in rows] == want, (sql, bugs)
    assert sorted(parts[0].shown) == sorted(want)
    b = copy_of(db); b.execute(plan.final(rows))
    changed = {r[0] for r in db.execute("SELECT * FROM bug")} ^ {r[0] for r in b.execute("SELECT * FROM bug")} if not update else \
        {r[0] for r in b.execute("SELECT id FROM bug WHERE status = '3'")}
    assert changed == set(want)


# ---- many previews, one watcher

WATCHED = [
    "UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'",
    "DELETE FROM bug WHERE owner = 'ann' ORDER BY prio DESC LIMIT 2",
    "DELETE FROM bug ORDER BY prio, status DESC LIMIT 1",
    "DELETE FROM bug WHERE prio = (SELECT MIN(prio) FROM bug)",
    "DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 1)",
    "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1)",
    "DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person p WHERE p.name = bug.owner AND p.gone = 0)",
    "INSERT INTO bug (id, owner) VALUES (2, 'cy'), (5, 'cy')",
    "INSERT INTO bug VALUES (3, 'cy', 'open', 1)",
    "DELETE FROM bug AS b WHERE b.status = 'done'",
    "DELETE FROM bug AS b WHERE b.prio > 0 ORDER BY b.prio LIMIT 2",
    "UPDATE bug SET prio = prio + 1 WHERE prio < 3 ORDER BY prio LIMIT 2",
    "DELETE FROM bug ORDER BY prio LIMIT 0",
    "UPDATE bug SET owner = (SELECT owner FROM bug WHERE id = 1) WHERE status = 'open'",
    "UPDATE bug SET owner = 'x' WHERE prio = (SELECT MAX(prio) FROM bug)",
    "DELETE FROM bug WHERE owner IN (SELECT name FROM person GROUP BY name)",
    "UPDATE bug SET prio = (SELECT COUNT(*) FROM person) WHERE status = 'open'",
]

change = st.one_of(st.tuples(st.just("bug"), st.integers(1, 6), st.one_of(st.none(), bug_row)),
                   st.tuples(st.just("person"), st.sampled_from([1, 2, 3]), st.one_of(st.none(), person_row)))


def write(db, table, key, new):
    if new is None:
        db.execute(f"DELETE FROM {table} WHERE id = ?", (key,))
    elif db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (key,)).fetchone():
        db.execute(f"UPDATE {table} SET " + ", ".join(f"{c} = ?" for c in S[table][1][1:]) + " WHERE id = ?", (*new, key))
    else:
        db.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(S[table][1]))})", (key, *new))


def brute_force_preview(db, sql):
    return sorted(Plan(sql, S).preview(runner(db))[0], key=repr)


@settings(max_examples=150, deadline=None, derandomize=True, database=None)
@given(bugs=bugs_, persons=persons_, sqls=st.lists(st.sampled_from(WATCHED), min_size=2, max_size=5, unique=True),
       changes=st.lists(change, min_size=1, max_size=8), way=st.sampled_from(["together", "apart", "sums"]))
def test_many_previews_against_brute_force(bugs, persons, sqls, changes, way):
    db = database(bugs, persons)
    host = SQLiteHost(db, S, old=way == "sums")
    for t in S:
        host.govern(t)
    watch = Watch(host, sums=way == "sums", together=way == "together")
    shown, plans = {}, {}
    for pid, sql in enumerate(sqls):
        plans[pid] = Plan(sql, S); rows, parts = plans[pid].preview(host.run)
        watch.add(pid, plans[pid], parts); shown[pid] = sorted(rows, key=repr)
    for t in S:
        host.pos[t] = host.position(t)
    holds = {pid: True for pid in shown}
    for i, (table, key, new) in enumerate(changes):
        if i == len(changes) // 2 and len(shown) > 2:                  # one preview is withdrawn half way
            gone = min(shown); watch.drop(gone); del shown[gone], holds[gone]
        write(db, table, key, new)
        said = watch.step()
        assert said == {pid: watch.open[pid][2].holds for pid in shown if watch.open[pid][2].holds != holds[pid]}
        for pid in shown:
            holds[pid] = watch.open[pid][2].holds
            same = brute_force_preview(db, sqls[pid]) == shown[pid]
            if plans[pid].exact:
                assert holds[pid] == same, (sqls[pid], table, key, new, way)
            else:
                assert same or not holds[pid], ("a change was missed", sqls[pid], table, key, new, way)
    for pid in list(shown):
        watch.drop(pid)
    assert not watch.open and not any(watch.by.values()) and watch.step() == {}


def test_withdrawn_preview_leaves_no_trace():
    db = database({1: ("ann", "open", 1), 2: ("ben", "open", 2)}, {})
    host = SQLiteHost(db, S); host.govern("bug"); host.govern("person")
    watch = Watch(host, together=True)
    plan = Plan("DELETE FROM bug WHERE owner = 'ann'", S); _, parts = plan.preview(host.run)
    watch.add("a", plan, parts)
    write(db, "bug", 2, ("ann", "open", 2)); assert watch.step() == {"a": False}
    assert ("a", 0) in watch.lists["bug"][2]                            # the key that now differs is watched
    watch.drop("a")
    assert watch.open == {} and watch.by["bug"] == {} and not any(watch.lists["bug"].values())


def test_running_the_inner_selections():
    db = database({1: ("ann", "open", 1), 2: ("ben", "open", 2)}, {1: ("ann", 1), 2: ("ben", 0), 3: ("cy", 1)})
    plan = Plan("DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1)", S)
    assert [runner(db)(q) for q in plan.inner()] == [[(1, "ann"), (3, "cy")]]
    rows, parts = plan.preview(runner(db))
    assert rows == [("person.name of row", 1, "ann"), ("person.name of row", 3, "cy"), (1, "ann")]
    assert [p.table for p in parts] == ["person", "bug"] and parts[0].shown == {1: ("ann",), 3: ("cy",)}
    assert Plan("DELETE FROM bug WHERE prio = 1", S).inner() == [] and Plan("DELETE FROM bug WHERE owner IN (SELECT name FROM person GROUP BY name)", S).inner() == []


def test_empty_inner_selection():
    db = database({1: ("ann", "open", 1)}, {1: ("ann", 0)})
    for sql, want in [("DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1)", []),
                      ("DELETE FROM bug WHERE owner NOT IN (SELECT name FROM person WHERE gone = 1)", [1]),
                      ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 9)", []),
                      ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug WHERE owner = 'zed') AND owner = 'zed'", [])]:
        assert [r[0] for r in target_rows(Plan(sql, S).preview(runner(db))[0])] == want, sql


def test_insert_lists_the_keys_that_are_taken():
    db = database({2: ("ann", "open", 1), 4: ("ben", "done", 2)}, {})
    plan = Plan("INSERT INTO bug (owner, id) VALUES ('cy', 2), ('cy', 3), ('cy', 4)", S)
    rows, parts = plan.preview(runner(db))
    assert plan.cls == "row" and sorted(r[0] for r in rows) == [2, 4] and parts[0].shown == {2: (), 4: ()}
    assert Plan("INSERT INTO bug VALUES (7, 'a', 'b', 1)", S).preview(runner(db))[0] == []
    with pytest.raises(Refused, match="key of the new row"):
        Plan("INSERT INTO bug (owner) VALUES ('cy')", S).preview(runner(db))
    p = Plan("INSERT INTO bug (id, owner) SELECT id + 10, name FROM person", S)
    assert p.cls == "reads" and p.why == "rows computed from a query"


@pytest.mark.parametrize("sql,cls,why", [
    ("DELETE FROM bug WHERE n < 1", "row", "row condition"),
    ("DELETE FROM bug ORDER BY prio LIMIT 1", "first", "first rows in an order"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM person) LIMIT 1", "reads", "first rows and a subquery"),
    ("UPDATE bug SET owner = p.name FROM person p WHERE p.id = bug.id", "reads", "join"),
    ("DELETE FROM bug WHERE id IN (SELECT id FROM (SELECT id, ROW_NUMBER() OVER (ORDER BY prio) AS r FROM bug) WHERE r = 1)", "reads", "window"),
    ("DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b LEFT JOIN person p ON p.name = b.owner)", "reads", "join"),
    ("UPDATE bug SET prio = (SELECT COUNT(*) FROM person)", "reads", "totals of other rows"),
    ("UPDATE bug SET prio = (SELECT COUNT(*) FROM person) WHERE prio IN (SELECT MAX(id) FROM person)", "reads", "rows of other tables or groups"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM person GROUP BY name)", "reads", "rows of other tables or groups"),
    ("DELETE FROM bug WHERE prio IN (SELECT MAX(id) FROM person GROUP BY gone)", "reads", "rows of other tables or groups"),
    ("DELETE FROM bug WHERE prio = (SELECT MAX(id) FROM person)", "reads", "totals of other rows"),
    ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 1)", "lookup", "value of one given row"),
    ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id > 1)", "chain", "rows found by inner selections"),
    ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", "extreme", "rows at the largest or smallest value"),
])
def test_class_and_reason(sql, cls, why):
    schema = {"bug": ("id", ["id", "owner", "status", "prio", "n"]), "person": S["person"]}
    plan = Plan(sql, schema)
    assert (plan.cls, plan.why) == (cls, why)


@pytest.mark.parametrize("sql,why", [
    ("DELETE FROM bug; DELETE FROM bug", "one UPDATE"),
    ("", "one UPDATE"),
    ("UPDATE bug SET owner = 'a' WHERE prio < random()", "changes by itself"),
    ("UPDATE bug SET owner = CURRENT_TIMESTAMP", "changes by itself"),
    ("UPDATE bug SET owner = datetime('now')", "changes by itself"),
    ("UPDATE bug SET owner = 'a' WHERE status < date('NOW', '-1 day')", "changes by itself"),
    ("UPDATE bug SET (owner, status) = ('a', 'b')", "SET form"),
    ("UPDATE bug SET nothing = 1", "unknown column"),
    ("UPDATE bug SET id = 7", "key itself"),
    ("DELETE FROM nothing", "unknown table"),
])
def test_refused_with_reason(sql, why):
    with pytest.raises(Refused, match=why):
        Plan(sql, S)


def test_fixed_dates_are_allowed():
    for sql in ("DELETE FROM bug WHERE status < date('2026-01-01')", "DELETE FROM bug WHERE prio = strftime('%H', '2026-01-01 03:00')", "UPDATE BUG SET Owner = 'a'"):
        assert Plan(sql, S).cls == "row"
    assert Plan("UPDATE BUG SET Owner = 'a'", S).sets[0][0] == "owner" and Plan("UPDATE BUG SET Owner = 'a'", S).table == "bug"


def test_turned_order():
    assert Down(2) == Down(2) and not Down(2) == Down(3) and Down(3) < Down(2) and Down(2) > Down(3) and Down(2) <= Down(2) and Down(3) <= Down(2) and not Down(2) < Down(2)
    assert [d.v for d in sorted(Down(v) for v in (1, 3, 2, 3))] == [3, 3, 2, 1]
    assert (Down(1), 5) < (Down(1), 6)                                   # equal values leave the choice to the next entry


def test_time_of_the_newest_change_over_two_tables():
    db = database({1: ("ann", "open", 1)}, {1: ("ann", 0)})
    host = SQLiteHost(db, S, stamp=True)
    for t in S:
        host.govern(t)
    assert host.last_stamp() is None
    write(db, "person", 1, ("ben", 0)); time.sleep(0.02); write(db, "bug", 1, ("ben", "open", 1))
    for t in S:
        host.pos[t] = host.position(t)
    times = {t: host.run(f"SELECT _at FROM _log_{t}")[0][0] for t in S}
    assert host.last_stamp() == max(times.values()) == times["bug"] > times["person"]
    assert SQLiteHost(db, S).last_stamp() is None and host.written("bug", 0) == [1] and host.written("bug", host.pos["bug"]) == []


def test_columns_with_their_own_collation_are_refused():
    db = sqlite3.connect(":memory:", isolation_level=None); db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT COLLATE NOCASE)")
    with pytest.raises(ValueError, match="collation"):
        SQLiteHost(db, {"bug": ("id", ["id", "owner"])}).govern("bug")


def test_change_of_a_key_is_a_removal_and_a_new_row():
    db = database({1: ("ann", "open", 1), 2: ("ben", "open", 2)}, {})
    host = SQLiteHost(db, S, old=True); host.govern("bug"); host.govern("person")
    db.execute("UPDATE bug SET id = 9 WHERE id = 1")
    assert db.execute("SELECT _key, _new, _old, old_owner, owner FROM _log_bug ORDER BY seq").fetchall() == [(1, 0, 1, "ann", None), (9, 1, 0, None, "ann")]
    assert host.run(f"SELECT * FROM {host.newest('bug')}", (0,)) == [(9, "ann", "open", 1)]
    assert host.run(f"SELECT * FROM {host.oldest('bug')}", (0,)) == [(1, "ann", "open", 1)]


# ---- ORDER BY and LIMIT: followed as SQLite reads them, or refused

ROWS = {1: ("b", "x", 3), 2: ("A", "x", None), 3: ("c", "x", 1), 4: ("a", "x", 2), 5: ("B", "x", 5)}


# ORDER BY, LIMIT, the keys in the order of the listing (worked out by hand)
FOLLOWED = [
    ("ORDER BY prio", "LIMIT 2", [2, 3]),                          # NULL is the smallest value
    ("ORDER BY prio NULLS LAST", "LIMIT 2", [3, 4]),
    ("ORDER BY prio DESC", "LIMIT 2", [5, 1]),
    ("ORDER BY prio DESC NULLS FIRST", "LIMIT 2", [2, 5]),
    ("ORDER BY prio", "LIMIT -1", [2, 3, 4, 1, 5]),                # a negative LIMIT is no bound
    ("ORDER BY prio DESC NULLS FIRST", "LIMIT -7", [2, 5, 1, 4, 3]),
    ("", "LIMIT -1", [1, 2, 3, 4, 5]),
    ("ORDER BY prio", "LIMIT 0, 2", [2, 3]),                       # offset 0 and a negative offset leave nothing out
    ("ORDER BY prio", "LIMIT -3, 2", [2, 3]),
    ("ORDER BY prio", "LIMIT (2)", [2, 3]),
    ("ORDER BY prio", "LIMIT +2", [2, 3]),
    ("ORDER BY prio", "LIMIT - 0", []),
    ("ORDER BY lower(owner)", "LIMIT 2", [2, 4]),
    ("ORDER BY max(prio, 2)", "LIMIT 2", [3, 4]),                  # max of two values is no total: rows 3 and 4 give 2, row 2 gives NULL
]


@pytest.mark.parametrize("order,limit,want", FOLLOWED)
def test_forms_that_are_followed(order, limit, want):
    db = database(ROWS, {})
    sql = f"DELETE FROM bug {order} {limit}"
    plan = Plan(sql, S); rows, _ = plan.preview(runner(db))
    oracle = [r[0] for r in db.execute(f"SELECT id FROM bug {order + ', id' if order else 'ORDER BY id'} {limit}")]      # SQLite's own reading of the tail
    if order == "ORDER BY max(prio, 2)":
        assert oracle == [2, 3]                                    # row 2: max(NULL, 2) is NULL, the smallest value
        want = oracle
    assert [r[0] for r in rows] == oracle == want
    b = copy_of(db); b.execute(plan.final(rows))
    assert [r[0] for r in b.execute("SELECT id FROM bug ORDER BY id")] == sorted(set(ROWS) - set(want))


@pytest.mark.parametrize("sql,why", [
    ("DELETE FROM bug ORDER BY prio LIMIT 2 OFFSET 1", "OFFSET"),
    ("DELETE FROM bug ORDER BY prio LIMIT 1, 2", "OFFSET"),
    ("UPDATE bug SET prio = 0 ORDER BY prio LIMIT 2 OFFSET 0", "OFFSET"),
    ("DELETE FROM bug OFFSET 1", "OFFSET"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM person) LIMIT 1, 2", "OFFSET"),
    ("DELETE FROM bug ORDER BY prio LIMIT 1+1", "whole number"),
    ("DELETE FROM bug ORDER BY prio LIMIT ?", "whole number"),
    ("DELETE FROM bug ORDER BY prio LIMIT '2'", "whole number"),
    ("DELETE FROM bug ORDER BY prio LIMIT 2.0", "whole number"),
    ("DELETE FROM bug ORDER BY prio LIMIT ALL", "whole number"),
    ("DELETE FROM bug ORDER BY prio FETCH FIRST 2 ROWS ONLY", "whole number"),
    ("DELETE FROM bug ORDER BY owner COLLATE NOCASE LIMIT 2", "COLLATE"),
    ("DELETE FROM bug ORDER BY lower(owner COLLATE RTRIM) DESC LIMIT 2", "COLLATE"),
    ("DELETE FROM bug ORDER BY 1 LIMIT 2", "column number"),
    ("DELETE FROM bug ORDER BY prio, (2) LIMIT 2", "column number"),
    ("UPDATE bug SET owner = p.name FROM person p WHERE p.id = bug.id ORDER BY bug.prio LIMIT 1", "FROM or USING"),
])
def test_forms_that_are_refused(sql, why):
    with pytest.raises(Refused, match=why):
        Plan(sql, S).preview(runner(database(ROWS, {})))


@pytest.mark.parametrize("term", ["max(prio)", "count(*)", "total(prio)", "group_concat(owner)", "nothing"])
def test_an_order_that_the_database_does_not_take_is_refused(term):
    plan = Plan(f"DELETE FROM bug ORDER BY {term} LIMIT 2", S)
    with pytest.raises(Refused, match="ORDER BY"):
        plan.preview(runner(database(ROWS, {})))


def test_parse_errors_without_an_offset_are_not_renamed():
    with pytest.raises(Exception) as e:
        Plan("DELETE FROM bug WHERE (SELECT 1 OFFSET", S)
    assert not isinstance(e.value, Refused)


MIXED = [None, 0, 1, 2, 2.5, -1, "1x", "a", "B", b"", b"a"]          # a column of SQLite may hold values of every kind
mixed_row = st.tuples(st.sampled_from([None, "ann", "Ben", "ben", "a b"]), st.sampled_from(["x", None]), st.sampled_from(MIXED))
TERMS = ["prio", "prio DESC", "prio NULLS LAST", "prio DESC NULLS FIRST", "owner", "owner DESC NULLS FIRST, prio", "status NULLS LAST, prio DESC", "coalesce(prio, owner) DESC"]


@settings(max_examples=400, deadline=None, derandomize=True, database=None)
@given(bugs=st.dictionaries(st.integers(1, 6), mixed_row, max_size=6), order=st.sampled_from(TERMS), n=st.integers(-2, 7),
       cond=st.sampled_from(["", "WHERE owner IS NOT NULL", "WHERE prio IS NOT 1"]), update=st.booleans())
def test_first_rows_of_mixed_values_against_brute_force(bugs, order, n, cond, update):
    db = database(bugs, {})
    sql = f"{'UPDATE bug SET status = 3' if update else 'DELETE FROM bug'} {cond} ORDER BY {order} LIMIT {n}"
    plan = Plan(sql, S); rows, parts = plan.preview(runner(db))
    want = [r[0] for r in db.execute(f"SELECT id FROM bug {cond} ORDER BY {order}, id LIMIT {n}")]            # the brute force answer of SQLite
    assert [r[0] for r in rows] == want, (sql, bugs)
    b = copy_of(db); b.execute(plan.final(rows))
    left = {r[0] for r in b.execute("SELECT id FROM bug" + (" WHERE status IS NOT '3'" if update else ""))}
    assert left == set(bugs) - set(want)


@settings(max_examples=150, deadline=None, derandomize=True, database=None)
@given(bugs=st.dictionaries(st.integers(1, 6), mixed_row, max_size=6),
       sqls=st.lists(st.sampled_from([f"DELETE FROM bug ORDER BY {t} LIMIT {n}" for t in TERMS[:6] for n in (-1, 1, 3)]
                                     + ["DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", "DELETE FROM bug WHERE prio = (SELECT MIN(prio) FROM bug)"]), min_size=2, max_size=4, unique=True),
       changes=st.lists(st.tuples(st.integers(1, 6), st.one_of(st.none(), mixed_row)), min_size=1, max_size=8), way=st.sampled_from(["together", "apart", "sums"]))
def test_watching_orders_with_nulls_and_mixed_values(bugs, sqls, changes, way):
    db = database(bugs, {})
    host = SQLiteHost(db, S, old=way == "sums")
    for t in S:
        host.govern(t)
    watch = Watch(host, sums=way == "sums", together=way == "together")
    shown = {}
    for sql in sqls:
        plan = Plan(sql, S); rows, parts = plan.preview(host.run); watch.add(sql, plan, parts); shown[sql] = rows
    for t in S:
        host.pos[t] = host.position(t)
    for key, new in changes:
        write(db, "bug", key, new); watch.step()
        for sql in sqls:
            now = Plan(sql, S).preview(runner(db))[0]
            same = sorted(now, key=repr) == sorted(shown[sql], key=repr)
            assert watch.open[sql][2].holds == same, (sql, key, new, way)


@pytest.mark.parametrize("sql,want", [
    ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", [4]),          # a blob is larger than every text,
    ("DELETE FROM bug WHERE prio = (SELECT MIN(prio) FROM bug)", [1]),          # a text larger than every number
    ("UPDATE bug SET status = 'y' WHERE prio = (SELECT MAX(prio) FROM bug WHERE id < 4) AND id < 4", [2]),
])
def test_largest_and_smallest_of_mixed_values(sql, want):
    db = database({1: ("a", "x", 3), 2: ("b", "x", "zz"), 3: ("c", "x", None), 4: ("d", "x", b"a")}, {})
    plan = Plan(sql, S); rows, _ = plan.preview(runner(db))
    assert plan.cls == "extreme" and [r[0] for r in rows] == want == sorted(brute_force_effect(db, sql))


@pytest.mark.parametrize("cond,cls", [("", "first"), ("WHERE owner IN (SELECT name FROM person GROUP BY name)", "reads")])
def test_limit_without_order_takes_the_rows_by_key(cond, cls):
    """any n rows would do; the service fixes them by the order of the keys, not by the order in which the table holds them"""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript("CREATE TABLE t(name TEXT PRIMARY KEY, owner TEXT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT);")
    db.executemany("INSERT INTO t VALUES (?, 'x')", [("c",), ("a",), ("b",)]); db.execute("INSERT INTO person VALUES (1, 'x', 0)")
    assert db.execute(f"SELECT name FROM t NOT INDEXED {cond} LIMIT 1").fetchall() == [("c",)]          # the order in which the table holds them
    plan = Plan(f"DELETE FROM t {cond} LIMIT 1", {"t": ("name", ["name", "owner"]), "person": S["person"]}); assert plan.cls == cls
    rows, _ = plan.preview(runner(db)); assert [r[0] for r in rows] == ["a"]
    db.execute(plan.final(rows)); assert db.execute("SELECT name FROM t ORDER BY name").fetchall() == [("b",), ("c",)]


def rewritten(cond, order, limit):
    """what SQLite does with ORDER BY ... LIMIT in a DELETE: first the keys, then the rows of these keys"""
    return f"DELETE FROM bug WHERE id IN (SELECT id FROM bug {cond} {order + ', id' if order else 'ORDER BY id'} {limit})"


@settings(max_examples=150, deadline=None, derandomize=True, database=None)
@given(bugs=bugs_, persons=persons_, n=st.integers(-1, 4), order=st.sampled_from(["", "ORDER BY prio", "ORDER BY prio DESC NULLS FIRST"]),
       cond=st.sampled_from(["WHERE owner IN (SELECT name FROM person)", "WHERE prio >= (SELECT MIN(prio) FROM bug)",
                             "WHERE prio = (SELECT MAX(prio) FROM bug b WHERE b.owner = bug.owner)"]))
def test_first_rows_with_a_subquery_can_be_committed(bugs, persons, n, order, cond):
    db = database(bugs, persons)
    plan = Plan(f"DELETE FROM bug {cond} {order} LIMIT {n}", S); assert plan.cls == "reads"
    rows, _ = plan.preview(runner(db))
    a, b = copy_of(db), copy_of(db); a.execute(rewritten(cond, order, f"LIMIT {n}")); b.execute(plan.final(rows))
    left = a.execute("SELECT * FROM bug ORDER BY id").fetchall()
    assert b.execute("SELECT * FROM bug ORDER BY id").fetchall() == left
    assert sorted(r[0] for r in rows) == sorted(set(bugs) - {r[0] for r in left})


def test_service_approves_and_refuses_statements_with_limit(tmp_path):
    from watch.service import Approvals
    f = str(tmp_path / "s.db"); o = sqlite3.connect(f, isolation_level=None); o.executescript(DDL)
    o.executemany("INSERT INTO bug VALUES (?,?,?,?)", [(k, *v) for k, v in ROWS.items()]); o.execute("INSERT INTO person VALUES (1, 'a', 0)")
    a = Approvals(f, S)
    p, _ = a.propose("DELETE FROM bug ORDER BY prio NULLS LAST LIMIT 1")
    q, _ = a.propose("DELETE FROM bug WHERE owner IN (SELECT name FROM person) ORDER BY prio LIMIT 1")
    assert [r[0] for r in a.look(p)["listing"]] == [3] and [r[0] for r in a.look(q)["listing"]] == [4]
    assert a.approve(q) is True and a.approve(p) is True
    assert [r[0] for r in o.execute("SELECT id FROM bug ORDER BY id")] == [1, 2, 5]
    with pytest.raises(Refused, match="OFFSET"):
        a.propose("DELETE FROM bug ORDER BY prio LIMIT 1 OFFSET 1")
    assert list(a.watch.open) == []
