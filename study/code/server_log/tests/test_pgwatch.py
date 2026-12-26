"""our watcher on the log of a server: hand-made cases, random histories on the stand-in, and proof that the comparison would find faults"""
import collections, hashlib, os, random, sys
import pytest
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "exp")]
from hypothesis import HealthCheck, given, settings, strategies as hs
import cost, delay, evaluate, exact, pgoutput, pgwatch, server, standin as S, workers
from common import literal
from pgoutput import EPOCH, NOT_LOGGED, UNCHANGED, Change, Reader, Snapshot, Tx
from pgwatch import Follower, PgPlan, here, number, total
SCHEMA, TYPES = exact.SCHEMA, exact.TYPES


def small(full=False):
    c = S.Cluster("", "l", "logical"); c.create("small"); con = c.connect("small"); exact.tables(con); con.do("INSERT INTO bug VALUES (12, 'ann', 'open', 1, 1); INSERT INTO bug VALUES (17, 'ann', 'open', 2, 2); INSERT INTO bug VALUES (31, 'ann', 'open', 3, NULL); INSERT INTO bug VALUES (40, 'ann', 'open', NULL, 4); INSERT INTO bug VALUES (5, 'cy', 'open', 1, 0)")
    if full: [con.do(f"ALTER TABLE {t} REPLICA IDENTITY FULL") for t in SCHEMA]
    return c, con, c.stream("small", Reader(SCHEMA), list(SCHEMA))


def open_(con, st, sql, f=None, h=None, **k):
    f = f or Follower(SCHEMA, TYPES, **k); p = PgPlan(sql, SCHEMA); rows, parts = p.preview(con.query); f.add(len(f.watch.open), p, parts, h)
    def go(sql): con.do(sql); f.take(st.next()); return f.step()
    return f, rows, go


BEN = "UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'"


@pytest.mark.parametrize("ask", [False, True])
def test_the_example_of_the_paper(ask):
    c, con, st = small(); f, rows, go = open_(con, st, BEN, **({"ask": con.query} if ask else {})); assert [r[0] for r in rows] == [12, 17, 31, 40]
    assert go("UPDATE bug SET prio = 9 WHERE id = 12") == {}                                      # nobody was shown a priority
    assert go("UPDATE bug SET status = 'done' WHERE id = 17") == {0: False} and f.watch.open[0][2].diff == {(0, 17): None}      # after five minutes
    assert go("INSERT INTO bug VALUES (58, 'ann', 'open', 1, 1)") == {} and set(f.watch.open[0][2].diff) == {(0, 17), (0, 58)}      # after ten: still four bugs, but not those that were shown
    assert go("UPDATE bug SET status = 'open' WHERE id = 17") == {} and go("DELETE FROM bug WHERE id = 58") == {0: True}      # both undone
    assert go("UPDATE bug SET id = 18 WHERE id = 17") == {0: False} and set(f.watch.open[0][2].diff) == {(0, 17), (0, 18)} and go("UPDATE bug SET id = 17 WHERE id = 18") == {0: True}
    assert go("BEGIN; UPDATE bug SET status = 'done' WHERE id = 12; UPDATE bug SET status = 'open' WHERE id = 12; COMMIT") == {}      # one transaction that undoes itself


def test_no_table_is_read():
    """between preview and decision the watcher asks the server for nothing"""
    c, con, st = small(); f, _, go = open_(con, st, BEN); before = con.db.reads
    for i in range(20): go(f"INSERT INTO bug VALUES ({100 + i}, 'ann', 'open', 1, 1)")
    assert con.db.reads == before and not f.holds(0)


def test_first_rows_and_null():
    s = {"bug": SCHEMA["bug"]}; q = "DELETE FROM bug WHERE id IN (SELECT id FROM bug WHERE owner = 'ann' ORDER BY n{} LIMIT 2)"
    for sql in (q.format(""), "DELETE FROM bug b WHERE b.id IN (SELECT x.id FROM bug x WHERE x.owner = 'ann' ORDER BY x.n LIMIT 2)", "UPDATE bug SET prio = 0 WHERE id IN (SELECT id FROM bug LIMIT 1)"): assert PgPlan(sql, s).cls == "first", sql
    for sql in ("DELETE FROM bug WHERE id IN (SELECT id FROM bug ORDER BY n LIMIT 2) AND prio = 1", "DELETE FROM bug WHERE id IN (SELECT prio FROM bug ORDER BY n LIMIT 2)", "DELETE FROM bug WHERE id IN (SELECT id FROM bug ORDER BY n LIMIT 2 OFFSET 1)"): assert PgPlan(sql, s).cls == "reads", sql
    for order, want in (("", [12, 17]), (" DESC", [31, 40]), (" NULLS FIRST", [31, 12]), (" DESC NULLS LAST", [40, 17])):      # 31 has no n: PostgreSQL takes it for the largest value
        c, con, st = small(); f, rows, go = open_(con, st, q.format(order)); assert [r[0] for r in rows] == want
    c, con, st = small(); f, rows, go = open_(con, st, q.format("")); assert go("INSERT INTO bug VALUES (41, 'ann', 'open', 1, NULL)") == {} and go("INSERT INTO bug VALUES (42, 'ann', 'open', 1, 2)") == {} and go("INSERT INTO bug VALUES (3, 'ann', 'open', 1, 2)") == {0: False}      # behind, behind by its key, before


