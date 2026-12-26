"""standin.py: takes the place of the server when the programs are rehearsed. For tests only; none of its times or counts is a result.

It is no database server: no PostgreSQL, no process, no socket. An SQLite database in the memory of this program answers the queries, and for each committed transaction the functions below write
the messages by hand in the published format of pgoutput (PostgreSQL 16, "Logical Replication Message Formats"). So the reader of the log, the watchers and the whole course of the experiments can be
tried without a server. What cannot be tried here is the server's own part: its settings, slots, processes and times (server.py).
Every text that would go to the server is also held against the grammar of PostgreSQL 16 and against the rules of strict.py if the parser library pglast is installed. The stand-in also keeps the
rules of a server about its visitors: prepared statements belong to one connection, a template that is copied has no other visitors, and the name of a slot is free in the whole cluster.
"""
import json
import re
import sqlite3
import struct
import time
import weakref

import sqlglot

from common import literal
from pgoutput import EPOCH, UNCHANGED

try: from pglast.parser import parse_sql as grammar
except ImportError: grammar = None
try: import strict
except ImportError: strict = None
KIND = {"INTEGER": "int", "BIGINT": "big", "BIGSERIAL": "big", "BOOLEAN": "bool", "VARCHAR": "text", "TEXT": "text"}
OID = {"INTEGER": 23, "BIGINT": 20, "VARCHAR": 1043, "TEXT": 25}
LONG = 2000                                                   # the server stores longer values out of line


# ---- messages
def text(s): return s.encode() + b"\0"
def begin(xid, at, lsn=1): return b"B" + struct.pack(">QqI", lsn, at - EPOCH, xid)
def commit(at, lsn=1, end=2): return b"C" + struct.pack(">BQQq", 0, lsn, end, at - EPOCH)
def relation(oid, name, cols, identity="d", space="public"): return b"R" + struct.pack(">I", oid) + text(space) + text(name) + identity.encode() + struct.pack(">H", len(cols)) + b"".join(bytes([k]) + text(c) + struct.pack(">Ii", t, -1) for c, t, k in cols)
def value(x): return b"n" if x is None else b"u" if x is UNCHANGED else (lambda v: b"t" + struct.pack(">I", len(v)) + v)(("t" if x is True else "f" if x is False else str(x)).encode())
def row(xs): return struct.pack(">H", len(xs)) + b"".join(map(value, xs))
def insert(oid, new): return b"I" + struct.pack(">I", oid) + b"N" + row(new)
def update(oid, new, old=None, key=None): return b"U" + struct.pack(">I", oid) + (b"O" + row(old) if old is not None else b"K" + row(key) if key is not None else b"") + b"N" + row(new)
def delete(oid, old=None, key=None): return b"D" + struct.pack(">I", oid) + (b"O" + row(old) if old is not None else b"K" + row(key))
def truncate(*oids): return b"T" + struct.pack(">IB", len(oids), 0) + b"".join(struct.pack(">I", o) for o in oids)
def message(prefix, content, transactional=1): return b"M" + struct.pack(">BQ", transactional, 1) + text(prefix) + struct.pack(">I", len(content.encode())) + content.encode()


def split(sql):
    """the statements of one text"""
    return [x.strip() for x in re.findall(r"(?:'(?:[^']|'')*'|[^;'])+", sql) if x.strip()]


class Db:
    """one database: the tables, what has been captured since BEGIN, and the messages of all commits"""

    def __init__(self):
        self.lite = sqlite3.connect(":memory:", isolation_level=None, cached_statements=2000); self.lite.execute("PRAGMA case_sensitive_like=ON"); self.tables, self.identity, self.log, self.xid, self.open, self.cap, self.reads, self.kinds = {}, {}, [], 700, False, [], 0, {}

    def table(self, name, cols, key):
        self.tables[name] = (16384 + len(self.tables), cols, key); self.identity[name] = "d"; self.kinds = {**self.kinds, name: [(c, KIND[t]) for c, t in cols]}; self.capture(name)

    def capture(self, name):
        _, cols, _ = self.tables[name]; f = lambda v: "json_array(" + ", ".join(f"{v}.{c}" for c, _ in cols) + ")"; self.lite.create_function("cap", 4, lambda *a: self.cap.append(a))
        for ev, o, n in (("INSERT", "NULL", f("NEW")), ("UPDATE", f("OLD"), f("NEW")), ("DELETE", f("OLD"), "NULL")): self.lite.execute(f"CREATE TEMP TRIGGER IF NOT EXISTS c_{ev}_{name} AFTER {ev} ON main.{name} BEGIN SELECT cap('{name}', '{ev}', {o}, {n}); END")

    def copy(self):
        d = Db(); self.lite.backup(d.lite); d.tables = dict(self.tables); d.identity = dict(self.identity); d.kinds = dict(self.kinds); d.xid = self.xid
        for t in d.tables: d.capture(t)
        return d

    def commit(self):
        """writes the messages of the transaction, first those that describe the tables"""
        cap, self.cap, self.open = self.cap, [], False
        if not cap: return
        self.xid += 1; at = time.time_ns() // 1000; out = [begin(self.xid, at)]
        for t in dict.fromkeys(c[0] for c in cap if c[1] != "MARK"): oid, cols, key = self.tables[t]; out.append(relation(oid, t, [(c, OID[ty], int(self.identity[t] == "f" or c == key)) for c, ty in cols], self.identity[t]))
        for t, ev, o, n in cap:
            if ev == "MARK": out.append(message(o, n)); continue
            oid, cols, key = self.tables[t]; full = self.identity[t] == "f"; k = [c for c, _ in cols].index(key); o = o and json.loads(o); n = n and json.loads(n)
            only = lambda r: [v if i == k else None for i, v in enumerate(r)]; long = lambda v: isinstance(v, str) and len(v) >= LONG
            if ev == "INSERT": out.append(insert(oid, n))
            elif ev == "DELETE": out.append(delete(oid, old=o) if full else delete(oid, key=only(o)))
            elif ev == "TRUNCATE": out.append(truncate(oid))
            else: out.append(update(oid, [UNCHANGED if long(y) and x == y else y for x, y in zip(o, n)], old=o if full else None, key=only(o) if not full and o[k] != n[k] else None))
        self.log.append(out + [commit(at)])


