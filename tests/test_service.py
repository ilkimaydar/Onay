"""python -m pytest tests: what the service does beyond the preview itself. A confirming run keeps its copy of the rows read and brings it up to date from the log;
look returns every row; an approval names the version of the preview that was read; foreign keys are on; a refresh is told to the clients of the server; a date
function never reads the clock behind a preview; a column of type ANY in a STRICT table is logged as it is."""
import asyncio
import json
import os
import random
import sqlite3
import sys

import pytest

from onay import Approvals, Plan, Refused
from onay.hosts import SQLiteHost

BUG = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, n INT)"
PERSON = "CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT)"
S = {"bug": ("id", ["id", "owner", "status", "prio", "n"]), "person": ("id", ["id", "name", "gone"])}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def made(tmp_path, *statements, name="t.db"):
    """a database file and the connection of somebody else"""
    f = str(tmp_path / name)
    other = sqlite3.connect(f, isolation_level=None)
    for s in statements:
        other.execute(s)
    return f, other


@pytest.mark.parametrize("sql", [
    "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE gone = 1 GROUP BY name)",
    "UPDATE bug SET status = 'dup' WHERE id NOT IN (SELECT MIN(id) FROM bug GROUP BY owner)",
    "DELETE FROM bug WHERE n < (SELECT AVG(n) FROM bug WHERE status = 'open')",
    "INSERT INTO bug SELECT id + 100, name, 'open', 1, 0 FROM person WHERE gone = 1",
])
def test_confirming_runs_keep_their_copy_without_reading_tables(tmp_path, sql):
    """after a confirming run the watched rows are written over from the log: every later verdict is that of a fresh preview, and no step reads a watched table as a whole"""
    f, o = made(tmp_path, BUG, PERSON)
    o.execute("PRAGMA synchronous = OFF")                 # a throwaway file: the many small commits need not reach the disk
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
    o.close(); a.db.close()


@pytest.mark.parametrize("old", [False, True])
def test_the_log_holds_new_and_old_images(old):
    """one line of the log for each new version of a row (_new = 1) and for each row that is gone (_new = 0), with the image before the write if asked"""
    db = sqlite3.connect(":memory:", isolation_level=None); db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT)")
    SQLiteHost(db, {"bug": ("id", ["id", "owner"])}, old=old).govern("bug")
    for s in ("INSERT INTO bug VALUES (1, 'a')", "UPDATE bug SET owner = 'b' WHERE id = 1", "UPDATE bug SET id = 2 WHERE id = 1", "DELETE FROM bug WHERE id = 2"):
        db.execute(s)
    assert db.execute("SELECT _key, _new, id, owner FROM _log_bug ORDER BY seq").fetchall() == [(1, 1, 1, "a"), (1, 1, 1, "b"), (1, 0, None, None), (2, 1, 2, "b"), (2, 0, None, None)]
    if old:
        assert db.execute("SELECT _old, old_id, old_owner FROM _log_bug ORDER BY seq").fetchall() == [(0, None, None), (1, 1, "a"), (1, 1, "b"), (0, None, None), (1, 2, "b")]


def bugs_file(tmp_path, n=40):
    f, o = made(tmp_path, BUG)
    o.executemany("INSERT INTO bug VALUES (?,?,?,?,?)", [(i, "ann", "open", 1, i) for i in range(1, n + 1)])
    return f, o


