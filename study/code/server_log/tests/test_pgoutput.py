"""the reader of the log: lines recorded from a real server by others, and lines written by hand after the documentation"""
import os, struct, sys
import pytest
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, "..")]
import standin as S
from pgoutput import EPOCH, NOT_LOGGED, UNCHANGED, Change, Reader, Snapshot

# Recorded in July 2019 from pgoutput by the project cainophile/pgoutput_decoder (Apache License 2.0), file test/pgoutput_decoder_test.exs, SHA-256 ceed6d64f4dff425c3eea1c47d341bf34741ec0590964504348ccbb4e36294ec
BEGIN = bytes([66, 0, 0, 0, 2, 167, 244, 168, 128, 0, 2, 48, 246, 88, 88, 213, 242, 0, 0, 2, 107])
COMMIT = bytes([67, 0, 0, 0, 0, 2, 167, 244, 168, 128, 0, 0, 0, 2, 167, 244, 168, 176, 0, 2, 48, 246, 88, 88, 213, 242])
RELATION = bytes([82, 0, 0, 96, 0, 112, 117, 98, 108, 105, 99, 0, 102, 111, 111, 0, 100, 0, 2, 0, 98, 97, 114, 0, 0, 0, 0, 25, 255, 255, 255, 255, 1, 105, 100, 0, 0, 0, 0, 23, 255, 255, 255, 255])
TYPE = bytes([89, 0, 0, 128, 52, 112, 117, 98, 108, 105, 99, 0, 101, 120, 97, 109, 112, 108, 101, 95, 116, 121, 112, 101, 0])
ORIGIN = bytes([79, 0, 0, 0, 2, 167, 244, 168, 128]) + b"Elmer Fud"
TRUNCATE = [bytes([84, 0, 0, 0, 1, o, 0, 0, 96, 0]) for o in (0, 1, 2)]
INSERT = bytes([73, 0, 0, 96, 0, 78, 0, 2, 116, 0, 0, 0, 3, 98, 97, 122, 116, 0, 0, 0, 3, 53, 54, 48])
INSERT_NULL = bytes([73, 0, 0, 96, 0, 78, 0, 2, 110, 116, 0, 0, 0, 3, 53, 54, 48])
UPDATE = bytes([85, 0, 0, 96, 0, 78, 0, 2, 116, 0, 0, 0, 7, 101, 120, 97, 109, 112, 108, 101, 116, 0, 0, 0, 3, 53, 54, 48])
UPDATE_FULL = bytes([85, 0, 0, 96, 0, 79, 0, 2, 116, 0, 0, 0, 3, 98, 97, 122, 116, 0, 0, 0, 3, 53, 54, 48, 78, 0, 2, 116, 0, 0, 0, 7, 101, 120, 97, 109, 112, 108, 101, 116, 0, 0, 0, 3, 53, 54, 48])
DELETE_FULL = bytes([68, 0, 0, 96, 0, 79, 0, 2, 116, 0, 0, 0, 3, 98, 97, 122, 116, 0, 0, 0, 3, 53, 54, 48])
FOO = {"foo": ("id", ["id", "bar"])}


def play(schema, *lines):
    r = Reader(schema); out = [x for x in map(r.feed, lines) if x is not None]; assert len(out) == 1 and r.tx is None; return out[0]


def test_recorded_lines():
    tx = play(FOO, BEGIN, ORIGIN, TYPE, RELATION, INSERT, INSERT_NULL, UPDATE, UPDATE_FULL, DELETE_FULL, *TRUNCATE, COMMIT)
    assert tx.xid == 619 and tx.time == 1563469355_726322 and tx.end == (2 << 32) + 2817829040 and tx.marks == []          # 2019-07-18T17:02:35.726322Z
    assert tx.changes == [Change("foo", 560, (560, "baz"), None), Change("foo", 560, (560, None), None), Change("foo", 560, (560, "example"), NOT_LOGGED), Change("foo", 560, (560, "example"), (560, "baz")),
                          Change("foo", 560, None, (560, "baz"))] + [Change("foo", None, None, NOT_LOGGED)] * 3