class Con:
    pid = 0

    def __init__(self, db, name=""): self.db, self.name, self.prepared, self.closed = db, name, {}, False; self.strict = strict.Session(lambda: self.db.kinds) if strict else None
    def do(self, sql, args=None): self.query(sql, args, False)
    def close(self): self.closed = True

    def query(self, sql, args=None, rows=True):
        d = self.db; r = None; arrays = None
        if args is not None: parts = re.split(r"(%s|%%)", sql); it = iter(args); arrays = args if any(isinstance(x, list) for x in args) else None; sql = "".join(literal(next(it)) if p == "%s" else "%" if p == "%%" else p for p in parts)
        if self.closed: raise RuntimeError("connection already closed")
        if grammar: grammar(sql)
        many = [sql] if "$$" in sql else split(sql)
        for s in many:
            if self.strict: self.strict.check(s); self.strict.body(s) if "$$" in s else None
            r = self._one(d, s, arrays)
        if not d.open: d.commit()
        return [tuple(x) for x in r] if rows else None

    def _one(self, d, s, arrays):
        up = s.upper()
        if up.startswith("BEGIN"): d.open = True; return []
        if up == "COMMIT": d.commit(); return []
        if up.startswith(("SET ", "CHECKPOINT", "VACUUM", "ANALYZE", "CREATE PUBLICATION", "CREATE EXTENSION", "ALTER SYSTEM", "SELECT PG_PREWARM", "EXPLAIN", "CREATE FUNCTION", "CREATE TRIGGER", "DEALLOCATE")) or "SET STORAGE" in up: return []
        m = re.fullmatch(r"ALTER TABLE (\w+) REPLICA IDENTITY (FULL|DEFAULT)", s, re.I)
        if m: d.identity[m[1]] = "f" if m[2].upper() == "FULL" else "d"; return []
        m = re.fullmatch(r"SELECT pg_logical_emit_message\(true, '((?:[^']|'')*)', '((?:[^']|'')*)'\)", s)
        if m: d.cap.append((None, "MARK", m[1], m[2])); return []
        if s == "SELECT pg_current_snapshot()::text": return [(f"{d.xid + 1}:{d.xid + 1}:",)]
        if s == "SELECT pg_current_xact_id()::text": return [(str(d.xid + 1),)]
        m = re.fullmatch(r"PREPARE (\w+)(?:\([^)]*\))? AS (.*)", s, re.S)
        if m: self.prepared[m[1]] = m[2]; return []
        m = re.fullmatch(r"EXECUTE (\w+)(?:\(.*\))?", s, re.S)
        if m: s = self.prepared[m[1]]
        m = re.fullmatch(r"TRUNCATE (\w+)", s)
        if m: keep = d.cap; d.cap = []; d.lite.execute(f"DELETE FROM {m[1]}"); d.cap = keep + [(m[1], "TRUNCATE", None, None)]; return []
        m = re.fullmatch(r"CREATE TABLE (\w+)\((\w+) (\w+) PRIMARY KEY, (.*)\)", s)
        if m: cols = [(m[2], m[3].upper())] + [tuple(x.split()) for x in m[4].split(", ")]; d.lite.execute(s); d.table(m[1], [(c, t.upper()) for c, t in cols], m[2]); return []
        if "unnest(" in s:                                    # rows sent as arrays
            m = re.search(r"FROM unnest\(.*?\) AS (\w+)\(([\w, ]+)\)( WHERE|$)", s, re.S); cols = m[2].split(", "); d.lite.execute("DROP TABLE IF EXISTS temp._sent"); d.lite.execute(f"CREATE TEMP TABLE _sent({m[2]})"); d.lite.executemany("INSERT INTO _sent VALUES (" + ",".join("?" * len(cols)) + ")", list(zip(*arrays))); s = s[:m.start()] + f"FROM _sent AS {m[1]}" + s[m.start(3):]
        if up.startswith(("CREATE INDEX", "CREATE TABLE")): d.lite.execute(s); return []
        if s.startswith("SELECT"): d.reads += 1
        q = lite(s)
        if q.count(" UNION ALL ") > 400: arms = q.split(" UNION ALL "); return [r for i in range(0, len(arms), 400) for r in d.lite.execute(" UNION ALL ".join(arms[i:i + 400])).fetchall()]      # SQLite takes at most 500 at once, PostgreSQL has no such limit
        return d.lite.execute(q).fetchall()

    def load(self, table, lines):
        rows = [[None if x == "\\N" else x for x in l.rstrip("\n").split("\t")] for l in lines]; d = self.db; d.lite.execute("BEGIN"); d.lite.executemany(f"INSERT INTO {table} VALUES (" + ",".join("?" * len(rows[0])) + ")", rows); d.lite.execute("COMMIT"); d.cap = []


