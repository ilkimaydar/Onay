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


def test_fingerprint_is_one_number_of_128_bits():
    """Proposition 2: the hash values of 128 bits of the listed rows, added up to one such number"""
    from watch.watcher import SumWatcher
    class Listing:
        shown = {k: ("x",) for k in range(20)}; bound = None
    w = SumWatcher([Listing()]); new = [(k, "x") for k in range(20, 40)]
    w.feed(0, [], new)
    assert 0 <= w.now[0] < 1 << 128 and not w.holds
    w.feed(0, new, [])
    assert w.holds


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


@pytest.mark.parametrize("sql", [
    "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1 GROUP BY name)",
    "UPDATE bug SET status = 'dup' WHERE id NOT IN (SELECT MIN(id) FROM bug GROUP BY owner)",
    "DELETE FROM bug WHERE n < (SELECT AVG(n) FROM bug WHERE status = 'open')",
    "INSERT INTO bug SELECT id + 100, name, 'open', 1, 0 FROM person WHERE gone = 1",
])
def test_confirming_runs_keep_their_copy_without_reading_tables(tmp_path, sql):
    """after a confirming run the watched rows are written over from the log: every later verdict is that of a fresh preview,
    and no step reads a watched table as a whole"""
    import sqlite3 as q
    from watch.service import Approvals
    f = str(tmp_path / "s.db"); o = q.connect(f, isolation_level=None)
    o.execute("PRAGMA synchronous = OFF")                 # a throwaway file: the many small commits need not reach the disk
    o.executescript("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, n INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT);")
    o.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [(i, "abc"[i % 3], "open" if i % 2 else "done", 1 + i % 3, i) for i in range(1, 9)])
    o.executemany("INSERT INTO person VALUES (?,?,?)", [(1, "a", 1), (2, "b", 0), (3, "c", 0)])
    a = Approvals(f, S); p, _ = a.propose(sql); assert a.watch.open[p][0].cls == "reads"
    whole = {part.select(part.table) for part in a.watch.open[p][1]}
    truth = lambda: sorted(map(repr, Plan(sql, S).preview(lambda s: o.execute(s).fetchall())[0]))
    shown = truth(); before = True; r = random.Random(5); seen = []; a.db.set_trace_callback(seen.append); flips = 0
    def check():
        nonlocal before, flips
        news = a.step(); now = truth() == shown
        assert news == ({} if now == before else {p: now}); flips += now != before; before = now
    for _ in range(300):
        saved = {t: o.execute(f"SELECT * FROM {t}").fetchall() for t in ("bug", "person")}
        k = r.randrange(6); i = r.randrange(1, 11)
        if k == 0: o.execute("INSERT OR IGNORE INTO bug VALUES (?,?,?,?,?)", (i, r.choice("abc"), r.choice(("open", "done")), 1, r.randrange(9)))
        elif k == 1: o.execute("DELETE FROM bug WHERE id = ?", (i,))
        elif k == 2: o.execute("UPDATE bug SET owner = ? WHERE id = ?", (r.choice("abc"), i))
        elif k == 3: o.execute("UPDATE bug SET status = ?, n = ? WHERE id = ?", (r.choice(("open", "done")), r.randrange(9), i))
        elif k == 4: o.execute("UPDATE person SET gone = ? WHERE id = ?", (r.randrange(2), r.randrange(1, 4)))
        else: o.execute("UPDATE person SET name = ? WHERE id = ?", (r.choice("abc"), r.randrange(1, 4)))
        check()
        if r.random() < 0.97:                     # nearly every change is taken back, so that the preview holds again and again
            o.execute("BEGIN")
            for t, rows in saved.items():
                o.execute(f"DELETE FROM {t}"); o.executemany(f"INSERT INTO {t} VALUES ({','.join('?' * len(rows[0]))})", rows) if rows else None
            o.execute("COMMIT"); check()
    a.db.set_trace_callback(None)
    assert flips >= 5 and not [s for s in seen if s in whole]


