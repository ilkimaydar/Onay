"""pgwatch.py: the watcher of the manuscript on the log of a PostgreSQL server.

watch/plan.py, watch/watcher.py and watch/hosts.py are the files of the manuscript, unchanged (PAPER_FILES.sha256). New is only what a server asks for:
  PgPlan      a statement in the language of PostgreSQL: its spelling of "the first n rows", and its place for NULL in an order
  LocalHost   the changed rows of the log lie in an SQLite database in the memory of the watcher, and the conditions are evaluated there: nothing is asked of the server
  ServerHost  the server evaluates the conditions, but only on the changed rows, which are sent as arrays: no table is read
  Follower    takes the transactions of the log one after the other and says which answers have changed; opens a preview while others go on writing
"""
import collections
import re
import sqlite3

import sqlglot
import sqlglot.expressions as E

from pgoutput import NOT_LOGGED, UNCHANGED, Snapshot
from watch.hosts import Host, SQLiteHost, Watch
from watch.plan import Down, Part, Plan, conj
from watch.watcher import MOD, SumWatcher

PG = "postgres"


def first_rows(sql, schema):
    """PostgreSQL has no UPDATE or DELETE with LIMIT. Its usual spelling, WHERE key IN (SELECT key FROM the same table WHERE ... ORDER BY ... LIMIT n), becomes the form that watch/plan.py knows"""
    t = sqlglot.parse_one(sql, read=PG); w = t.args.get("where")
    if not isinstance(t, (E.Update, E.Delete)) or w is None or not isinstance(t.this, E.Table) or len(conj(w)) != 1: return sql
    c = conj(w)[0]; q = c.args.get("query") if isinstance(c, E.In) else None; q = q.this if isinstance(q, E.Subquery) else q
    if not isinstance(q, E.Select) or q.args.get("limit") is None or any(q.args.get(k) for k in ("group", "having", "joins", "distinct", "offset", "with_", "with")) or len(q.expressions) != 1: return sql
    src = (q.args.get("from_") or q.args.get("from")).this; key = schema.get(t.this.name, (None,))[0]; is_key = lambda x: isinstance(x, E.Column) and x.name == key
    if not isinstance(src, E.Table) or src.name != t.this.name or not is_key(c.this) or not is_key(q.expressions[0]): return sql
    inner = {src.name.lower(), src.alias_or_name.lower()}; bare = lambda e: e.copy().transform(lambda n: E.column(n.name) if isinstance(n, E.Column) and n.table.lower() in inner else n)
    for k in ("where", "order", "limit"): t.set(k, bare(q.args[k]) if q.args.get(k) is not None else None)
    return t.sql(dialect=PG)


class PgPlan(Plan):
    def __init__(self, sql, schema):
        super().__init__(first_rows(sql, schema), schema, PG); self.given = sql

    def terms(self):
        """the order of a "first n" statement: (expression, descending, NULL before all others). Without a word, PostgreSQL takes NULL for the largest value"""
        return [(o.this, bool(o.args.get("desc")), bool(o.args.get("nulls_first"))) if isinstance(o, E.Ordered) else (o, False, False) for o in (self.order.expressions if self.order else [])]

    def preview(self, run):
        if self.cls != "first": return super().preview(run)
        terms = self.terms(); p = self._row_part(self.where, self.sets, [e for e, _, _ in terms]); n = int(self.limit.expression.this); k = len(terms)
        rk = lambda r: tuple([((0 if first else 2), 0) if v is None else (1, Down(v) if desc else v) for v, (_, desc, first) in zip(r[len(r) - k:], terms)]) + (r[0],)
        rows = sorted(run(p.select(self.table)), key=rk)[:n]; p.shown = {r[0]: tuple(r[1:]) for r in rows}
        if n == 0: p.bound = lambda r: False
        elif len(rows) == n: m = rk(rows[-1]); p.bound = lambda r: not (m < rk(r))
        return rows, [p]

    def look(self, parts):
        """what the approver sees and what is recorded with it, as queries with the conditions of the given statement, which the server answers by itself: the preview holds exactly if all their results are the
        same as at the start. parts: of the preview; for inner selections they say which columns are shown (a column that only an empty inner list is compared with is not)"""
        if self.kind == "insert": return [self._insert(lambda q: [])[1][0].select(self.table) if self.cls == "row" else self.tree.expression.sql(dialect=PG)]
        p = self._row_part(self.where, self.sets, [e for e, _, _ in self.terms()]); p.exprs = parts[-1].exprs if self.cls == "chain" else p.exprs; q = p.select(self.table); out = []
        if self.cls == "first":                               # with the name of the table: a bare name in ORDER BY means an output column of that name, and PostgreSQL calls the new value CASE ... ELSE prio END also prio
            full = lambda n: E.column(n.name, table=self.alias) if isinstance(n, E.Column) and not n.table else n
            q += " ORDER BY " + "".join(o.copy().transform(full).sql(dialect=PG) + ", " for o in (self.order.expressions if self.order else [])) + f"{self.alias}.{self.key} LIMIT {int(self.limit.expression.this)}"
        if self.cls == "lookup": out = [f"SELECT {ukey}, {y} FROM {u} WHERE {ukey} = {v.sql(dialect=PG)}" for u, ukey, y, v in map(self._lookup, self.tree.find_all(E.Subquery))]
        if self.cls == "chain": out = self.inner()
        return out + [q]