LITE = {}


def lite(s):
    if s not in LITE:
        if len(LITE) > 20000: LITE.clear()
        x = re.sub(r"ROW\((.*?)\)::text", lambda m: "json_array(" + m[1] + ")", s); LITE[s] = sqlglot.transpile(x, read="postgres", write="sqlite")[0]
    return LITE[s]


def late(folder, every=9, seed=1):
    """The invented tracker of the manuscript opens all its bugs before the first change. In the real ones bugs are born until the end, and most of them are changed soon after, so a transaction can name a bug that the table of the start does not
    hold (the first run on a server stopped there). Here every ninth bug opens among the last changes, too"""
    import os
    import random
    r = random.Random(seed); d = os.path.join(folder, "v02", "toy"); f = lambda n: os.path.join(d, n); rep = json.load(open(f("reports.json"))); new = {b: r.randrange(8_800_000, 9_900_000) for b in list(rep["reports"])[::every]}
    for n in sorted(os.listdir(d)):
        x = json.load(open(f(n)))
        for b, t in new.items():
            if n == "reports.json": x["reports"][b]["opening"] = t
            else: (k, h), = x.items(); us = [u for u in h[b][1:] if u["when"] > t]; h[b] = [{**h[b][0], "when": t}, *us]
        json.dump(x, open(f(n), "w"))


class Stream:
    pid = 0; at = 0; closed = False

    def __init__(self, db, reader): self.db, self.reader, self.i, self.keep = db, reader, len(db.log), None

    def next(self, wait=0.0):
        if self.i >= len(self.db.log): return None
        tx = None
        for b in self.db.log[self.i]:
            if self.keep is not None: self.keep.append(b)
            tx = self.reader.feed(b)
        self.i += 1; return tx

    def done(self): pass
    def close(self): self.closed = True


class Cluster:
    """the same calls as server.Cluster, and the same refusals"""

    def __init__(self, root, name, level): self.name, self.level, self.dbs, self.admin, self.cons, self.slots = name, level, {"postgres": Db()}, Con(Db()), weakref.WeakSet(), {}
    def start(self): return {"server_version": "none: rehearsal", "wal_level": self.level}
    def stop(self): pass
    def tail(self, n=0): return ""
    def create(self, db):
        if db in self.dbs: raise RuntimeError(f'database "{db}" already exists')
        self.dbs[db] = Db()

    def _read(self, slot): s = self.slots[slot][1](); return s is not None and not s.closed

    def copy(self, template, db):
        for s in [s for s, (d, _) in self.slots.items() if d == db]:
            if self._read(s): raise RuntimeError(f'database "{db}" is used by an active logical replication slot')
            del self.slots[s]
        [c.close() for c in list(self.cons) if c.name == db]
        if any(c.name == template and not c.closed for c in self.cons): raise RuntimeError(f'source database "{template}" is being accessed by other users')
        self.dbs[db].lite.close() if db in self.dbs else None          # gives the memory back at once
        self.dbs[db] = self.dbs[template].copy()

    def connect(self, db): c = Con(self.dbs[db], db); self.cons.add(c); return c
    def flush(self, on): pass

    def stream(self, db, reader, tables, slot="w"):
        if slot in self.slots: raise RuntimeError(f'replication slot "{slot}" already exists')
        s = Stream(self.dbs[db], reader); self.slots[slot] = db, weakref.ref(s); return s

    def unslot(self, db, slot="w"):
        if slot in self.slots and self._read(slot): raise RuntimeError(f"the slot {slot} stays in use")
        self.slots.pop(slot, None)

    def clean(self):
        [c.close() for c in list(self.cons)]
        for _, r in self.slots.values(): s = r(); s.close() if s is not None else None
        self.slots.clear()

    def position(self): return "0/0"
    def written(self, a, b): return {"bytes": 0}


def oncpu(pid): return time.process_time_ns()
