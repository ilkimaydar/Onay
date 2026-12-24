"""planner, watchers and both theorems on cases that are easy to read, and random ones"""
import collections, itertools, os, random, sqlite3, sys
import pytest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "exp"), os.path.join(HERE, "..", "..", "theory"), os.path.join(HERE, "..", "theory")]
pytest.importorskip("sqlglot")
from hypothesis import given, settings, strategies as st
from watch.plan import Plan, Refused
from watch.hosts import SQLiteHost, Watch
import check_criteria as cc

S = {"bug": ("id", ["id", "owner", "status", "prio", "n"]), "person": ("id", ["id", "name", "gone"])}


def fresh(old=False):
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, n INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT);")
    db.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [(1, "ann", "open", 1, 0), (2, "ann", "open", 2, 1), (3, "ann", "done", 3, 2), (4, "ben", "open", 1, 3), (5, "ann", "open", None, 4), (6, "ann", "open", 3, 5)])
    db.execute("INSERT INTO person VALUES (7, 'ann', 0)"); h = SQLiteHost(db, S, old); [h.govern(t) for t in S]; return db, h


def open_(db, h, sql, old=False):
    w = Watch(h, sums=old); p = Plan(sql, S); rows, parts = p.preview(h.run)
    for t in S: h.pos[t] = h.position(t)
    w.add(1, p, parts); return w, rows


@pytest.mark.parametrize("old", [False, True])
def test_running_example(old):
    db, h = fresh(old); w, rows = open_(db, h, "UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'", old); assert [r[0] for r in rows] == [1, 2, 5, 6]
    db.execute("UPDATE bug SET n = 99 WHERE id = 1"); assert w.step() == {}                                    # a column nobody was shown
    db.execute("UPDATE bug SET status = 'done' WHERE id = 2"); assert w.step() == {1: False}                   # one bug is closed
    if not old: assert w.open[1][2].diff == {(0, 2): None}
    db.execute("INSERT INTO bug VALUES (9, 'ann', 'open', 1, 1)"); assert w.step() == {} and not w.open[1][2].holds       # a new one: still four rows, but other ones
    db.execute("DELETE FROM bug WHERE id = 9"); db.execute("UPDATE bug SET status = 'open' WHERE id = 2"); assert w.step() == {1: True}      # both undone: it holds again


def test_first_rows_need_no_table():
    db, h = fresh(); w, rows = open_(db, h, "DELETE FROM bug WHERE owner = 'ann' ORDER BY n LIMIT 2"); assert [r[0] for r in rows] == [1, 2]
    db.execute("UPDATE bug SET n = 7 WHERE id = 3"); assert w.step() == {}                                     # behind the last listed row
    db.execute("INSERT INTO bug VALUES (8, 'ann', 'open', 1, 1)"); assert w.step() == {}                       # same n, larger key: behind row 2
    db.execute("UPDATE bug SET n = -1 WHERE id = 6"); assert w.step() == {1: False}                            # overtakes


def test_rows_at_the_maximum():
    db, h = fresh(); w, rows = open_(db, h, "DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)"); assert [r[0] for r in rows] == [3, 6]
    db.execute("UPDATE bug SET prio = 2 WHERE id = 1"); assert w.step() == {}
    db.execute("DELETE FROM bug WHERE id = 6"); assert w.step() == {1: False}
    db.execute("INSERT INTO bug VALUES (6, 'ann', 'open', 3, 5)"); assert w.step() == {1: True}


def test_looked_up_value():
    db, h = fresh(); w, rows = open_(db, h, "DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 7) AND status = 'done'"); assert rows[0][:3] == ("person.name of row", 7, "ann") and rows[1][0] == 3
    db.execute("UPDATE person SET gone = 1 WHERE id = 7"); assert w.step() == {}
    db.execute("UPDATE person SET name = 'cy' WHERE id = 7"); assert w.step() == {1: False}


def test_rows_found_by_inner_selections():
    db, h = fresh(); w, rows = open_(db, h, "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1)"); assert rows == [] and w.open[1][0].cls == "chain" and w.open[1][0].exact
    db.execute("UPDATE bug SET n = 5 WHERE id = 1"); assert w.step() == {}                                     # a column that the statement does not read
    db.execute("UPDATE person SET gone = 1 WHERE id = 7"); assert w.step() == {1: False}; assert {k for _, k in w.open[1][2].diff} == {7}      # the recorded list has changed; the notice names the person
    db.execute("UPDATE person SET gone = 0 WHERE id = 7"); assert w.step() == {1: True}


def test_reads_never_miss():
    db, h = fresh(); w, rows = open_(db, h, "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1 GROUP BY name)"); assert rows == [] and not w.open[1][0].exact
    db.execute("UPDATE bug SET n = 5 WHERE id = 1"); assert w.step() == {}                                     # a column that the statement does not read
    db.execute("UPDATE person SET gone = 1 WHERE id = 7"); assert w.step() == {1: False}


@pytest.mark.parametrize("sql,why", [("DELETE FROM bug WHERE n < random()", "rand"), ("UPDATE bug SET id = 3 WHERE n = 1", "key"), ("SELECT 1", "one"), ("DELETE FROM nothing", "unknown table"), ("UPDATE bug SET status = 'x' WHERE n < strftime('%s', 'now')", "changes by itself")])
def test_refused(sql, why):
    with pytest.raises(Refused, match=why): Plan(sql, S)