def here(parts):
    """the same parts for the evaluation in the watcher: the text of the conditions in the language of SQLite, everything else shared"""
    lite = lambda x: sqlglot.parse_one(x, read=PG).sql(dialect="sqlite")
    return [Part(p.table, p.key, p.names, [lite(x) for x in p.exprs], lite(p.where) if p.where else None, p.alias, p.bound, p.shown) for p in parts]


class LocalHost(SQLiteHost):
    """our host for SQLite. Its log tables are filled from the log of the server instead of by triggers; the tables themselves stay empty and only give the types"""

    def __init__(self, schema, types, old=False):
        db = sqlite3.connect(":memory:", isolation_level=None, cached_statements=4000); db.execute("PRAGMA case_sensitive_like=ON"); super().__init__(db, schema, old); self.put, self.none, self.size = {}, {}, 0
        for t, (_, cols) in schema.items():
            db.execute(f"CREATE TABLE {t}(" + ", ".join(f"{c} {types[t][c]}" for c in cols) + ")"); self.govern(t); self.none[t] = (None,) * len(cols)
            names = ["_key", "_new", *cols] + (["_old"] + ["old_" + c for c in cols] if old else []); self.put[t] = f"INSERT INTO _log_{t}({', '.join(names)}) VALUES ({','.join('?' * len(names))})"

    def record(self, t, key, new, old):
        r = (key, new is not None) + (new or self.none[t])
        if self.old:
            if old is NOT_LOGGED: raise ValueError(f"the log holds no old rows of {t}: a preview that shows only totals needs REPLICA IDENTITY FULL")
            r += (old is not None,) + (old or self.none[t])
        self.db.execute(self.put[t], r); self.size += 1

    def clear(self):
        """rows that have been judged are dropped now and then; the last one stays, because it marks the position"""
        if self.size > 5000:
            for t in self.schema: self.db.execute(f"DELETE FROM _log_{t} WHERE seq < ?", (self.pos[t],))
            self.size = 0


class OnServer(str):
    """the text of a query that the server has to answer"""


class RivalHost(LocalHost):
    """for the strongest rival: the conditions are tested in the watcher, and the touched previews run again on the tables of the server"""

    def __init__(self, schema, types, server): super().__init__(schema, types); self.server = server
    def run(self, sql, args=()): return self.server(str(sql)) if type(sql) is OnServer else self.db.execute(sql, args).fetchall()


