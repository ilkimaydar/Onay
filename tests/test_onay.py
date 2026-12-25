"""python -m pytest tests: the notice against the statement itself. After every write of somebody else the proposed statement runs on a copy of the database; a preview holds exactly as long as this
gives the same rows with the same old and new values as at the start. Statements, tables and writes are drawn by hypothesis, NULL among the values. Every class of preview
that the log alone decides is compared with a new run of the whole preview."""
import random
import re
import sqlite3
import tempfile

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from onay import Approvals, Plan, Refused
from onay.hosts import SQLiteHost, Watch

COLUMNS = ["id", "owner", "status", "votes"]
SCHEMA = {"bug": ("id", COLUMNS)}
OWNER, STATUS, VOTES = ["Ann", "Ben", None], ["open", "closed"], [0, 1, 2, 3, 5, None]

quoted = lambda v: "NULL" if v is None else repr(v)
simple = st.one_of(st.sampled_from(["owner = 'Ann'", "owner <> 'Ben'", "owner IS NULL", "status = 'open'", "status LIKE 'clo%'", "votes BETWEEN 1 AND 3", "votes IS NOT NULL", "id % 2 = 0"]),
                   st.integers(0, 5).map(lambda n: f"votes > {n}"), st.lists(st.integers(1, 12), min_size=1, max_size=4, unique=True).map(lambda v: f"id IN ({', '.join(map(str, v))})"))
conditions = st.recursive(simple, lambda c: st.one_of(st.tuples(c, st.sampled_from(["AND", "OR"]), c).map(lambda t: f"({t[0]} {t[1]} {t[2]})"), c.map(lambda x: f"NOT ({x})")), max_leaves=4)
wholes = st.one_of(conditions, st.sampled_from(["votes = (SELECT MAX(votes) FROM bug)", "votes = (SELECT MIN(votes) FROM bug WHERE status = 'open') AND status = 'open'", "votes > (SELECT AVG(votes) FROM bug)"]))
changes = st.sampled_from(["owner = 'Eda'", "status = 'closed'", "votes = votes + 1", "votes = 0, status = 'open'", "owner = NULL", "votes = CASE WHEN status = 'open' THEN 9 ELSE votes END"])
statements = st.one_of(st.tuples(changes, wholes).map(lambda t: f"UPDATE bug SET {t[0]} WHERE {t[1]}"), wholes.map(lambda w: f"DELETE FROM bug WHERE {w}"))


def effect(db, sql):
    """what the statement would do now, as a preview lists it: for every row that it touches the key, the old values of the columns that it names, and the new values of those that it sets.
    With an average, whose inputs no row shows, only the key and the columns that are set are listed"""
    copy = sqlite3.connect(":memory:", isolation_level=None)
    db.backup(copy)
    copy.execute("CREATE TEMP TABLE touched(id, o1, o2, o3, n1, n2, n3)")
    copy.execute("CREATE TEMP TRIGGER u AFTER UPDATE ON main.bug BEGIN INSERT INTO touched VALUES (OLD.id, OLD.owner, OLD.status, OLD.votes, NEW.owner, NEW.status, NEW.votes); END")
    copy.execute("CREATE TEMP TRIGGER d AFTER DELETE ON main.bug BEGIN INSERT INTO touched VALUES (OLD.id, OLD.owner, OLD.status, OLD.votes, 0, 0, 0); END")
    copy.execute(sql)
    named = [c in (sql.split(" WHERE ")[0] if "AVG" in sql else re.sub(r"\(SELECT.*?\)", "", sql)) for c in COLUMNS[1:]]
    is_set = [f"{c} = " in sql.split(" WHERE ")[0] for c in COLUMNS[1:]]
    rows = {(r[0], *(v for v, n in zip(r[1:4], named) if n), *(v for v, n in zip(r[4:], is_set) if n)) for r in copy.execute("SELECT * FROM touched")}
    after = copy.execute("SELECT * FROM bug ORDER BY id").fetchall()
    copy.close()
    return rows, after


def somebody_writes(g, db, start):
    """one transaction of up to three writes; now and then a row is put back as it was at the start"""
    db.execute("BEGIN")
    for _ in range(g.randint(1, 3)):
        k = g.randint(1, 12)
        what = g.randrange(5)
        if what == 0:
            db.execute("DELETE FROM bug WHERE id = ?", (k,))
        elif what == 1:
            db.execute("INSERT OR REPLACE INTO bug VALUES (?,?,?,?)", (k, g.choice(OWNER), g.choice(STATUS), g.choice(VOTES)))
        elif what == 2:
            db.execute("INSERT OR REPLACE INTO bug VALUES (?,?,?,?)", g.choice(start))
        else:
            column, values = g.choice([("owner", OWNER), ("status", STATUS), ("votes", VOTES)])
            db.execute(f"UPDATE bug SET {column} = ? WHERE id = ?", (g.choice(values), k))
    db.execute("COMMIT")