def test_our_writer_agrees_with_the_recorded_lines():
    """the hand-written lines of the rehearsals have the same bytes as the recorded ones"""
    at = 1563469355_726322; lsn = (2 << 32) + 2817828992
    assert S.begin(619, at, lsn) == BEGIN and S.commit(at, lsn, lsn + 48) == COMMIT and S.relation(24576, "foo", [("bar", 25, 0), ("id", 23, 1)]) == RELATION
    assert S.insert(24576, ["baz", 560]) == INSERT and S.insert(24576, [None, 560]) == INSERT_NULL and S.update(24576, ["example", 560]) == UPDATE and S.update(24576, ["example", 560], old=["baz", 560]) == UPDATE_FULL
    assert S.delete(24576, old=["baz", 560]) == DELETE_FULL and S.truncate(24576) == TRUNCATE[0]


# Recorded on 2026-12-26 from PostgreSQL 16.16 by our own run CP5-60c_server_log (results/lines.json, SHA-256 in PLAN_HASH.txt): the messages of the checks before the measurement and of three random histories
def test_lines_of_the_run_on_a_server():
    import json, exact
    x = json.load(open(os.path.join(H, "recorded_server_lines.json"))); r = Reader({"probe": ("id", ["id", "a", "body"])}); got = [t for t in (r.feed(bytes.fromhex(b)) for b in x["checks"]) if t]; long = "z" * 3000; text = chr(39) + chr(92) + "ü数"
    assert [[tuple(c) for c in t.changes] for t in got[:9]] == [[("probe", 3, (3, text, long), None)], [("probe", 3, (3, "x", UNCHANGED), NOT_LOGGED)], [("probe", 1, None, NOT_LOGGED), ("probe", 4, (4, "one", None), None)], [("probe", 4, None, NOT_LOGGED)], [("probe", 3, (3, "y", long), (3, "x", long))], [("probe", 2, None, (2, "two", "short"))], [("probe", None, None, NOT_LOGGED)], [], [("probe", 9, (9, "n", None), None)]]
    assert got[7].marks == [("watch", "here")] and all(b.xid > a.xid and b.time >= a.time and b.end > a.end for a, b in zip(got, got[1:]))
    r = Reader(exact.SCHEMA); got = [t for t in (r.feed(bytes.fromhex(b)) for b in x["histories"]) if t]; steps = [int(t.marks[0][1].split()[1]) for t in got]; assert len(got) > 38 and steps == list(range(1, 14)) + list(range(steps[13], steps[13] + len(steps) - 13)) and {c.old is NOT_LOGGED for t in got[13:] for c in t.changes if c.new is None and c.key} == {False}
    kinds = {(c.table, c.key is None, c.new is None, c.old is None, c.old is NOT_LOGGED) for t in got for c in t.changes}; assert len(kinds) >= 12


def test_our_writer_agrees_with_the_lines_of_the_server():
    """the stand-in writes the same bytes as the server for the same content: what was rehearsed is what came"""
    import json
    lines = [bytes.fromhex(b) for b in json.load(open(os.path.join(H, "recorded_server_lines.json")))["checks"]]; oid = struct.unpack(">I", lines[1][1:5])[0]; long = "z" * 3000; text = chr(39) + chr(92) + "ü数"; at = lambda b: struct.unpack_from(">QqI", b, 1)
    lsn, t, xid = at(lines[0]); assert S.begin(xid, t + EPOCH, lsn) == lines[0] and S.relation(oid, "probe", [("id", 23, 1), ("a", 1043, 0), ("body", 25, 0)]) == lines[1] and S.insert(oid, [3, text, long]) == lines[2]
    assert S.update(oid, [3, "x", UNCHANGED]) in lines and S.update(oid, [4, "one", None], key=[1, None, None]) in lines and S.delete(oid, key=[4, None, None]) in lines and S.update(oid, [3, "y", long], old=[3, "x", long]) in lines or S.update(oid, [3, "y", UNCHANGED], old=[3, "x", long]) in lines
    assert S.delete(oid, old=[2, "two", "short"]) in lines and S.truncate(oid) in lines and any(b[:1] == b"M" and b[10:] == S.message("watch", "here")[10:] for b in lines)


COLS = [("id", 23, 1), ("body", 25, 0), ("n", 20, 0), ("gone", 16, 0), ("x", 701, 0), ("extra", 1184, 0)]; NOTE = {"note": ("id", ["id", "n", "body", "gone", "x"])}


