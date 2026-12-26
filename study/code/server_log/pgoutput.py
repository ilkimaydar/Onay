"""pgoutput.py: reads the log of changes that a PostgreSQL server sends through its own output plugin, pgoutput (protocol version 1, values as text).

Format: documentation of PostgreSQL 16, "Logical Replication Message Formats", compared with src/backend/replication/logical/proto.c of the branch REL_16_STABLE.
Reader.feed(message) takes one message after the other. It returns a Tx when the commit of a transaction has arrived, and None before that.

A Change holds the table, the key, the new row (None: the row is gone) and the old row (None: there was none; NOT_LOGGED: the log does not say, because the table
has only its key as replica identity). A Change without a key says that the table was emptied (TRUNCATE names no rows). A changed key is two changes: the old key goes, the new one comes.
UNCHANGED stands for a long value that the server stores out of line and that the update did not change: the log leaves it out, unless the old row is logged too.
"""
import re
import struct
from collections import namedtuple

EPOCH = 946_684_800_000_000                                   # the server counts microseconds from 2000-01-01, we from 1970-01-01
U16, U32 = struct.Struct(">H"), struct.Struct(">I")
Change = namedtuple("Change", "table key new old")
Tx = namedtuple("Tx", "xid time end changes marks")           # number, time of the commit (microseconds), position behind it, changes, marks (prefix, text)
Rel = namedtuple("Rel", "name identity conv order key")


class _Word:
    def __init__(self, text): self.text = text
    def __repr__(self): return self.text


NOT_LOGGED, UNCHANGED = _Word("<not logged>"), _Word("<unchanged>")
TEXT = bytes.decode
CONV = {16: lambda b: b == b"t", 20: int, 21: int, 23: int, 26: int, 25: TEXT, 1043: TEXT, 700: float, 701: float}      # by the number of the type; every other type is refused


class Reader:
    def __init__(self, schema):
        """schema: {table: (key column, [columns])} of the watched tables; all others are skipped"""
        self.schema, self.rel, self.tx, self.messages = schema, {}, None, 0

    def feed(self, b):
        self.messages += 1; k = b[:1]
        if k == b"U" or k == b"I" or k == b"D":
            self._row(k, b)
        elif k == b"B":
            _, at, xid = struct.unpack_from(">QqI", b, 1); self.tx = (xid, at + EPOCH, [], [])
        elif k == b"C":
            _, _, end, at = struct.unpack_from(">BQQq", b, 1); xid, t, ch, marks = self.tx; self.tx = None
            if at + EPOCH != t: raise ValueError("commit and begin belong to different transactions")
            return Tx(xid, t, end, ch, marks)
        elif k == b"R":
            self._relation(b)
        elif k == b"T":
            n, _ = struct.unpack_from(">IB", b, 1)
            for i in range(n):
                r = self.rel[U32.unpack_from(b, 6 + 4 * i)[0]]
                if r is not None: self.tx[2].append(Change(r.name, None, None, NOT_LOGGED))
        elif k == b"M":
            i = b.index(0, 10); n, = U32.unpack_from(b, i + 1); text = b[i + 5:i + 5 + n].decode()
            if b[1] & 1: self.tx[3].append((b[10:i].decode(), text))         # a message of a transaction; the others stand outside the order of commits and are left out
        elif k not in (b"Y", b"O"):                           # names of own types, origin of a transaction: not needed
            raise ValueError(f"unknown message {k!r}")
        return None

    def _relation(self, b):
        oid, = U32.unpack_from(b, 1); i = b.index(0, 5); space = b[5:i].decode(); j = b.index(0, i + 1); name = b[i + 1:j].decode(); identity = chr(b[j + 1]); n, = U16.unpack_from(b, j + 2); p = j + 4; cols = []
        for _ in range(n):
            q = b.index(0, p + 1); cols.append((b[p + 1:q].decode(), U32.unpack_from(b, q + 1)[0])); p = q + 9          # flag, name, type, modifier
        if space != "public" or name not in self.schema:
            self.rel[oid] = None; return
        key, want = self.schema[name]; names = [c for c, _ in cols]; lack = [c for c in want if c not in names]
        if lack: raise ValueError(f"table {name} has no column {lack} any more")
        bad = [c for c, t in cols if c in want and t not in CONV]
        if bad: raise ValueError(f"type of {name}.{bad} is not supported by this prototype")
        self.rel[oid] = Rel(name, identity, [CONV.get(t, TEXT) for _, t in cols], [names.index(c) for c in want], want.index(key))

    @staticmethod
    def _values(b, i, r):
        """one row from position i: its watched columns in the order of the schema, and the position behind it"""
        n, = U16.unpack_from(b, i); i += 2; v = []
        if n != len(r.conv): raise ValueError("row and relation have different numbers of columns")
        for f in r.conv:
            c = b[i]; i += 1
            if c == 116: m, = U32.unpack_from(b, i); i += 4; v.append(f(b[i:i + m])); i += m         # t
            elif c == 110: v.append(None)                                                            # n
            elif c == 117: v.append(UNCHANGED)                                                       # u
            else: raise ValueError(f"unknown kind of value {chr(c)!r}")
        return tuple([v[j] for j in r.order]), i

    def _row(self, k, b):
        r = self.rel[U32.unpack_from(b, 1)[0]]
        if r is None: return
        out, i, old, was = self.tx[2], 5, NOT_LOGGED, None
        if b[i] != 78:                                        # K: the old key, the other columns are empty; O: the whole old row
            x, j = self._values(b, i + 1, r); was = x[r.key]
            if b[i] == 79: old = x
            elif b[i] != 75: raise ValueError(f"unknown part {chr(b[i])!r}")
            i = j
        if k == b"D":
            out.append(Change(r.name, was, None, old)); return
        if b[i] != 78: raise ValueError("the new row is missing")
        new, _ = self._values(b, i + 1, r); key = new[r.key]
        if k == b"I":
            out.append(Change(r.name, key, new, None)); return
        if old is not NOT_LOGGED and UNCHANGED in new: new = tuple([y if x is UNCHANGED else x for x, y in zip(new, old)])
        if was is not None and was != key: out += [Change(r.name, was, None, old), Change(r.name, key, new, None)]
        else: out.append(Change(r.name, key, new, old))


class Snapshot:
    """what pg_current_snapshot() returns as text, xmin:xmax:open,open,...; says whether it sees a transaction of the log.
    The log gives numbers of 32 bits, the snapshot of 64: a number of the log means the one nearest to xmax."""

    def __init__(self, text):
        if not re.fullmatch(r"\d+:\d+:[\d,]*", text): raise ValueError(f"no snapshot: {text!r}")
        a, b, c = text.split(":"); self.xmin, self.xmax, self.open = int(a), int(b), {int(x) for x in c.split(",") if x}

    def sees(self, xid):
        d = (xid - self.xmax) & 0xFFFFFFFF; x = self.xmax + (d if d < 1 << 31 else d - (1 << 32)); return x < self.xmax and x not in self.open