def test_look_returns_all_rows_and_only_the_version_that_was_read_is_approved(tmp_path):
    f, o = bugs_file(tmp_path)
    a = Approvals(f, {"bug": S["bug"]}); p, _ = a.propose("UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'")
    x = a.look(p); v1 = x["version"]; assert x["rows"] == len(x["listing"]) == 40                     # every listed row, not a first page
    assert len(a.look(p, listing=5)["listing"]) == 5 and a.look(p, listing=5)["version"] == v1          # a program may ask for fewer
    a.refresh(p); assert a.look(p)["version"] == v1                                                  # nothing has changed, nor has the version
    o.execute("UPDATE bug SET status = 'done' WHERE id <= 30"); a.step(); x = a.look(p)
    assert len(x["differs"]) == x["differing_rows"] == 30 and x["version"] == v1                       # every row that differs
    o.execute("INSERT INTO bug VALUES (58, 'ann', 'open', 1, 0)"); a.refresh(p)                      # somebody else asks for the current preview
    with pytest.raises(Refused, match="replaced"):
        a.approve(p, v1)
    assert o.execute("SELECT COUNT(*) FROM bug WHERE owner = 'ben'").fetchone()[0] == 0 and a.look(p)["holds"] and not a.db.in_transaction
    v2 = a.look(p)["version"]; assert v2 != v1 and a.approve(p, v2) and o.execute("SELECT COUNT(*) FROM bug WHERE owner = 'ben'").fetchone()[0] == 11
    o.close(); a.db.close()


def test_foreign_keys_are_on(tmp_path):
    f, o = made(tmp_path, BUG, "CREATE TABLE note(id INTEGER PRIMARY KEY, bug INT REFERENCES bug(id))")
    o.execute("INSERT INTO bug VALUES (1, 'ann', 'open', 1, 0)"); o.execute("INSERT INTO note VALUES (1, 1)")
    a = Approvals(f, {"bug": S["bug"]})
    assert a.db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    p, _ = a.propose("DELETE FROM bug WHERE id = 1")
    with pytest.raises(Refused, match="FOREIGN KEY"):
        a.approve(p)
    assert o.execute("SELECT COUNT(*) FROM bug").fetchone()[0] == 1
    o.close(); a.db.close()


def test_a_date_function_does_not_read_the_clock(tmp_path):
    """a column is followed as a time value while none of its rows holds 'now'; proposal, refresh and approval look"""
    f, o = made(tmp_path, "CREATE TABLE bug(id INTEGER PRIMARY KEY, due TEXT)")
    o.executemany("INSERT INTO bug VALUES (?,?)", [(1, "2001-05-05"), (2, "2999-01-01")])
    a = Approvals(f, {"bug": ("id", ["id", "due"])})
    sql = "DELETE FROM bug WHERE date(due, '+1 day') < '2030-01-01'"
    p, _ = a.propose(sql)
    assert [r[0] for r in a.look(p)["listing"]] == [1]
    for word in ("now", "NOW", "subsec", b"now"):
        o.execute("UPDATE bug SET due = ? WHERE id = 2", (word,))
        for call in (lambda: a.propose(sql), lambda: a.refresh(p), lambda: a.approve(p)):
            with pytest.raises(Refused, match="holds 'now'"):
                call()
            assert not a.db.in_transaction and list(a.watch.open) == [p]
    o.execute("UPDATE bug SET due = '2999-01-01' WHERE id = 2")
    assert a.approve(p) and [r[0] for r in o.execute("SELECT id FROM bug")] == [2]
    o.close(); a.db.close()


def test_date_functions_that_are_followed_agree_with_the_database(tmp_path):
    """date functions over a column, a number and a constant text are previewed, and what is listed is what the statement changes"""
    f, o = made(tmp_path, "CREATE TABLE bug(id INTEGER PRIMARY KEY, due TEXT, n INT)")
    o.executemany("INSERT INTO bug VALUES (?,?,?)", [(1, "2001-05-05", 1), (2, "2999-01-01", 2), (3, None, 3), (4, "2460000", 4)])
    a = Approvals(f, {"bug": ("id", ["id", "due", "n"])})
    for where in ("date(due) < date('2030-01-01')", "julianday(due) > julianday(\"2002-01-01\")", "unixepoch((due), '+' || n || ' day') > 0", "strftime('%Y', due) = '2001'",
                  "timediff(due, '2000-01-01') > '+0'", "date(bug.due) IS NULL", "datetime(2460000 + n) > due", "date(due) < date(\"CURRENT_DATE\")", "due < \"CURRENT_DATE\""):
        if "timediff" in where and sqlite3.sqlite_version_info < (3, 43):
            continue
        if "2460000 + n" in where:
            with pytest.raises(Refused, match="worked out"):          # a sum is worked out by the statement, even one of numbers
                a.propose(f"DELETE FROM bug WHERE {where}")
            continue
        p, _ = a.propose(f"DELETE FROM bug WHERE {where}")
        assert sorted(r[0] for r in a.look(p)["listing"]) == [r[0] for r in o.execute(f"SELECT id FROM bug WHERE {where} ORDER BY id")], where
        a.withdraw(p)
    o.close(); a.db.close()