def test_totals_need_old_rows():
    c, con, st = small(); f, _, go = open_(con, st, "DELETE FROM bug WHERE owner = 'ann'", old=True, h=number)
    with pytest.raises(ValueError, match="REPLICA IDENTITY FULL"): go("UPDATE bug SET owner = 'cy' WHERE id = 12")
    c, con, st = small(True); f, rows, go = open_(con, st, "DELETE FROM bug WHERE owner = 'ann'", old=True, h=number); assert go("UPDATE bug SET owner = 'cy' WHERE id = 12") == {0: False} and go("UPDATE bug SET owner = 'ann' WHERE id = 5") == {0: True}      # another bug, the same number
    c, con, st = small(True); f, _, go = open_(con, st, "UPDATE bug SET n = 0 WHERE owner = 'ann'", old=True, h=total(1)); assert f.watch.open[0][1][0].names[1] == "n"
    assert go("UPDATE bug SET n = 0 WHERE id = 31") == {0: False} and go("UPDATE bug SET n = NULL WHERE id = 31") == {0: True} and go("BEGIN; UPDATE bug SET n = 2 WHERE id = 12; UPDATE bug SET n = 1 WHERE id = 17; COMMIT") == {}      # sum and number of values


def test_long_values():
    a, b = "a" * 3000, "b" * 3000
    for full, settled in ((False, 2), (True, 0)):
        c, con, st = small(full); con.do(f"INSERT INTO note VALUES (1, 'ann', 1, '{a}')"); st.next(); f, rows, go = open_(con, st, "UPDATE note SET body = 'x' WHERE owner = 'ann'", look=con.query); g, _, _ = open_(con, st, "DELETE FROM note WHERE owner = 'ann'", f); assert rows == [(1, "ann", a, "x")]
        assert go("UPDATE note SET n = 5 WHERE id = 1") == {} and go(f"UPDATE note SET body = '{b}' WHERE id = 1") == {0: False} and go("UPDATE note SET n = 6 WHERE id = 1") == {} and not f.holds(0) and f.holds(1) and f.settled == settled      # the second preview shows no long value and never asks
    c, con, st = small(); con.do(f"INSERT INTO note VALUES (1, 'ann', 1, '{a}')"); st.next(); f, _, go = open_(con, st, "UPDATE note SET body = 'x' WHERE owner = 'ann'")
    with pytest.raises(ValueError, match="leaves out a long value"): go("UPDATE note SET n = 5 WHERE id = 1")


def test_emptied_table():
    c, con, st = small(); f, _, go = open_(con, st, BEN); open_(con, st, "DELETE FROM bug WHERE owner = 'nobody'", f); assert go("TRUNCATE bug") == {0: False} and f.holds(1) and go("BEGIN; TRUNCATE bug; INSERT INTO bug VALUES (12, 'ann', 'open', 0, 0); INSERT INTO bug VALUES (17, 'ann', 'open', 0, 0); INSERT INTO bug VALUES (31, 'ann', 'open', 0, 0); INSERT INTO bug VALUES (40, 'ann', 'open', 0, 0); COMMIT") == {0: True}
    for k in ({}, {"ask": True}):                             # rows that come in and vanish with the table in one transaction
        c, con, st = small(); f, rows, go = open_(con, st, "DELETE FROM bug WHERE owner = 'zoe'", **({"ask": con.query} if k else {})); assert rows == [] and go("BEGIN; UPDATE bug SET owner = 'zoe' WHERE id = 12; INSERT INTO bug VALUES (77, 'zoe', 'open', 0, 0); TRUNCATE bug; COMMIT") == {} and f.holds(0)
        assert go("BEGIN; INSERT INTO bug VALUES (78, 'zoe', 'open', 0, 0); TRUNCATE bug; INSERT INTO bug VALUES (79, 'zoe', 'open', 0, 0); COMMIT") == {0: False} and set(f.watch.open[0][2].diff) == {(0, 79)}
    c, con, st = small(True); f, _, go = open_(con, st, "DELETE FROM bug WHERE owner = 'ann'", old=True, h=number); assert go("BEGIN; UPDATE bug SET owner = 'x' WHERE id = 12; TRUNCATE bug; INSERT INTO bug VALUES (1, 'ann', 'open', 0, 0); COMMIT") == {0: False}
    assert go("BEGIN; TRUNCATE bug; INSERT INTO bug VALUES (1, 'ann', 'open', 0, 0); INSERT INTO bug VALUES (2, 'ann', 'open', 0, 0); INSERT INTO bug VALUES (3, 'ann', 'open', 0, 0); INSERT INTO bug VALUES (4, 'ann', 'open', 0, 0); COMMIT") == {0: True}