def test_columns_types_and_missing_values():
    """watched columns in our order, a column of an unknown type that nobody watches, NULL, truth values, floating-point numbers, letters outside ASCII"""
    r = S.relation(7, "note", COLS); tx = play(NOTE, S.begin(9, EPOCH + 5), r, S.insert(7, [3, "Zoë's\n\"list\", 数", -4, True, 0.1, "2026-12-25 00:00:00+00"]), S.insert(7, [4, None, None, False, None, None]), S.commit(EPOCH + 5))
    assert tx.changes == [Change("note", 3, (3, -4, "Zoë's\n\"list\", 数", True, 0.1), None), Change("note", 4, (4, None, None, False, None), None)]
    with pytest.raises(ValueError, match="not supported"): play({"note": ("id", ["id", "extra"])}, S.begin(9, EPOCH), r)
    with pytest.raises(ValueError, match="no column"): play({"note": ("id", ["id", "gone_away"])}, S.begin(9, EPOCH), r)


def test_changed_keys_and_long_values():
    r = S.relation(7, "note", COLS); f = S.relation(7, "note", COLS, "f"); old = [3, "long", 1, None, None, None]; short = lambda *a: tuple(a) + (None, None)
    tx = play(NOTE, S.begin(9, EPOCH), r, S.update(7, [5, "b", 1, None, None, None], key=[3] + [None] * 5), S.update(7, [5, UNCHANGED, 2, None, None, None]), S.delete(7, key=[5] + [None] * 5), S.commit(EPOCH))
    assert tx.changes == [Change("note", 3, None, NOT_LOGGED), Change("note", 5, short(5, 1, "b"), None), Change("note", 5, short(5, 2, UNCHANGED), NOT_LOGGED), Change("note", 5, None, NOT_LOGGED)]
    tx = play(NOTE, S.begin(9, EPOCH), f, S.update(7, [3, UNCHANGED, 2, None, None, None], old=old), S.update(7, [5, UNCHANGED, 1, None, None, None], old=old), S.commit(EPOCH))
    assert tx.changes == [Change("note", 3, short(3, 2, "long"), short(3, 1, "long")), Change("note", 3, None, short(3, 1, "long")), Change("note", 5, short(5, 1, "long"), None)]          # with old rows the long value is known


def test_other_tables_marks_and_order():
    r = S.relation(7, "note", COLS); o = S.relation(8, "elsewhere", [("a", 600, 0)]); p = S.relation(9, "note", COLS, space="private")
    tx = play(NOTE, S.message("watch", "outside", 0), S.begin(9, EPOCH), o, S.insert(8, ["(1,2)"]), p, S.insert(9, [1, "a", 1, None, None, None]), r, S.message("watch", "open 17"), S.insert(7, [2, "b", 1, None, None, None]), S.truncate(8, 7), S.commit(EPOCH))
    assert tx.marks == [("watch", "open 17")] and [c.key for c in tx.changes] == [2, None]
    with pytest.raises(ValueError, match="unknown message"): Reader(NOTE).feed(b"Zxx")
    with pytest.raises(ValueError, match="different transactions"): play(NOTE, S.begin(9, EPOCH), S.commit(EPOCH + 1))
    with pytest.raises(ValueError, match="kind of value"): play(NOTE, S.begin(9, EPOCH), S.relation(7, "note", COLS), b"I" + struct.pack(">I", 7) + b"N" + struct.pack(">H", 6) + b"b\0\0\0\0")


def test_snapshots():
    """a snapshot sees what had ended when it was taken; numbers of 32 bits in the log, of 64 in the snapshot"""
    s = Snapshot("100:105:101,103"); assert [x for x in range(95, 110) if s.sees(x)] == [95, 96, 97, 98, 99, 100, 102, 104]
    e = 5 << 32; s = Snapshot(f"{e - 3}:{e + 4}:{e - 2},{e + 1}"); assert s.sees(2 ** 32 - 3) and not s.sees(2 ** 32 - 2) and s.sees(2 ** 32 - 1) and s.sees(0) and not s.sees(1) and s.sees(3) and not s.sees(4) and not s.sees(9)
    assert Snapshot("7:7:").sees(6) and not Snapshot("7:7:").sees(7)
    with pytest.raises(ValueError): Snapshot("7:x:")
