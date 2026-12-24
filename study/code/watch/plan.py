"""plan.py: from the SQL text of a write to the preview that is shown and to the test of a single changed row.

A write is an UPDATE, DELETE or INSERT ... VALUES on one governed table with a primary key.
classify() names its class (paper, Table II):
  row      condition and new values depend on the row alone
  first    the same with ORDER BY ... LIMIT n
  extreme  ... WHERE c = (SELECT MAX(c) FROM the same table [WHERE P]) [AND P]
  lookup   the condition or the new values use a value read from one row with a given key
  reads    everything else: watched through the rows that the statement reads (never misses, may be too careful)
A Plan gives the listing (what the approver sees) and, once the listing is known, the parts to watch.
"""
import functools
from dataclasses import dataclass, field

import sqlglot
import sqlglot.expressions as E

VOLATILE = {"random", "rand", "randomblob", "uuid", "gen_random_uuid", "now", "currentdate", "currenttime", "currenttimestamp",
            "current_date", "current_time", "current_timestamp", "today", "getdate", "sysdate", "localtime", "localtimestamp", "date", "datetime", "julianday", "strftime", "unixepoch"}
AGG = (E.Max, E.Min, E.Sum, E.Avg, E.Count, E.ArrayAgg, E.GroupConcat, E.Stddev, E.Variance)


class Refused(ValueError):
    """the statement cannot be previewed faithfully"""


def conj(e):
    """conjuncts of a condition"""
    if e is None:
        return []
    e = e.this if isinstance(e, (E.Where, E.Paren)) and not isinstance(e, E.Subquery) else e
    if isinstance(e, E.And):
        return conj(e.this) + conj(e.expression)
    return [e]


def all_of(cs):
    cs = list(cs)
    return functools.reduce(lambda a, b: E.And(this=a, expression=b), [E.Paren(this=c.copy()) for c in cs]) if cs else None


def volatile(tree):
    for f in tree.find_all(E.Func, E.CurrentDate, E.CurrentTime, E.CurrentTimestamp, E.Rand):
        n = (f.name if isinstance(f, E.Anonymous) else type(f).__name__).lower()
        if n in ("date", "datetime", "julianday", "strftime", "unixepoch") and not any(isinstance(x, E.Literal) and str(x.this).lower() == "now" for x in f.find_all(E.Literal)):
            continue
        if n in VOLATILE:
            return n
    return None


def subqueries(tree):
    return [s for s in tree.find_all(E.Subquery, E.Exists, E.In) if isinstance(s, (E.Subquery, E.Exists)) or s.args.get("query")]


def text(e, dialect):
    return e.sql(dialect=dialect)


@dataclass
class Part:
    """rows of one table whose listing must stay as it was"""
    table: str
    key: str
    names: list                      # what the listing holds, besides the key
    exprs: list                      # SQL of these entries over one row
    where: str | None                # SQL condition over one row
    alias: str
    bound: object = None             # function of the listed entries: False = the row lies behind the bound and does not count
    shown: dict = field(default_factory=dict)

    def select(self, relation):
        return f"SELECT {self.alias}.{self.key}" + "".join(", " + x for x in self.exprs) + f" FROM {relation} AS {self.alias}" + (f" WHERE {self.where}" if self.where else "")


@functools.total_ordering
class Down:
    """turns an order round (ORDER BY ... DESC)"""
    def __init__(self, v): self.v = v
    def __eq__(self, o): return self.v == o.v
    def __lt__(self, o): return o.v < self.v