@pytest.mark.parametrize("old", [False, True])
def test_the_log_holds_new_and_old_images(old):
    """one line of the log for each new version of a row (_new = 1) and for each row that is gone (_new = 0), with the image before the write if asked"""
    import sqlite3 as q
    from watch.hosts import SQLiteHost
    db = q.connect(":memory:", isolation_level=None); db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT)")
    SQLiteHost(db, {"bug": ("id", ["id", "owner"])}, old=old).govern("bug")
    for s in ("INSERT INTO bug VALUES (1, 'a')", "UPDATE bug SET owner = 'b' WHERE id = 1", "UPDATE bug SET id = 2 WHERE id = 1", "DELETE FROM bug WHERE id = 2"):
        db.execute(s)
    assert db.execute("SELECT _key, _new, id, owner FROM _log_bug ORDER BY seq").fetchall() == [(1, 1, 1, "a"), (1, 1, 1, "b"), (1, 0, None, None), (2, 1, 2, "b"), (2, 0, None, None)]
    if old:
        assert db.execute("SELECT _old, old_id, old_owner FROM _log_bug ORDER BY seq").fetchall() == [(0, None, None), (1, 1, "a"), (1, 1, "b"), (0, None, None), (1, 2, "b")]


def bugs_file(tmp_path, n=40):
    import sqlite3 as q
    f = str(tmp_path / "v.db"); o = q.connect(f, isolation_level=None); o.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, n INT)")
    o.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [(i, "ann", "open", 1, i) for i in range(1, n + 1)])
    return f, o


def test_service_returns_all_rows_and_approves_only_the_version_that_was_read(tmp_path):
    from watch.service import Approvals
    f, o = bugs_file(tmp_path)
    a = Approvals(f, {"bug": S["bug"]}); p, _ = a.propose("UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'")
    x = a.look(p); v1 = x["version"]; assert x["rows"] == len(x["listing"]) == 40                     # every listed row, not a first page
    a.refresh(p); assert a.look(p)["version"] == v1                                                  # nothing has changed, nor has the version
    o.execute("UPDATE bug SET status = 'done' WHERE id <= 30"); a.step(); assert len(a.look(p)["differs"]) == 30
    o.execute("INSERT INTO bug VALUES (58, 'ann', 'open', 1, 0)"); a.refresh(p)                      # somebody else asks for the current preview
    with pytest.raises(Refused, match="replaced"):
        a.approve(p, v1)
    assert o.execute("SELECT COUNT(*) FROM bug WHERE owner = 'ben'").fetchone()[0] == 0 and a.look(p)["holds"] and not a.db.in_transaction
    v2 = a.look(p)["version"]; assert v2 != v1 and a.approve(p, v2) and o.execute("SELECT COUNT(*) FROM bug WHERE owner = 'ben'").fetchone()[0] == 11


def test_protocol_names_the_version_and_tells_of_a_refresh(tmp_path):
    """through the Model Context Protocol: a refresh by somebody else sends the message, and the old version cannot be approved"""
    import asyncio, json
    pytest.importorskip("mcp")
    from mcp import Client, StdioServerParameters
    f, o = bugs_file(tmp_path, 25); root = os.path.join(HERE, "..")
    server = StdioServerParameters(command=sys.executable, args=["-B", "-m", "watch.service", f, json.dumps({"bug": S["bug"]}), "5"],
                                   env={**os.environ, "PYTHONPATH": root + os.pathsep + os.environ.get("PYTHONPATH", "")}, cwd=root)

    async def run():
        async with Client(server, cache=None) as c:
            async def call(name, **a):
                return json.loads((await c.call_tool(name, a)).content[0].text)
            read = lambda: c.read_resource("preview://1")
            shown = await call("propose_write", sql="UPDATE bug SET owner = 'ben' WHERE owner = 'ann'"); assert len(shown["listing"]) == 25
            heard = asyncio.Queue()
            async with c.listen(resource_subscriptions=["preview://1"]) as sub:
                async def hear():
                    async for ev in sub:
                        heard.put_nowait(str(ev.uri))
                task = asyncio.create_task(hear())
                o.execute("DELETE FROM bug WHERE id = 25"); assert await asyncio.wait_for(heard.get(), 10) == "preview://1"          # outdated
                assert not json.loads((await read()).contents[0].text)["holds"]
                new = await call("refresh", preview="1"); assert await asyncio.wait_for(heard.get(), 10) == "preview://1"          # replaced
                assert new["version"] != shown["version"] and len(new["listing"]) == 24
                old = await call("approve", preview="1", version=shown["version"]); assert old["committed"] is False and "replaced" in old["refused"]
                assert (await call("approve", preview="1", version=new["version"])) == {"committed": True}
                task.cancel()

    asyncio.run(asyncio.wait_for(run(), 60))
    assert o.execute("SELECT COUNT(*) FROM bug WHERE owner = 'ben'").fetchone()[0] == 24