class InFlight:
    """a server in the moment in which the commit of transaction 701 stands in the log, while a new snapshot does not see it yet (PostgreSQL, BUG #19733)"""

    def __init__(self, rows): self.sent, self.rows = collections.deque(), rows
    def next(self, wait=0): return self.sent.popleft() if self.sent else None
    def do(self, sql, args=None): self.sent += [Tx(702, 0, 0, [], [("watch", args[0])])] if args else []
    def query(self, sql, args=None): return [("701:702:701",)] if "snapshot" in sql else self.rows


def test_a_transaction_that_the_snapshot_does_not_see_yet(monkeypatch):
    row = lambda i, s: (i, "ann", s, 1, 1); old = [(12, "ann", "open", "ben"), (17, "ann", "open", "ben")]
    def play(when):
        s = InFlight(old); f = Follower(SCHEMA, TYPES); done = [Tx(700, 0, 0, [Change("bug", 12, row(12, "open"), NOT_LOGGED)], []), Tx(701, 0, 0, [Change("bug", 17, row(17, "done"), NOT_LOGGED)], [])]
        if when == "read before": [f.take(t) for t in done]; f.step()
        else: s.sent += done                                  # they come between the snapshot and our mark
        f.open(1, PgPlan(BEN, SCHEMA), s, s); return f
    for when in ("read before", "read on the way"):
        f = play(when); assert not f.holds(1) and f.watch.open[1][2].diff == {(0, 17): None} and f.hidden == 1; f.take(Tx(703, 0, 0, [Change("bug", 17, row(17, "open"), NOT_LOGGED)], [])); assert f.step() == {1: True}
    monkeypatch.setattr(Snapshot, "sees", lambda *_: True); assert play("read before").holds(1)      # without the rule the change is lost


def histories(n, seed, block=1):
    c = S.Cluster("", "l", "logical"); c.create("small"); con = c.connect("small"); exact.tables(con); return exact.random_histories(c, n, 1e9, seed=seed, block=block)[0]["tally"]


def test_random_histories():
    t = histories(24, 3); assert not t.get("WRONG") and not t.get("other listing than the server's") and t["runs for long values, old rows"] == 0 < t["runs for long values, new rows"]
    for k in [f"{w}|{c}|" for w in ("watcher", "server") for c in set(exact.ROWS)] + [f"totals|{c}|" for c in exact.SUMS] + ["watcher|first and count|"]: assert t[k + "changes of the answer"] > 3 and t[k + "outdated"] > 10, k


FAULTS = {"a changed key looks like one row": lambda m: m.setattr(Reader, "_row", (lambda f: lambda s, k, b: (f(s, k, b), s.tx[2].__setitem__(slice(None), [c for i, c in enumerate(s.tx[2]) if not (c.new is None and k == b"U" and i == len(s.tx[2]) - 2)]))[0])(Reader._row)),
          "long values taken for NULL": lambda m: m.setattr(Follower, "_settle", lambda s, said: (s.lost.clear(), said)[1]), "an emptied table is overlooked": lambda m: m.setattr(Follower, "_emptied", lambda s, t: None),
          "NULL as the smallest value": lambda m: m.setattr(PgPlan, "terms", (lambda f: lambda s: [(e, d, not n) for e, d, n in f(s)])(PgPlan.terms)), "only the last row of a transaction": lambda m: m.setattr(Follower, "take", (lambda f: lambda s, tx: f(s, tx._replace(changes=tx.changes[-1:])))(Follower.take)),
          "deletions are overlooked": lambda m: m.setattr(Follower, "take", (lambda f: lambda s, tx: f(s, tx._replace(changes=[c for c in tx.changes if c.new is not None or c.key is None])))(Follower.take))}


