"""ORDER BY ... LIMIT, in every way of writing it: the preview follows it as SQLite reads it, or refuses the statement. It never lists a part of the rows that the
statement would change, or other rows. The answer to compare with is SQLite's own: the same ORDER BY and LIMIT in a SELECT of the keys.
The last test holds the planner of the package against the one that ran in the experiments (study/code), on the statements of their random test."""
import importlib.util
import os
import random
import sqlite3

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from onay import Approvals, Plan, Refused
from onay.hosts import SQLiteHost, Watch

S = {"bug": ("id", ["id", "owner", "status", "prio"]), "person": ("id", ["id", "name", "gone"])}
DDL = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT);"
ROWS = {1: ("b", "x", 3), 2: ("A", "x", None), 3: ("c", "x", 1), 4: ("a", "x", 2), 5: ("B", "x", 5)}


def database(bugs, persons=()):
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript(DDL)
    db.executemany("INSERT INTO bug VALUES (?,?,?,?)", [(k, *v) for k, v in sorted(bugs.items())])
    db.executemany("INSERT INTO person VALUES (?,?,?)", [(k, *v) for k, v in sorted(dict(persons).items())])
    return db


def runner(db):
    return lambda q, a=(): db.execute(q, a).fetchall()


def copy_of(db):
    c = sqlite3.connect(":memory:", isolation_level=None)
    db.backup(c)
    return c


def keys(db, where=""):
    return [r[0] for r in db.execute(f"SELECT id FROM bug {where} ORDER BY id")]


# ORDER BY, LIMIT, the keys in the order of the listing (worked out by hand)
FOLLOWED = [
    ("ORDER BY prio", "LIMIT 2", [2, 3]),                               # NULL is the smallest value
    ("ORDER BY prio NULLS LAST", "LIMIT 2", [3, 4]),
    ("ORDER BY prio DESC", "LIMIT 2", [5, 1]),
    ("ORDER BY prio DESC NULLS FIRST", "LIMIT 2", [2, 5]),
    ("ORDER BY prio", "LIMIT -1", [2, 3, 4, 1, 5]),                     # a negative LIMIT is no bound
    ("ORDER BY prio DESC NULLS FIRST", "LIMIT -7", [2, 5, 1, 4, 3]),
    ("", "LIMIT -1", [1, 2, 3, 4, 5]),
    ("ORDER BY prio", "LIMIT 0, 2", [2, 3]),                            # offset 0 and a negative offset leave nothing out
    ("ORDER BY prio", "LIMIT -3, 2", [2, 3]),
    ("ORDER BY prio", "LIMIT (2)", [2, 3]),
    ("ORDER BY prio", "LIMIT - 0", []),
    ("ORDER BY lower(owner)", "LIMIT 2", [2, 4]),
    ("ORDER BY max(prio, 2)", "LIMIT 2", [2, 3]),                       # max of two values is no total; with NULL it gives NULL
]


@pytest.mark.parametrize("order,limit,want", FOLLOWED)
def test_forms_that_are_followed(order, limit, want):
    db = database(ROWS)
    plan = Plan(f"DELETE FROM bug {order} {limit}", S)
    rows, _ = plan.preview(runner(db))
    sqlite_says = [r[0] for r in db.execute(f"SELECT id FROM bug {order + ', id' if order else 'ORDER BY id'} {limit}")]
    assert [r[0] for r in rows] == sqlite_says == want
    b = copy_of(db)
    b.execute(plan.final(rows))
    assert keys(b) == sorted(set(ROWS) - set(want))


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
    ("DELETE FROM bug ORDER BY max(prio) LIMIT 2", "ORDER BY"),          # what SQLite itself does not take
    ("DELETE FROM bug ORDER BY count(*) LIMIT 2", "ORDER BY"),
    ("DELETE FROM bug ORDER BY total(prio) LIMIT 2", "ORDER BY"),
    ("DELETE FROM bug ORDER BY group_concat(owner) LIMIT 2", "ORDER BY"),
    ("DELETE FROM bug ORDER BY nothing LIMIT 2", "ORDER BY"),
])
def test_forms_that_are_refused(sql, why):
    with pytest.raises(Refused, match=why):
        Plan(sql, S).preview(runner(database(ROWS)))


MIXED = [None, 0, 1, 2, 2.5, -1, "1x", "a", "B", b"", b"a"]              # a column of SQLite may hold values of every kind
mixed_row = st.tuples(st.sampled_from([None, "ann", "Ben", "ben", "a b"]), st.sampled_from(["x", None]), st.sampled_from(MIXED))
TERMS = ["prio", "prio DESC", "prio NULLS LAST", "prio DESC NULLS FIRST", "owner", "owner DESC NULLS FIRST, prio", "status NULLS LAST, prio DESC", "coalesce(prio, owner) DESC"]