@settings(max_examples=60, deadline=None)
@given(st.lists(statements, min_size=1, max_size=3), st.integers(0, 2**32 - 1))
def test_the_notice_comes_exactly_when_the_effect_changes(proposed, seed):
    g = random.Random(seed)
    start = [(i, g.choice(OWNER), g.choice(STATUS), g.choice(VOTES)) for i in range(1, 11)]
    with tempfile.TemporaryDirectory() as folder:
        path = folder + "/a.db"
        others = sqlite3.connect(path, isolation_level=None)
        others.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, votes INTEGER)")
        others.executemany("INSERT INTO bug VALUES (?,?,?,?)", start)
        desk = Approvals(path, SCHEMA)
        shown = {desk.propose(sql)[0]: (sql, effect(others, sql)[0]) for sql in proposed}
        assert list(shown) == [str(k) for k in range(1, len(proposed) + 1)]
        says = dict.fromkeys(shown, True)
        for _ in range(12):
            somebody_writes(g, others, start)
            says.update(desk.news())
            for p, (sql, at_first) in shown.items():
                assert says[p] == (effect(others, sql)[0] == at_first), sql
                assert desk.look(p)["holds"] == says[p]
        p, (sql, at_first) = next(iter(shown.items()))                    # the approval writes what was shown, or nothing
        now, after = effect(others, sql)
        before = others.execute("SELECT * FROM bug ORDER BY id").fetchall()
        assert desk.approve(p) == (now == at_first)
        assert others.execute("SELECT * FROM bug ORDER BY id").fetchall() == (after if now == at_first else before)
        desk.leave()
        assert [n for n, in others.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")] == ["bug"]
        desk.db.close()
        others.close()


TWO = {"bug": ("id", ["id", "owner", "status", "votes"]), "person": ("id", ["id", "name"])}
CLASSES = {"UPDATE bug SET votes = votes + 1 WHERE votes < 3": "row", "DELETE FROM bug WHERE NOT (votes > 1) OR status IS NULL": "row", "DELETE FROM bug WHERE owner = 'Ann' ORDER BY votes, id LIMIT 2": "first",
           "UPDATE bug SET status = 'closed' WHERE status = 'open' ORDER BY votes DESC LIMIT 2": "first", "DELETE FROM bug ORDER BY owner DESC, votes, id DESC LIMIT 1": "first", "DELETE FROM bug LIMIT 0": "first",
           "DELETE FROM bug WHERE votes = (SELECT MIN(votes) FROM bug WHERE status = 'open') AND status = 'open'": "extreme",
           "DELETE FROM bug WHERE votes = (SELECT MAX(votes) FROM bug)": "extreme", "DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 1)": "lookup",
           "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id < 3)": "chain", "UPDATE bug SET votes = 0 WHERE owner NOT IN (SELECT name FROM person)": "chain",
           "DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner)": "chain",
           "DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b JOIN person p ON b.owner = p.name WHERE b.votes > 1) OR status = 'closed'": "chain", "INSERT INTO bug (id, owner, status, votes) VALUES (2, 'Cy', 'open', 1)": "row"}
bugs = st.tuples(st.sampled_from(OWNER), st.sampled_from([*STATUS, None]), st.sampled_from([0, 1, 2, 3, None]))
writes = st.one_of(st.tuples(st.just("bug"), st.integers(1, 4), st.one_of(st.none(), bugs)), st.tuples(st.just("person"), st.integers(1, 3), st.one_of(st.none(), st.sampled_from(OWNER).map(lambda n: (n,)))))


@settings(max_examples=250, deadline=None)
@given(st.lists(st.sampled_from(sorted(CLASSES)), min_size=1, max_size=3, unique=True), st.lists(writes, max_size=6), st.lists(writes, min_size=1, max_size=8), st.booleans())
def test_every_class_of_preview_equals_brute_force(proposed, before, after, old_rows_too):
    """the watcher reads changed rows only; the slow answer computes the whole preview again after every write. With the old rows in the log one number per preview is enough"""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript("PRAGMA recursive_triggers = ON; CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, votes INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT);")

    def write(table, key, row):
        db.execute(f"DELETE FROM {table} WHERE id = ?", (key,))
        if row is not None:
            db.execute(f"INSERT INTO {table} VALUES (?{', ?' * len(row)})", (key, *row))
    for w in before:
        write(*w)
    host = SQLiteHost(db, TWO, old_rows_too)
    for table in TWO:
        host.govern(table)
    slow = lambda sql: sorted(Plan(sql, TWO).preview(host.run)[0], key=repr)
    watch, shown = Watch(host, sums=old_rows_too), {}
    for number, sql in enumerate(proposed):
        plan = Plan(sql, TWO)
        assert plan.exact and plan.cls == CLASSES[sql]
        watch.add(number, plan, plan.preview(host.run)[1])
        shown[number] = sql, slow(sql)
    for k, w in enumerate(after):
        if k == 3 and len(shown) > 1:                                     # nobody waits for this one any more; the others go on
            watch.drop(0)
            del shown[0]
        write(*w)
        watch.step()
        for number, (sql, at_first) in shown.items():
            assert watch.open[number][2].holds == (slow(sql) == at_first), (sql, w)


@pytest.mark.parametrize("words", [["none.db", "{"], ["none.db", '{"bug": ["id", ["id"]]}'], ["none.db"]])
def test_the_command_refuses_what_it_cannot_serve(words, monkeypatch, capsys):
    from onay.__main__ import main
    monkeypatch.setattr("sys.argv", ["onay", *words])
    with pytest.raises(SystemExit) as stop:
        main()
    assert stop.value.code == 2 and "error" in capsys.readouterr().err


@pytest.mark.parametrize("sql", ["UPDATE bug SET votes = RANDOM()", "DELETE FROM bug WHERE RANDOM() > 0", "SELECT * FROM bug", "DROP TABLE bug", "UPDATE pet SET owner = 'Ann'"])
def test_a_statement_that_cannot_be_previewed_is_refused(sql):
    with pytest.raises((Refused, ValueError)):
        Plan(sql, SCHEMA)


def test_the_self_test_passes():
    from onay import selftest
    assert selftest.main() == 0