@pytest.mark.parametrize("fault", FAULTS)
def test_the_comparison_finds_faults(fault, monkeypatch, capsys):
    FAULTS[fault](monkeypatch); assert sum(histories(6, s).get("WRONG", 0) + 0 for s in range(4)) > 0


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(hs.lists(hs.tuples(hs.integers(-2 ** 31, 2 ** 31 - 1), hs.one_of(hs.none(), hs.text(max_size=20).filter(lambda s: "\0" not in s)), hs.one_of(hs.none(), hs.integers(-2 ** 63, 2 ** 63 - 1))), max_size=8), hs.integers(0, 2 ** 32 - 1), hs.integers(0, 2 ** 52))
def test_what_is_written_is_read(rows, xid, at):
    r = Reader({"t": ("k", ["k", "a", "b"])}); lines = [S.begin(xid, at), S.relation(5, "t", [("k", 23, 1), ("a", 25, 0), ("b", 20, 0)])] + [S.insert(5, list(x)) for x in rows] + [S.commit(at)]; tx = [y for y in map(r.feed, lines) if y][0]; assert (tx.xid, tx.time, tx.changes) == (xid, at, [Change("t", x[0], x, None) for x in rows])


def test_what_the_writer_sends():
    cols = ["product", "status"]; assert cost.dml((3, None, ("it's", "open"), [0, 1]), cols, literal) == "INSERT INTO bug VALUES (3, 'it''s', 'open')" and cost.dml((3, ("a", "open"), ("a", "done"), [1]), cols, literal) == "UPDATE bug SET status = 'done' WHERE id = 3"
    part = type("P", (), {"parts": [type("Q", (), {"shown": {8: ("x", "open", "y"), 9: ("x", "open", "y")}, "names": ["product", "status", "product new"]})()]})(); tx = [(i % 7, ("a", "open"), ("a", f"s{i}"), [1]) for i in range(4000)] + [(8, ("a", "open"), ("a", "z"), [1])]; W = {"previews": [part], "tx": tx, "cols": cols}
    a, b = delay.program(W, 1, 50, 20, 1); every = a + b; assert 800 < len(every) < 1200 and all(x == sorted(x, key=lambda y: y[0]) for x in (a, b)) and all(int(q.rsplit(" ", 1)[1]) % 2 == 0 for _, q in a) and all(int(q.rsplit(" ", 1)[1]) % 2 == 1 for _, q in b)
    away = [q for _, q in sorted(every) if q.endswith("WHERE id = 8")]; assert 60 < len(away) < 140 and away[:3] == ["UPDATE bug SET status = 'AWAY' WHERE id = 8", "UPDATE bug SET status = 'open' WHERE id = 8", "UPDATE bug SET status = 'AWAY' WHERE id = 8"]
    for i in range(7): seen = [q for _, q in sorted(every) if q.endswith(f"WHERE id = {i}")]; assert seen == sorted(seen, key=lambda q: int(q.split("'")[1][1:]))      # the changes of one bug keep their order


def test_grammar_of_the_texts_for_the_server():
    parser = pytest.importorskip("pglast.parser")
    for old in (False, True):
        for q in cost.trigger(["product", "status"], old): parser.parse_sql(q)
        assert "PLpgSQL" in str(parser.parse_plpgsql_json(cost.trigger(["product", "status"], old)[1])) if hasattr(parser, "parse_plpgsql_json") else True
    src = open(os.path.join(H, "..", "server.py")).read()
    for q in ("DROP DATABASE IF EXISTS w WITH (FORCE)", "CREATE DATABASE w TEMPLATE base_none STRATEGY = FILE_COPY", "ALTER SYSTEM SET fsync = off", "SELECT pg_reload_conf()", "SHOW fsync", "CREATE PUBLICATION p FOR TABLE bug, person", "SELECT slot_name FROM pg_create_logical_replication_slot('w', 'pgoutput')", "SELECT active FROM pg_replication_slots WHERE slot_name = 'w'", "SELECT pg_drop_replication_slot('w')", "SELECT pg_current_wal_insert_lsn()::text", "SELECT pg_wal_lsn_diff('0/1'::pg_lsn, '0/0'::pg_lsn)", "VACUUM (FREEZE, ANALYZE) bug", "CREATE EXTENSION pg_prewarm",
              "SELECT pg_prewarm(c.oid::regclass) FROM pg_class AS c WHERE c.relname = 'bug' OR c.oid IN (SELECT i.indexrelid FROM pg_index AS i WHERE i.indrelid = 'bug'::regclass)"): parser.parse_sql(q)
    assert "FILE_COPY" in src and "FORCE" in src