@pytest.mark.parametrize("sql", ["DELETE FROM bug WHERE z = 5", "DELETE FROM bug ORDER BY z LIMIT 1"])
def test_a_value_of_another_kind_is_a_change(tmp_path, sql):
    """a column without a type holds 5 and 5.0, which are equal as values: the preview that listed the one no longer holds with the other"""
    f, o = made(tmp_path, "CREATE TABLE bug(id INTEGER PRIMARY KEY, z, prio INT)", "INSERT INTO bug VALUES (1, 5, 1), (2, 7, 0)")
    a = Approvals(f, {"bug": ("id", ["id", "z", "prio"])})
    p, _ = a.propose(sql)
    o.execute("UPDATE bug SET z = 5.0 WHERE id = 1")
    assert a.news() == {p: False} and [d["row"] for d in a.look(p)["differs"]] == [1] and not a.approve(p)
    o.execute("UPDATE bug SET z = 5 WHERE id = 1")
    assert a.news() == {p: True} and a.approve(p)
    o.close(); a.db.close()


@pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 37), reason="STRICT tables need SQLite 3.37")
def test_column_of_type_any_in_a_strict_table(tmp_path):
    """such a column converts nothing: the log must keep '05' as the text it is, or the notice is wrong"""
    f, o = made(tmp_path, "CREATE TABLE bug(id INTEGER PRIMARY KEY, z ANY, owner TEXT) STRICT", "INSERT INTO bug VALUES (1, '05', 'a')")
    a = Approvals(f, {"bug": ("id", ["id", "z", "owner"])})
    p, _ = a.propose("DELETE FROM bug WHERE z = '05'")
    o.execute("UPDATE bug SET z = '06' WHERE id = 1"); o.execute("UPDATE bug SET z = '05' WHERE id = 1")
    assert a.news() == {} and a.look(p)["holds"]                                          # back to what was shown
    o.execute("UPDATE bug SET z = 5 WHERE id = 1")
    assert a.news() == {p: False} and not a.approve(p)                                    # the number 5 is not the text '05'
    o.close(); a.db.close()


def test_server_asks_for_the_version_and_tells_of_a_refresh(tmp_path):
    """through the Model Context Protocol: a refresh by somebody else sends the message, and the old version cannot be approved"""
    pytest.importorskip("mcp")
    from mcp import Client, StdioServerParameters
    from mcp.client.stdio import stdio_client
    f, o = bugs_file(tmp_path, 25)
    server = StdioServerParameters(command=sys.executable, args=["-B", "-m", "onay", f, json.dumps({"bug": S["bug"]}), "--every", "5"],
                                   env={**os.environ, "PYTHONPATH": ROOT + os.pathsep + os.environ.get("PYTHONPATH", "")}, cwd=ROOT)

    async def run():
        # the server's own messages go to a file: the default is the standard error of the process at the first import, which pytest may have replaced
        with open(tmp_path / "server.err", "w") as err:
            async with Client(stdio_client(server, errlog=err), cache=None) as c:
                await talk(c)

    async def talk(c):
        async def call(name, **a):
            return json.loads((await c.call_tool(name, a)).content[0].text)
        read = lambda: c.read_resource("preview://1")
        tool = next(t for t in (await c.list_tools()).tools if t.name == "approve")
        assert set(tool.model_dump(by_alias=True)["inputSchema"]["required"]) == {"preview", "version"}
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
    o.close()