class ServerHost(Host):
    """the queries on the changed rows are answered by the server; the newest images travel as arrays, one for each column"""
    dialect = PG

    def __init__(self, schema, types, ask, prepare=None):
        """ask: runs a query with arrays; prepare: runs a PREPARE, for previews that stay open long enough"""
        super().__init__(schema); self.types, self.ask, self.prepare, self.seq, self.now, self.text = types, ask, prepare, {t: 0 for t in schema}, {t: {} for t in schema}, {}

    def newest(self, t): return f"_changed_{t}"
    def oldest(self, t): raise ValueError("the server evaluates only new rows")
    def position(self, t): return self.seq[t]
    def written(self, t, a): return list(self.now[t])
    def record(self, t, key, new, old): self.now[t][key] = new; self.seq[t] += 1

    def clear(self):
        for x in self.now.values(): x.clear()

    def run(self, sql, args=()):
        if sql not in self.text:
            t = re.search(r"FROM _changed_(\w+) AS \w+", sql)[1]; cols = self.schema[t][1]; ty = [self.types[t][c].lower() + "[]" for c in cols]; sent = ", ".join("%s::" + y for y in ty)
            put = lambda q, arrays: re.sub(r"FROM _changed_\w+ AS (\w+)", lambda m: f"FROM unnest({arrays}) AS {m[1]}({', '.join(cols)})", q)
            if self.prepare: name = f"c{len(self.text)}"; self.prepare(f"PREPARE {name}({', '.join(ty)}) AS " + put(sql, ", ".join(f"${i + 1}" for i in range(len(cols))))); self.text[sql] = t, f"EXECUTE {name}({sent})"
            else: self.text[sql] = t, put(sql.replace("%", "%%"), sent)
        t, q = self.text[sql]; rows = [r for r in self.now[t].values() if r is not None]
        return self.ask(q, [list(x) for x in zip(*rows)] if rows else [[] for _ in self.schema[t][1]])


class Totals(SumWatcher):
    """a preview that shows only a number: h gives the share of one row; needs old and new rows (Proposition 2)"""

    def __init__(self, parts, h):
        self.parts, self.h = parts, h; self.sum = [sum(h(k, x) for k, x in p.shown.items()) % MOD for p in parts]; self.now = list(self.sum)

    def feed(self, i, old, new):
        p = self.parts[i]; add = lambda rows: sum(self.h(r[0], tuple(r[1:])) for r in rows if p.bound is None or p.bound(r)); self.now[i] = (self.now[i] + add(new) - add(old)) % MOD


def number(k, x): return 1                                    # how many rows
def total(j): return lambda k, x: (x[j] or 0) + ((x[j] is not None) << 64)      # the sum of column j and how many values it has


def join(first, then):
    """two answers of step(), one after the other, as one: what has changed twice is as it was"""
    out = dict(first)
    for p, v in then.items():
        if p in out: del out[p]
        else: out[p] = v
    return out