def test_no_server_is_started_here(tmp_path, monkeypatch):
    c = server.Cluster(str(tmp_path / "x"), "a", "logical"); monkeypatch.setenv("PGLOG_GO", "GO 2026-12-25T16:00:00Z"); assert server.locks() == ["this is no Colab machine"]
    with pytest.raises(PermissionError, match="no server is started"): c.start()
    assert not (tmp_path / "x").exists(); monkeypatch.setenv("PGLOG_GO", "yes"); assert len(server.locks()) == 2


def test_reading_the_statistics_of_the_log():
    line = "Total                                       71                          3946 [67.24%]                  1922 [32.76%]                  5868 [100%]"; assert server.waldump_total("WAL statistics between 0/1 and 0/2:\n" + line + "\n") == {"records": 71, "record_bytes": 3946, "page_bytes": 1922} and server.waldump_total("nothing") is None


def test_evaluation():
    c = evaluate.crossing; assert c([(1, 200), (10, 500), (100, 3000)], 100) == 0.5 and c([(1, 200), (10, 500), (100, 3000)], 1750) == 55 and c([(1, 200), (10, 500)], 900) is None
    N = {"writer.plain log": {"cpu": 50}, "writer.log for logical decoding": {"cpu": 53}, "writer.plain log, a second server": {"cpu": 50}, "writer.one combined index": {"cpu": 70}, "writer.one for each type": {"cpu": 353}, "after.100.watcher": {"cpu": 200}, "polling.100.cpu": {"way": "all, types"}}
    N |= {f"after.100.{w}": {"cpu": x} for w, x in (("all, none", 4e6), ("all, one", 3e5), ("all, types", 1e4), ("all in one statement, one", 2e5), ("all in one statement, types", 8e3), ("watcher, every 10", 1000), ("watcher, every 100", 8000), ("watcher, every 1000", 75000))}; out = []; evaluate.upkeep(N, out.append)
    b = N["polling.100.upkeep"]; assert b["by_index"]["one for each type"] is None and b["way"] == "one combined index" and round(b["changes_per_second"], 1) == round(2e5 / 10 / (203 - 17), 1) and N["polling.100.same_interval"]["changes_per_second"] == (100 + 900 * 2000 / 67000) / 10


def test_the_files_of_the_paper_are_unchanged():
    for line in open(os.path.join(H, "..", "PAPER_FILES.sha256")): want, name = line.split(); assert hashlib.sha256(open(os.path.join(H, "..", name), "rb").read()).hexdigest() == want, name


def test_the_text_for_the_paper():
    """the program that writes the paragraph: the cases of the plan, on made-up numbers"""
    text = __import__("pytest").importorskip("text")      # the program that wrote our own text is not in this repository
    w = lambda write, more, lo, hi: {"write": write, "more": more, "more_lo": lo, "more_hi": hi, "clear": lo > 0 or hi < 0, "percent": 100 * more / 80}; r = {"clusters": {"logical": {"server_version": "16.15 (Ubuntu)"}}}
    N = {"writer.plain log": w(80, 0, 0, 0), "writer.plain log, a second server": w(80.4, 0.4, -0.9, 1.2), "writer.log for logical decoding": w(83, 3.1, 2.2, 3.9), "writer.triggers": w(130, 50.2, 48, 53), "writer.old rows over the log": w(0, 1.6, 0.8, 2.2), "notice.100.50": {"median": 4.21, "p95": 9.97},
         "rival.100.cpu": {"factor": 1.04, "way": "touched, one"}, "polling.100.cpu": {"changes_per_second": 3.4}, "load": {"previews that needed the numbers of transactions": 120, "previews taken": 4000, "runs again that did not see the change": 31, "runs again": 4000}}
    E = [{"no": i, "held": True} for i in range(1, 10)]; p = text.paragraph(r, N, E, 123456, 0); assert "PostgreSQL 16.15," in p and "adds 3.1 microseconds to a write of 80, while the triggers add 50." in p and "add another 1.6" in p and "4.2 milliseconds after the commit and 95 percent 10." in p and "from about 3.4 changes" in p and "120 of 4,000" in p and "31 of 4,000" in p
    N["writer.log for logical decoding"] = w(80.9, 0.9, -0.2, 1.4); assert "no longer than we can measure, since two equal servers differ by up to 1.2" in text.paragraph(r, N, E, 5, 0); assert "FAULT: 2 of 5" in text.paragraph(r, N, E, 5, 2); E[5]["held"] = False; assert "needs 1.0 times" in text.paragraph(r, N, E, 5, 0)