@pytest.mark.parametrize("sql,cls", [("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug WHERE owner = 'ann') AND owner = 'ann'", "extreme"), ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug WHERE owner = 'ann')", "reads"),
                                     ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug) AND owner = 'ann'", "reads"), ("DELETE FROM bug WHERE prio > (SELECT MAX(prio) FROM bug)", "reads"), ("DELETE FROM bug LIMIT 2", "first"),
                                     ("UPDATE bug SET n = (SELECT COUNT(*) FROM person)", "reads"), ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 7)", "lookup"), ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE gone = 0)", "chain"),
                                     ("DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person p WHERE p.name = bug.owner AND p.gone = 0)", "chain"), ("DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b JOIN person p ON p.name = b.owner WHERE p.gone = 1)", "chain"),
                                     ("DELETE FROM bug WHERE EXISTS (SELECT 1 FROM person p WHERE p.name = bug.owner AND p.id > bug.n)", "reads"), ("DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b LEFT JOIN person p ON p.name = b.owner)", "reads"),
                                     ("DELETE FROM bug WHERE owner IN (SELECT name FROM person GROUP BY name)", "reads"), ("DELETE FROM bug WHERE n IN (SELECT COUNT(*) FROM person)", "reads"), ("DELETE FROM bug WHERE owner IN (SELECT name FROM person ORDER BY id LIMIT 1)", "reads")])
def test_classes(sql, cls): assert Plan(sql, S).cls == cls


def test_random_histories():
    import run_exact
    for e in ("sqlite", "duckdb"):
        if e == "duckdb": pytest.importorskip("duckdb")
        t = collections.Counter(); r = random.Random(7)
        for _ in range(12 if e == "sqlite" else 3): run_exact.history(e, r, t)
        assert t["WRONG"] == 0 and sum(v for k, v in t.items() if k.endswith("exact outdated")) > 20


@settings(max_examples=300, deadline=None)
@given(st.lists(st.integers(0, 2), min_size=8, max_size=8))
def test_theorems_on_any_preview(lab):
    dom = ((0, 1),) * 3; states = list(itertools.product(*dom)); c = cc.classes(states, dict(zip(states, lab)))
    assert cc.exact_after(dom, c) == cc.mixable(c) == cc.is_product(dom, c) and cc.exact_both(dom, c) == cc.rectangular(c)


@settings(max_examples=100, deadline=None)
@given(st.lists(st.lists(st.integers(0, 4), min_size=3, max_size=3), min_size=3, max_size=3), st.integers(2, 5))
def test_totals_need_both_images(h, m):
    dom = ((0, 1, 2),) * 3; states = list(itertools.product(*dom)); c = cc.classes(states, {d: sum(h[k][x] for k, x in enumerate(d)) % m for d in states}); assert cc.exact_both(dom, c)


def test_service_without_the_protocol(tmp_path):
    """propose, a change by somebody else, the news, a fresh preview, approval; and a late approval that is refused"""
    import sqlite3 as q
    from watch.service import Approvals
    f = str(tmp_path / "s.db"); o = q.connect(f, isolation_level=None); o.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, n INT)")
    o.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [(1, "ann", "open", 1, 0), (2, "ann", "open", 2, 1), (3, "ben", "open", 3, 2)])
    a = Approvals(f, {"bug": S["bug"]}); sql = "UPDATE bug SET owner = 'cy' WHERE owner = 'ann' AND status = 'open'"
    p, _ = a.propose(sql); p2, _ = a.propose("DELETE FROM bug ORDER BY prio LIMIT 1"); assert a.news() == {} and a.look(p)["rows"] == 2
    o.execute("UPDATE bug SET status = 'done' WHERE id = 2"); assert a.news() == {p: False}; x = a.look(p); assert not x["holds"] and x["differs"] == [{"row": 2, "shown": ("ann", "open", "cy"), "now": None}] and x["changed_at"] > 1.7e9
    assert a.approve(p) is False and o.execute("SELECT COUNT(*) FROM bug WHERE owner = 'cy'").fetchone()[0] == 0        # outdated: nothing is written
    a.refresh(p); assert a.look(p)["holds"] and a.look(p)["rows"] == 1 and a.approve(p) is True and o.execute("SELECT id FROM bug WHERE owner = 'cy'").fetchall() == [(1,)]
    assert a.step() == {} and p not in a.watch.open and a.look(p2)["holds"]                                           # row 1 has a new owner, but the other preview shows only its place in the order
    assert a.approve(p2) is True and [r[0] for r in o.execute("SELECT id FROM bug ORDER BY id")] == [2, 3]


def test_service_settles_possible_changes(tmp_path):
    """a statement that the log cannot decide: a change of a row that it reads is a notice only if one run of the preview query confirms it"""
    import sqlite3 as q
    from watch.service import Approvals
    f = str(tmp_path / "s.db"); o = q.connect(f, isolation_level=None); o.executescript("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, n INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT);")
    o.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [(1, "ann", "open", 1, 0), (2, "ben", "open", 2, 1)]); o.executemany("INSERT INTO person VALUES (?,?,?)", [(7, "ann", 1), (8, "ben", 0), (9, "cy", 0)])
    a = Approvals(f, S); p, _ = a.propose("DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1 GROUP BY name)"); assert a.look(p)["rows"] == 1 and not a.look(p)["log_decides"]
    o.execute("UPDATE person SET gone = 1 WHERE id = 9"); assert a.news() == {} and a.look(p)["holds"]                 # cy has no bug: read, changed, and the preview is as it was
    o.execute("UPDATE person SET gone = 1 WHERE id = 8"); assert a.news() == {p: False}; x = a.look(p); assert not x["holds"] and [d["row"] for d in x["differs"]] == [2]
    o.execute("UPDATE bug SET n = 5 WHERE id = 1"); assert a.news() == {}                                               # a column that the statement leaves out
    o.execute("UPDATE person SET gone = 0 WHERE id = 8"); assert a.news() == {p: True} and a.look(p)["differs"] == []   # undone
    assert a.approve(p) and [r[0] for r in o.execute("SELECT id FROM bug")] == [2]