class Plan:
    def __init__(self, sql, schema, dialect="sqlite"):
        """schema: {table: (key column, [columns])}"""
        self.sql, self.schema, self.dialect = sql, schema, dialect
        trees = [t for t in sqlglot.parse(sql, read=dialect) if t is not None]
        if len(trees) != 1 or not isinstance(trees[0], (E.Update, E.Delete, E.Insert)):
            raise Refused("one UPDATE, DELETE or INSERT is needed")
        self.tree = t = trees[0]
        v = volatile(t)
        if v:
            raise Refused(f"{v} changes by itself")
        tb = t.this.this if isinstance(t.this, E.Schema) else t.this
        if isinstance(t, E.Delete) and t.args.get("tables"):
            raise Refused("more than one target")
        if not isinstance(tb, E.Table):
            raise Refused("no table")
        self.table = self._name(tb.name)
        self.alias = tb.alias or self.table
        self.key, self.cols = schema[self.table]
        self.where = t.args.get("where")
        self.order, self.limit = t.args.get("order"), t.args.get("limit")
        self.sets = []
        if isinstance(t, E.Update):
            for s in t.expressions:
                if not isinstance(s, E.EQ) or not isinstance(s.this, E.Column):
                    raise Refused("SET form")
                c = self._col(s.this.name)
                if c == self.key:
                    raise Refused("the key itself is changed")
                self.sets.append((c, s.expression))
        self.kind = type(t).__name__.lower()
        self.cls, self.why = self.classify()

    def _name(self, n):
        for x in self.schema:
            if x.lower() == n.lower():
                return x
        raise Refused(f"unknown table {n}")

    def _col(self, n):
        for x in self.cols:
            if x.lower() == n.lower():
                return x
        raise Refused(f"unknown column {n}")

    # ---- classes
    def classify(self):
        t = self.tree
        if self.kind == "insert":
            if isinstance(t.expression, E.Values) and not subqueries(t.expression):
                return "row", "given rows"
            return "reads", "rows computed from a query"
        if t.args.get("from_") or t.args.get("from") or t.args.get("using") or t.args.get("joins") or t.find(E.Join):
            return "reads", "join"
        subs = [s for s in subqueries(t)]
        if t.find(E.Window):
            return "reads", "window"
        if self.limit is not None and not subs:
            return "first", "first rows in an order"
        if self.limit is not None:
            return "reads", "first rows and a subquery"
        if not subs:
            return "row", "row condition"
        if self._extreme():
            return "extreme", "rows at the largest or smallest value"
        if all(self._lookup(s) for s in subs):
            return "lookup", "value of one given row"
        return "reads", "totals of other rows" if all(self._total(s) for s in subs) else "rows of other tables or groups"

    @staticmethod
    def _total(s):
        q = s.this if isinstance(s, E.Subquery) else None
        return isinstance(q, E.Select) and len(q.expressions) == 1 and q.expressions[0].find(*AGG) is not None and not q.args.get("group")

    def _extreme(self):
        cs = conj(self.where); hit = None
        for i, c in enumerate(cs):
            if isinstance(c, E.EQ):
                for a, b in ((c.this, c.expression), (c.expression, c.this)):
                    if isinstance(a, E.Column) and isinstance(b, E.Subquery) and isinstance(b.this, E.Select):
                        hit = (i, a, b.this)
        if hit is None or any(subqueries(e) for _, e in self.sets) or sum(bool(subqueries(c)) or isinstance(c, E.Exists) for c in cs) != 1:
            return None
        i, a, q = hit
        if len(q.expressions) != 1 or not isinstance(q.expressions[0].unalias(), (E.Max, E.Min)) or any(q.args.get(k) for k in ("group", "having", "limit", "order", "joins", "distinct")):
            return None
        f = q.expressions[0].unalias(); src = q.args.get("from_") or q.args.get("from")
        if src is None or not isinstance(src.this, E.Table) or src.this.name.lower() != self.table.lower() or not isinstance(f.this, E.Column) or f.this.name.lower() != a.name.lower():
            return None
        strip = lambda e: E.Paren(this=e.copy()).transform(lambda n: E.column(n.name) if isinstance(n, E.Column) else n).this.sql()
        inner = {strip(x) for x in conj(q.args.get("where"))}; outer = {strip(x) for j, x in enumerate(cs) if j != i}
        if not inner <= outer:                                    # the affected rows must satisfy the inner condition
            return None
        # conditions of the outer statement alone select among the rows at the extreme: allowed only if there are none
        if outer - inner:
            return None
        return a, isinstance(f, E.Max), [x for j, x in enumerate(cs) if j != i]

    def _lookup(self, s):
        q = s.this if isinstance(s, E.Subquery) else None
        if not isinstance(q, E.Select) or len(q.expressions) != 1 or any(q.args.get(k) for k in ("group", "having", "joins", "distinct", "order")):
            return None
        y = q.expressions[0].unalias(); src = q.args.get("from_") or q.args.get("from")
        if not isinstance(y, E.Column) or src is None or not isinstance(src.this, E.Table):
            return None
        try:
            u = self._name(src.this.name)
        except Refused:
            return None
        ukey, ucols = self.schema[u]; cs = conj(q.args.get("where"))
        if len(cs) != 1 or not isinstance(cs[0], E.EQ):
            return None
        a, b = cs[0].this, cs[0].expression
        if isinstance(a, E.Literal):
            a, b = b, a
        if not (isinstance(a, E.Column) and a.name.lower() == ukey.lower() and isinstance(b, (E.Literal, E.Neg))):
            return None
        return u, ukey, next((c for c in ucols if c.lower() == y.name.lower()), None), b

    # ---- what is shown
    def _own(self, trees):
        """columns of the target table that the given expressions use, in table order"""
        used = set()
        for e in trees:
            if e is None:
                continue
            for c in e.find_all(E.Column):
                if any(isinstance(p, (E.Subquery, E.Exists)) for p in self._up(c, e)):
                    continue
                used.add(c.name.lower())
        return [c for c in self.cols if c.lower() in used and c != self.key]

    @staticmethod
    def _up(node, stop):
        p = node.parent
        while p is not None and p is not stop.parent:
            yield p
            p = p.parent

    def _row_part(self, where, sets, order=()):
        d = self.dialect
        shown = self._own([where] + [e for _, e in sets] + list(order))
        shown += [c for c, _ in sets if c not in shown]
        names = list(shown) + [c + " new" for c, _ in sets] + [f"order {i}" for i in range(len(order))]
        q = lambda c: f"{self.alias}.{c}"
        exprs = [q(c) for c in shown] + [f"({text(e, d)})" for _, e in sets] + [f"({text(e, d)})" for e in order]
        w = all_of(conj(where)) if where is not None else None
        return Part(self.table, self.key, names, exprs, text(w, d) if w is not None else None, self.alias)

    def preview(self, run):
        """run(sql) -> rows. Takes the preview, returns (rows of the listing, parts to watch)."""
        d = self.dialect
        if self.cls == "row":
            if self.kind == "insert":
                return self._insert(run)
            p = self._row_part(self.where, self.sets); rows = run(p.select(self.table)); p.shown = {r[0]: tuple(r[1:]) for r in rows}
            return rows, [p]
        if self.cls == "first":
            terms = [(o.this if isinstance(o, E.Ordered) else o, bool(isinstance(o, E.Ordered) and o.args.get("desc"))) for o in (self.order.expressions if self.order else [])]
            # LIMIT without an order means "any n rows"; the service fixes them by the order of the keys
            p = self._row_part(self.where, self.sets, [e for e, _ in terms]); n = int(self.limit.expression.this); k = len(terms)
            rk = lambda r: tuple((Down((v is not None, v if v is not None else 0)) if desc else (v is not None, v if v is not None else 0)) for v, (_, desc) in zip(r[len(r) - k:], terms)) + (r[0],)
            rows = sorted(run(p.select(self.table)), key=rk)[:n]                     # NULL is the smallest value, as in SQLite; the key breaks ties
            p.shown = {r[0]: tuple(r[1:]) for r in rows}
            if len(rows) == n and n > 0:
                m = rk(rows[-1]); p.bound = lambda r: not (m < rk(r))
            elif n == 0:
                p.bound = lambda r: False
            return rows, [p]
        if self.cls == "extreme":
            a, largest, rest = self._extreme(); w = all_of(rest)
            p = self._row_part(w, self.sets, [a]); al = run(p.select(self.table)); vs = [r[-1] for r in al if r[-1] is not None]
            m = (max(vs) if largest else min(vs)) if vs else None
            rows = [r for r in al if m is not None and r[-1] == m]; p.shown = {r[0]: tuple(r[1:]) for r in rows}
            p.bound = (lambda r: r[-1] is not None) if m is None else (lambda r: r[-1] is not None and (r[-1] >= m if largest else r[-1] <= m))
            return rows, [p]
        if self.cls == "lookup":
            parts = []; tree = self.tree.copy()
            for s in [x for x in tree.find_all(E.Subquery)]:
                u, ukey, y, k = self._lookup(s)
                p = Part(u, ukey, [y], [f"{u}.{y}"], f"{u}.{ukey} = {text(k, d)}", u); got = run(p.select(u)); p.shown = {r[0]: tuple(r[1:]) for r in got}; parts.append(p)
                v = got[0][1] if got else None
                s.replace(E.Null() if v is None else E.Literal.string(v) if isinstance(v, str) else sqlglot.parse_one(repr(v)))
            q = Plan(tree.sql(dialect=d), self.schema, d); rows, ps = q.preview(run)
            return [(f"{p.table}.{p.names[0]} of row", k, *v) for p in parts for k, v in p.shown.items()] + rows, parts + ps      # the looked-up values are shown, too
        return self._reads(run)

    def _insert(self, run):
        t = self.tree; cols = [self._col(c.name) for c in t.this.expressions] if isinstance(t.this, E.Schema) else list(self.cols)
        if self.key not in cols:
            raise Refused("the key of the new row is not given")
        i = cols.index(self.key); ks = []
        for tup in t.expression.expressions:
            ks.append(text(tup.expressions[i], self.dialect))
        p = Part(self.table, self.key, [], [], f"{self.alias}.{self.key} IN ({', '.join(ks)})", self.alias)
        taken = run(p.select(self.table)); p.shown = {r[0]: () for r in taken}
        return taken, [p]                                                  # shown: which of the given keys are taken

    # ---- everything else: the rows that the statement reads
    def _reads(self, run):
        d = self.dialect; parts = []
        refs = [(tb, tb.alias or tb.name) for tb in self.tree.find_all(E.Table)]
        for tb, al in refs:
            name = self._name(tb.name); key, cols = self.schema[name]; low = {c.lower() for c in cols}
            used = set()
            for c in self.tree.find_all(E.Column):
                if (c.table and c.table.lower() == al.lower()) or (not c.table and c.name.lower() in low):
                    used.add(c.name.lower())
            if name == self.table:
                used |= {c.lower() for c, _ in self.sets}
            show = [c for c in cols if c.lower() in used and c != key]
            p = Part(name, key, show, [f"{name}.{c}" for c in show], None, name)
            if any(q.table == p.table and q.names == p.names for q in parts):
                continue
            p.shown = {r[0]: tuple(r[1:]) for r in run(p.select(name))}; parts.append(p)
        if self.kind == "insert":
            return run(text(self.tree.expression, d)), parts
        # the listing itself: the statement's own condition, run by the database
        sel = E.select(E.column(self.key, table=self.alias)); src = self.tree.this.copy(); q = sel.from_(src)
        extra = self.tree.args.get("from_") or self.tree.args.get("from")
        if extra is not None:
            q = q.join(extra.this.copy(), join_type="cross")
        for u in self.tree.args.get("using") or []:
            q = q.join(u.copy(), join_type="cross")
        if self.where is not None:
            q = q.where(self.where.this.copy())
        for c, e in self.sets:
            q = q.select(E.column(c, table=self.alias), E.alias_(e.copy(), c + "_new"))
        if self.order is not None:
            q = q.order_by(*[o.copy() for o in self.order.expressions], E.column(self.key, table=self.alias))
        if self.limit is not None:
            q = q.limit(int(self.limit.expression.this))
        self.listing_sql = q.distinct().sql(dialect=d) if (extra is not None or self.tree.args.get("using")) else q.sql(dialect=d)
        return run(self.listing_sql), parts

    def final(self, rows):
        """the statement to run once the preview is confirmed; first n rows are named by their keys"""
        if self.cls != "first":
            return self.sql
        t = self.tree.copy(); t.set("order", None); t.set("limit", None)
        keys = E.In(this=E.column(self.key), expressions=[E.Literal.string(r[0]) if isinstance(r[0], str) else E.Literal.number(r[0]) for r in rows] or [E.Null()])
        t.set("where", E.Where(this=E.And(this=E.Paren(this=self.where.this.copy()), expression=keys) if self.where is not None else keys)); return t.sql(dialect=self.dialect)

    @property
    def exact(self):
        return self.cls != "reads"