@settings(max_examples=400, deadline=None)
@given(bugs=st.dictionaries(st.integers(1, 6), mixed_row, max_size=6), order=st.sampled_from(TERMS), n=st.integers(-2, 7),
       cond=st.sampled_from(["", "WHERE owner IS NOT NULL", "WHERE prio IS NOT 1"]), update=st.booleans())
def test_first_rows_of_mixed_values_against_brute_force(bugs, order, n, cond, update):
    db = database(bugs)
    sql = f"{'UPDATE bug SET status = 3' if update else 'DELETE FROM bug'} {cond} ORDER BY {order} LIMIT {n}"
    plan = Plan(sql, S)
    rows, _ = plan.preview(runner(db))
    want = [r[0] for r in db.execute(f"SELECT id FROM bug {cond} ORDER BY {order}, id LIMIT {n}")]
    assert [r[0] for r in rows] == want, (sql, bugs)
    b = copy_of(db)
    b.execute(plan.final(rows))
    assert set(keys(b, "WHERE status IS NOT '3'" if update else "")) == set(bugs) - set(want)


@settings(max_examples=150, deadline=None)
@given(bugs=st.dictionaries(st.integers(1, 6), mixed_row, max_size=6),
       sqls=st.lists(st.sampled_from([f"DELETE FROM bug ORDER BY {t} LIMIT {n}" for t in TERMS[:6] for n in (-1, 1, 3)]
                                     + ["DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", "DELETE FROM bug WHERE prio = (SELECT MIN(prio) FROM bug)"]), min_size=2, max_size=4, unique=True),
       changes=st.lists(st.tuples(st.integers(1, 6), st.one_of(st.none(), mixed_row)), min_size=1, max_size=8), way=st.sampled_from(["together", "apart", "sums"]))
def test_the_notice_for_orders_with_nulls_and_mixed_values(bugs, sqls, changes, way):
    db = database(bugs)
    host = SQLiteHost(db, S, old=way == "sums")
    for t in S:
        host.govern(t)
    watch = Watch(host, sums=way == "sums", together=way == "together")
    shown = {}
    for sql in sqls:
        plan = Plan(sql, S)
        rows, parts = plan.preview(host.run)
        watch.add(sql, plan, parts)
        shown[sql] = sorted(rows, key=repr)
    for t in S:
        host.pos[t] = host.position(t)
    for key, new in changes:
        db.execute("DELETE FROM bug WHERE id = ?", (key,))
        if new is not None:
            db.execute("INSERT INTO bug VALUES (?,?,?,?)", (key, *new))
        watch.step()
        for sql in sqls:
            assert watch.open[sql][2].holds == (sorted(Plan(sql, S).preview(runner(db))[0], key=repr) == shown[sql]), (sql, key, new, way)


@pytest.mark.parametrize("sql,want", [
    ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", [4]),          # a blob is larger than every text,
    ("DELETE FROM bug WHERE prio = (SELECT MIN(prio) FROM bug)", [1]),          # a text larger than every number
    ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug WHERE id < 4) AND id < 4", [2]),
])
def test_largest_and_smallest_of_mixed_values(sql, want):
    db = database({1: ("a", "x", 3), 2: ("b", "x", "zz"), 3: ("c", "x", None), 4: ("d", "x", b"a")})
    plan = Plan(sql, S)
    rows, _ = plan.preview(runner(db))
    b = copy_of(db)
    b.execute(sql)
    assert plan.cls == "extreme" and [r[0] for r in rows] == want == sorted(set(keys(db)) - set(keys(b)))


@settings(max_examples=150, deadline=None)
@given(bugs=st.dictionaries(st.integers(1, 6), st.tuples(st.sampled_from(["ann", "ben", None]), st.sampled_from(["open", None]), st.sampled_from([0, 1, 2, 3, None])), max_size=6),
       persons=st.dictionaries(st.sampled_from([1, 2, 3]), st.tuples(st.sampled_from(["ann", "ben", "cy", None]), st.sampled_from([0, 1])), max_size=3),
       n=st.integers(-1, 4), order=st.sampled_from(["", "ORDER BY prio", "ORDER BY prio DESC NULLS FIRST"]),
       cond=st.sampled_from(["WHERE owner IN (SELECT name FROM person)", "WHERE prio >= (SELECT MIN(prio) FROM bug)", "WHERE prio = (SELECT MAX(prio) FROM bug b WHERE b.owner = bug.owner)"]))