class Follower:
    """all open previews on one log"""

    def __init__(self, schema, types, old=False, ask=None, look=None, keep=10000, watch=None, prepare=None):
        """old: the log holds old rows, and the previews show only totals. ask: the server evaluates the conditions on the changed rows (otherwise the watcher itself), with prepared queries if prepare is given. look: runs a query on the tables; used
        only for long values that the log leaves out. keep: how many transactions back a snapshot may lag behind the log. watch: another watcher than that of the manuscript, for the rival"""
        self.args = (schema, types, old, ask, look, keep); self.schema, self.old, self.ask, self.look = schema, old, ask, look
        self.watch = watch or Watch(ServerHost(schema, types, ask, prepare) if ask else LocalHost(schema, types, old), sums=old, together=True); self.host = self.watch.host
        self.recent, self.lost, self.early, self.server, self.settled, self.hidden = collections.deque(maxlen=keep), {}, [], {}, 0, 0

    # ---- previews
    def add(self, pid, plan, parts, h=None, ready=None):
        """a preview that was taken while nobody wrote; h: only the total of h over its rows was shown; ready: here(parts), if it exists already"""
        self.watch.add(pid, plan, parts if self.ask else ready or here(parts)); self.server[pid] = parts
        if h: self.watch.open[pid] = (*self.watch.open[pid][:2], Totals(parts, h))

    def drop(self, pid): self.watch.drop(pid); del self.server[pid]
    def holds(self, pid): return self.watch.open[pid][2].holds

    def open(self, pid, plan, con, stream, h=None):
        """takes a preview while others write; returns (rows shown, answers that changed on the way). The log is read up to our own mark, which was written after the snapshot, so everything that the snapshot saw
        lies before the mark. A transaction can also stand in the log before a snapshot sees it. The numbers of the transactions tell which ones: they are judged for the new preview once more"""
        con.do("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"); snap = Snapshot(con.query("SELECT pg_current_snapshot()::text")[0][0]); rows, parts = plan.preview(con.query); con.do("COMMIT")
        con.do("SELECT pg_logical_emit_message(true, 'watch', %s)", (f"open {pid}",)); said = self.until(stream, f"open {pid}"); one = Follower(*self.args); one.add(pid, plan, parts, h)
        for tx in self.recent:
            if tx.changes and not snap.sees(tx.xid): one.take(tx)
        one.step(); self.add(pid, plan, parts, h); w = one.watch.open[pid][2]; self.watch.open[pid] = (*self.watch.open[pid][:2], w); self.hidden += not w.holds
        for i, k in getattr(w, "diff", {}): self.watch.lists[parts[i].table].setdefault(k, set()).add((pid, i))
        return rows, said

    # ---- the log
    def until(self, stream, mark, wait=60):
        """reads and judges one transaction after the other up to the one with this mark"""
        said = {}
        while True:
            tx = stream.next(wait)
            if tx is None: raise TimeoutError(f"the log was silent for {wait} s before the mark {mark!r}")
            self.take(tx); said = join(said, self.step())
            if ("watch", mark) in tx.marks: return said

    def take(self, tx):
        """the changes of one committed transaction"""
        for c in tx.changes:
            if c.key is None: self._emptied(c.table); continue
            new = c.new
            if new is not None and UNCHANGED in new:
                self.lost.setdefault(c.table, set()).update(x for x, v in zip(self.schema[c.table][1], new) if v is UNCHANGED); new = tuple([None if v is UNCHANGED else v for v in new])
            self.host.record(c.table, c.key, new, c.old)
        self.recent.append(tx)

    def _emptied(self, t):
        """TRUNCATE: every row is gone, and the log names none. Only listed rows and those that differ matter. What the transaction did before is judged first, so that a row which it has just brought in is among them"""
        self.early.append(self.watch.step()); said = {}
        if not self.old:
            for k in [k for k, x in self.watch.lists[t].items() if x]: self.host.record(t, k, None, NOT_LOGGED)
            return
        for pid, i in self.watch.by[t]:
            w = self.watch.open[pid][2]; was = w.holds; w.now[i] = 0
            if w.holds != was: said = join(said, {pid: w.holds})
        self.early.append(said)

    def step(self):
        """judges everything that was taken; returns the previews whose answer has changed: {id: holds}"""
        said = self.watch.step()
        if self.early:
            for more in [*self.early[1:], said]: self.early[0] = join(self.early[0], more)
            said, self.early = self.early[0], []
        if self.lost: said = self._settle(said)
        self.host.clear(); return said

    def _settle(self, said):
        """a long value was left out of the log: for the previews that use its column, one run of the preview query decides"""
        lost, self.lost = self.lost, {}
        for pid, (_, _, w) in self.watch.open.items():
            if not any(p.table in lost and lost[p.table] & {c.name for x in [*p.exprs, p.where or "1"] for c in sqlglot.parse_one(x, read=PG).find_all(E.Column)} for p in self.server[pid]): continue
            if self.look is None: raise ValueError("the log leaves out a long value: this preview needs REPLICA IDENTITY FULL or a run of its query")
            was = not said.pop(pid) if pid in said else w.holds; self.settled += 1
            for i, p in enumerate(self.server[pid]):
                got = {r[0]: tuple(r[1:]) for r in self.look(p.select(p.table)) if p.bound is None or p.bound(r)}
                for k in {k for j, k in w.diff if j == i} | got.keys() | p.shown.keys():
                    if got.get(k) == p.shown.get(k): w.diff.pop((i, k), None)
                    else: w.diff[i, k] = got.get(k); self.watch.lists[p.table].setdefault(k, set()).add((pid, i))
            if w.holds != was: said[pid] = w.holds
        return said