def test_first_rows_with_a_subquery_can_be_committed(bugs, persons, n, order, cond):
    db = database(bugs, persons)
    plan = Plan(f"DELETE FROM bug {cond} {order} LIMIT {n}", S)
    assert plan.cls == "reads"
    rows, _ = plan.preview(runner(db))
    # what SQLite does with ORDER BY ... LIMIT in a DELETE: first the keys, then the rows of these keys
    a, b = copy_of(db), copy_of(db)
    a.execute(f"DELETE FROM bug WHERE id IN (SELECT id FROM bug {cond} {order + ', id' if order else 'ORDER BY id'} LIMIT {n})")
    b.execute(plan.final(rows))
    assert keys(a) == keys(b) and sorted(r[0] for r in rows) == sorted(set(bugs) - set(keys(a)))


def test_the_service_approves_and_refuses_statements_with_limit(tmp_path):
    f = str(tmp_path / "s.db")
    o = sqlite3.connect(f, isolation_level=None)
    o.executescript(DDL)
    o.executemany("INSERT INTO bug VALUES (?,?,?,?)", [(k, *v) for k, v in ROWS.items()])
    o.execute("INSERT INTO person VALUES (1, 'a', 0)")
    a = Approvals(f, S)
    p, _ = a.propose("DELETE FROM bug ORDER BY prio NULLS LAST LIMIT 1")
    q, _ = a.propose("DELETE FROM bug WHERE owner IN (SELECT name FROM person) ORDER BY prio LIMIT 1")
    assert [r[0] for r in a.look(p)["listing"]] == [3] and [r[0] for r in a.look(q)["listing"]] == [4]
    assert a.approve(q) is True and a.approve(p) is True
    assert keys(o) == [1, 2, 5]
    for sql in ("DELETE FROM bug ORDER BY prio LIMIT 1 OFFSET 1", "DELETE FROM bug ORDER BY max(prio) LIMIT 1"):
        with pytest.raises(Refused):
            a.propose(sql)
    assert list(a.watch.open) == [] and keys(o) == [1, 2, 5]
    a.leave()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_statements_of_the_experiments_are_previewed_as_by_the_planner_that_ran():
    """study/code/watch is the code of the experiments, unchanged. On the statements of their random test both planners must give the same class, listing, parts, bounds and final statement.
    One difference is meant: where a selection that is used as one value returns several rows, SQLite takes one of them, and the package leaves the choice to the database (class reads).
    There both have to list the same rows of the table and run the same statement"""
    ran = load("ran_exact", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "study", "code", "exp", "run_exact.py"))
    assert ran.Plan is not Plan
    r, classes, several = random.Random(0), set(), 0
    for _ in range(3000):
        sql = ran.statement(r)
        db = sqlite3.connect(":memory:", isolation_level=None)
        db.executescript("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner VARCHAR, status VARCHAR, prio INTEGER, n INTEGER); CREATE TABLE person(id INTEGER PRIMARY KEY, name VARCHAR, gone INTEGER);")
        db.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [ran.bug(r, k) for k in r.sample(range(1, 13), r.randrange(0, 10))])
        db.executemany("INSERT INTO person VALUES (?,?,?)", [(k, r.choice(ran.OWN), r.randrange(2)) for k in r.sample((1, 2, 3), 2)])
        new, old = Plan(sql, ran.SCHEMA), ran.Plan(sql, ran.SCHEMA)
        assert (new.cls, new.why, new.exact) == (old.cls, old.why, old.exact), sql
        (rows, parts), (rows_ran, parts_ran) = new.preview(runner(db)), old.preview(runner(db))
        if new.cls != old.cls:
            assert (new.cls, old.cls, new.why) == ("reads", "chain", "a selection used as one value has several"), sql
            assert sorted(x[0] for x in rows) == sorted(x[0] for x in rows_ran if not isinstance(x[0], str)), sql     # the others name a recorded value
            assert new.final(rows) == old.final(rows_ran), sql
            several += 1
            continue
        assert rows == rows_ran, sql
        assert [(p.table, p.names, p.exprs, p.where, p.shown) for p in parts] == [(p.table, p.names, p.exprs, p.where, p.shown) for p in parts_ran], sql
        for p, q in zip(parts, parts_ran):
            every = db.execute(p.select(p.table)).fetchall()
            assert [p.bound is None or p.bound(x) for x in every] == [q.bound is None or q.bound(x) for x in every], sql
        assert new.final(rows) == old.final(rows_ran), sql
        classes.add(new.cls)
    assert classes == {"row", "first", "extreme", "lookup", "chain", "reads"} and 0 < several < 300
