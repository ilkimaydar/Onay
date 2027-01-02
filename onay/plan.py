"""plan.py: from the SQL text of a write to the preview that is shown and to the test of a single changed row.

A write is an UPDATE, DELETE or INSERT ... VALUES on one governed table with a primary key.
classify() names its class (the table on the front page):
  row      condition and new values depend on the row alone
  first    the same with ORDER BY ... LIMIT n
  extreme  ... WHERE c = (SELECT MAX(c) FROM the same table [WHERE P]) [AND P]
  lookup   the condition or the new values use a value read from one row with a given key
  chain    ... use the results of inner selections, each of which judges a row by itself and by the results of the selections inside it;
           the preview records these results with their keys
  reads    everything else: watched through the rows that the statement reads (never misses, may be too careful)
A Plan gives the listing (what the approver sees) and, once the listing is known, the parts to watch.

ORDER BY ... LIMIT is read as the database reads it: NULLS FIRST / LAST, LIMIT -1 for no bound, values of several kinds in one column.
Refused, because the planner would read only a part of them: an OFFSET other than "LIMIT 0, n", a LIMIT that is not a whole number,
LIMIT beside FROM or USING, a column number in ORDER BY and, for class first, COLLATE in ORDER BY and an ORDER BY that the database does not take (a total, for one).

The rule is to refuse rather than guess. Before preview() takes a listing it also refuses (unfollowed()): WITH, a conflict clause, DEFAULT VALUES,
a schema prefix on a table, IN followed by a table name, ORDER BY without LIMIT, functions that read the clock or the connection,
rowid under a name that the table does not declare, and a subquery in SET that reads the table being changed and may be worked out after
rows have changed. Where SQL takes one value out of several rows, the class chain gives way to the class reads.
What only the database can say is in guard.py.
"""
import functools
from dataclasses import dataclass, field

import sqlglot
import sqlglot.expressions as E
from sqlglot.errors import ParseError

from .hosts import column_types

VOLATILE = {"random", "rand", "randomblob", "uuid", "gen_random_uuid", "now", "currentdate", "currenttime", "currenttimestamp",
            "current_date", "current_time", "current_timestamp", "today", "getdate", "sysdate", "localtime", "localtimestamp", "date", "datetime", "julianday", "strftime", "unixepoch"}
AGG = (E.Max, E.Min, E.Sum, E.Avg, E.Count, E.ArrayAgg, E.GroupConcat, E.Stddev, E.Variance)
TIMED = {"date", "time", "datetime", "julianday", "unixepoch", "strftime", "timediff"}      # they read the clock when no time is given
COUNTERS = {"changes", "total_changes", "last_insert_rowid"}                               # what the connection did last
CLOCK = ("now", "subsec", "subsecond")                                                     # as a time value each of these reads the clock
ROWID = {"rowid", "_rowid_", "oid"}
COMPARE = (E.EQ, E.NEQ, E.GT, E.GTE, E.LT, E.LTE, E.NullSafeEQ, E.NullSafeNEQ)


def affinity(declared):
    """the type affinity that SQLite gives a column of this declared type: it decides how two values are compared"""
    d = (declared or "").upper()
    if "INT" in d:
        return "number"
    if "CHAR" in d or "CLOB" in d or "TEXT" in d:
        return "text"
    return "none" if "BLOB" in d or not d else "number"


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


def literal(v):
    """a value read from the database, written into a statement"""
    return E.Null() if v is None else E.Literal.string(v) if isinstance(v, str) else E.convert(v)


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


def whole(e):
    """the value of a whole-number literal, also signed or in parentheses; None for anything else"""
    sign = 1
    while isinstance(e, (E.Paren, E.Neg, E.Pos)):
        sign, e = -sign if isinstance(e, E.Neg) else sign, e.this
    return sign * int(e.this) if isinstance(e, E.Literal) and not e.is_string and e.this.isdigit() else None


def of_the_write(sql, dialect, word):
    """is the keyword written outside all parentheses, so that it belongs to the write itself?"""
    depth = 0
    for k in sqlglot.Dialect.get_or_raise(dialect).tokenize(sql):
        depth += {"L_PAREN": 1, "R_PAREN": -1}.get(k.token_type.name, 0)
        if depth == 0 and k.token_type.name == word:
            return True
    return False


def rank(v):
    """where a value stands among values of other kinds, as in SQLite: numbers, then texts, then blobs"""
    return (2 if isinstance(v, bytes) else 1 if isinstance(v, str) else 0), v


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
        try:
            trees = [t for t in sqlglot.parse(sql, read=dialect) if t is not None]
        except ParseError:
            if of_the_write(sql, dialect, "OFFSET"):
                raise Refused("OFFSET in a write is not supported") from None
            raise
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
        self.most = self._most()                 # LIMIT: at most so many rows; negative: no bound; None: no LIMIT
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
        self.by_text = self.cls, self.why        # preview() can go from this class to reads, for the data of one call
        self.terms = self._terms()
        self.before = 0                          # listed entries before the first row of the table: the looked-up and recorded values
        self.new_at = []                         # where the new values of SET stand in the listed entry of a row

    def _most(self):
        """the number after LIMIT; what would be read only in part is refused"""
        lim = self.limit
        if self.tree.args.get("offset") is not None:
            raise Refused("OFFSET in a write is not supported")
        if lim is None:
            return None
        x = lim.args.get("expression") if isinstance(lim, E.Limit) else None
        n = -1 if isinstance(x, E.Var) and x.name.upper() == "ALL" else whole(x)      # Var ALL: how sqlglot reads a negative LIMIT
        if n is None or lim.this is not None or lim.expressions or lim.args.get("limit_options"):
            raise Refused("only LIMIT with a whole number is supported in a write")
        off = lim.args.get("offset")
        if off is not None and (whole(off) is None or whole(off) > 0):                # a negative offset is none
            raise Refused("OFFSET in a write is not supported")
        return n

    def _terms(self):
        """ORDER BY of a statement with LIMIT: (expression, descending, NULLs first) of every term, as the dialect reads it"""
        if self.limit is None or self.order is None:
            return []
        r = []
        for o in self.order.expressions:
            e = o.this
            if whole(e) is not None:
                raise Refused("a column number in ORDER BY is not supported in a write with LIMIT")
            if self.cls == "first" and e.find(E.Collate) is not None:                  # the planner compares the values itself
                raise Refused("COLLATE in ORDER BY is not supported in a write with LIMIT")
            r.append((e, bool(o.args.get("desc")), bool(o.args.get("nulls_first"))))
        return r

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
        if t.args.get("from_") or t.args.get("from") or t.args.get("using") or t.args.get("joins") or any(not any(isinstance(p, E.Select) for p in self._up(j, t)) for j in t.find_all(E.Join)):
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
        if self.canonical() is not None:
            return "chain", "rows found by inner selections"
        if t.find(E.Join):
            return "reads", "join"
        return "reads", "totals of other rows" if all(self._total(s) for s in subs) else "rows of other tables or groups"

    @staticmethod
    def _total(s):
        q = s.this if isinstance(s, E.Subquery) else None
        return isinstance(q, E.Select) and len(q.expressions) == 1 and q.expressions[0].find(*AGG) is not None and not q.args.get("group")

    def _extreme(self, strict=False):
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
        if strict and (not self._simple(q) or any(c.table and c.table.lower() != src.this.alias_or_name.lower() for c in q.find_all(E.Column))):
            return None                                           # the inner selection reads the outer row, or is not a plain one
        strip = lambda e: E.Paren(this=e.copy()).transform(lambda n: E.column(n.name) if isinstance(n, E.Column) else n).this.sql()
        inner = {strip(x) for x in conj(q.args.get("where"))}; outer = {strip(x) for j, x in enumerate(cs) if j != i}
        if not inner <= outer:                                    # the affected rows must satisfy the inner condition
            return None
        # conditions of the outer statement alone select among the rows at the extreme: allowed only if there are none
        if outer - inner:
            return None
        return a, isinstance(f, E.Max), [x for j, x in enumerate(cs) if j != i]

    @staticmethod
    def _simple(q):
        """a selection with nothing but its columns, one table and a condition (a LIMIT, say, would change what it returns)"""
        return not any(v and k not in ("expressions", "from_", "from", "where") for k, v in q.args.items())

    def _lookup(self, s, strict=False):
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
        found = next((c for c in ucols if c.lower() == y.name.lower()), None)
        mine = ("", src.this.alias_or_name.lower())                  # a column of the outer row would be no value of one given row
        if strict and (found is None or not self._simple(q) or a.table.lower() not in mine or y.table.lower() not in mine or isinstance(b, E.Neg) and not isinstance(b.this, E.Literal)):
            return None
        return u, ukey, found, b

    # ---- inner selections (Proposition 1 (e))
    def canonical(self):
        """The statement with every subquery written as nested selections from one table each, "column IN (SELECT column FROM one table WHERE ...)";
        None if a subquery is no selection (groups, totals, first rows, outer joins, windows) or depends on the outer row in another way than EXISTS with one equality."""
        if self.kind == "insert" or self.limit is not None:
            return None
        t = self.tree.copy(); outer = {self.alias.lower(): (self.table, self.key, self.cols)}
        try:
            for _ in range(20):
                s = next((x for x in subqueries(t) if not x.args.get("_done") and not x.meta.get("done")), None)
                if s is None:
                    return t
                if isinstance(s, E.In):
                    q = self._select(s.args["query"].this, outer, None)
                    if q is None: return None
                    q.meta["done"] = True; new = E.In(this=s.this.copy(), query=self._sub(q)); new.meta["done"] = True; s.replace(new)
                elif isinstance(s, E.Exists):
                    link = []; q = self._select(s.this.this if isinstance(s.this, E.Subquery) else s.this, outer, link)
                    if q is None: return None
                    new = E.In(this=link[0].copy(), query=self._sub(q)); new.meta["done"] = True; s.replace(E.func("COALESCE", new, E.false()))      # EXISTS is never unknown
                else:
                    q = self._select(s.this, outer, None)
                    if q is None: return None
                    s.replace(self._sub(q))
        except (Refused, KeyError):
            pass
        return None

    @staticmethod
    def _sub(q):
        s = E.Subquery(this=q); s.meta["done"] = True; return s

    def _select(self, q, outer, link):
        """one inner query as nested selections; link: gets the outer column of the only equality with the outer row (EXISTS)"""
        if not isinstance(q, E.Select) or any(q.args.get(k) for k in ("group", "having", "limit", "offset", "with_", "with", "laterals", "windows", "qualify")) or q.find(E.Window) or q.find(E.Union):
            return None
        src = q.args.get("from_") or q.args.get("from")
        if src is None or not isinstance(src.this, E.Table) or (link is None and len(q.expressions) != 1):
            return None
        tabs, cs = {}, conj(q.args.get("where"))
        def table(tb):
            n = self._name(tb.name); a = (tb.alias or tb.name).lower()
            if a in tabs or tb.args.get("joins"): raise Refused("alias")
            tabs[a] = (n, *self.schema[n], tb.alias or tb.name); return a
        first = table(src.this)
        for j in q.args.get("joins") or []:
            if not isinstance(j.this, E.Table) or j.args.get("side") or (j.args.get("kind") or "INNER").upper() not in ("INNER", "CROSS") or j.args.get("using") or j.args.get("method"):
                return None
            table(j.this); cs += conj(j.args.get("on"))
        def home(c):
            """alias of a column; ("outer", ...) for a column of the outer row"""
            n = c.name.lower()
            if c.table:
                a = c.table.lower()
                if a in tabs: return a if n in [x.lower() for x in tabs[a][2]] else None
                return "outer" if a in outer else None
            own = [a for a, v in tabs.items() if n in [x.lower() for x in v[2]]]
            return own[0] if len(own) == 1 else None if own else "outer" if any(n in [x.lower() for x in v[2]] for v in outer.values()) else None
        direct = lambda e: [c for c in e.find_all(E.Column) if not any(isinstance(p, E.Select) for p in self._up(c, e))]
        own, edges, corr = {a: [] for a in tabs}, [], []
        for c in cs:
            if any(isinstance(x, AGG) for x in c.find_all(*AGG)) and not subqueries(c): return None
            hs = [home(x) for x in direct(c)]
            if None in hs: return None
            c = c.copy()
            for s in [x for x in subqueries(c)]:                    # selections inside this one: they may not look at the rows outside
                if s.parent is None and s is not c: continue
                if s.meta.get("done"): continue
                if isinstance(s, E.In): r = self._select(s.args["query"].this, {}, None)
                elif isinstance(s, E.Exists): return None
                elif isinstance(s.parent, E.In) and s.parent.args.get("query") is s: continue
                else: r = self._select(s.this, {}, None)
                if r is None: return None
                if isinstance(s, E.In): s.set("query", self._sub(r)); s.meta["done"] = True
                else: s.replace(self._sub(r))
            u = set(hs)
            if "outer" in u:
                if link is None or not (isinstance(c, E.EQ) and isinstance(c.this, E.Column) and isinstance(c.expression, E.Column)) or len(u) != 2: return None
                a, b = (c.this, c.expression) if hs[1] == "outer" else (c.expression, c.this); corr.append((a, b))
            elif len(u) <= 1: own[next(iter(u), first)].append(c)
            elif len(u) == 2 and isinstance(c, E.EQ) and isinstance(c.this, E.Column) and isinstance(c.expression, E.Column): edges.append((hs[0], c.this.name, hs[1], c.expression.name))
            else: return None
        if link is not None:
            if len(corr) != 1: return None
            out = corr[0][0]; root = home(out); link.append(corr[0][1]); own[root].append(E.Not(this=E.Is(this=E.column(out.name, table=tabs[root][3]), expression=E.Null())))
        else:
            out = q.expressions[0].unalias()
            if not isinstance(out, E.Column): return None
            root = home(out)
            if root in (None, "outer"): return None
        if len(edges) != len(tabs) - 1: return None
        seen = set()
        def build(a, col):
            seen.add(a); n, key, _, al = tabs[a]; w = [x for x in own[a]]
            for x, cx, y, cy in edges:
                for p, cp, r, cr in ((x, cx, y, cy), (y, cy, x, cx)):
                    if p == a and r not in seen: i = E.In(this=E.column(cp, table=al), query=self._sub(build(r, cr))); i.meta["done"] = True; w.append(i)
            s = E.select(E.column(col, table=al)).from_(E.alias_(E.to_table(n), al, table=True)); s.meta["done"] = True
            return s.where(all_of(w)) if w else s
        s = build(root, out.name)
        return s if len(seen) == len(tabs) else None

    def inner(self):
        """the inner selections of the canonical statement as SQL that lists their keys and values: what the preview has to record"""
        t = self.canonical(); r = []
        for s in t.find_all(E.Subquery) if t is not None else ():
            q = s.this.copy(); tb = (q.args.get("from_") or q.args.get("from")).this; key = self.schema[self._name(tb.name)][0]
            q.set("expressions", [E.column(key, table=tb.alias or tb.name)] + q.expressions); r.append(q.sql(dialect=self.dialect))
        return r

    def _chain(self, run):
        """records the inner selections from the inside out, puts their values into the statement, and goes on with a statement without subqueries;
        a selection used as one value that has several takes the statement to the class reads: the database has to say which one it takes"""
        d = self.dialect; t = self.canonical(); parts = []; shown = []
        while True:
            s = next((x for x in t.find_all(E.Subquery) if not any(y is not x for y in x.find_all(E.Subquery))), None)
            if s is None:
                break
            q = s.this; tb = (q.args.get("from_") or q.args.get("from")).this; n = self._name(tb.name); al = tb.alias or tb.name; key, cols = self.schema[n]; c = q.expressions[0]; w = q.args.get("where")
            p = Part(n, key, [c.name], [text(c, d)], text(w.this, d) if w is not None else None, al); got = run(p.select(n)); p.shown = {r[0]: tuple(r[1:]) for r in got}; parts.append(p)
            shown += [(f"{n}.{c.name} of row", *r) for r in got]; vs = list(dict.fromkeys(r[1] for r in got))
            if isinstance(s.parent, E.In) and s.parent.args.get("query") is s:
                i = s.parent
                if vs: i.set("query", None); i.set("expressions", [literal(v) for v in vs])
                else: i.replace(E.false())
            elif len(vs) > 1 and d == "sqlite":                     # DuckDB refuses to run such a statement
                self.cls, self.why = "reads", "a selection used as one value has several"
                return self._reads(run)
            else: s.replace(literal(vs[0] if vs else None))
        q = Plan(t.sql(dialect=d), self.schema, d); rows, ps = q.preview(run)
        self.before, self.new_at = len(shown) + q.before, q.new_at
        return shown + rows, parts + ps

    # ---- refuse rather than guess
    def unfollowed(self):
        """Why a preview would not be true to the statement, or None. preview() asks this; classify() does not,
        so the classes and the counts over the corpus stay as they are."""
        t = self.tree
        if t.find(E.With):
            return "WITH is not supported in a write"
        if t.args.get("alternative") or t.args.get("conflict"):
            return "a conflict clause (OR REPLACE, OR IGNORE, ON CONFLICT and the like) is not supported in a write"
        if self.kind == "insert" and t.expression is None:
            return "DEFAULT VALUES does not give the new row"
        if any(x.db or x.catalog for x in t.find_all(E.Table)):
            return "a table name with a schema prefix is not supported in a write"
        if any(x.args.get("field") is not None for x in t.find_all(E.In)):
            return "IN followed by the name of a table is not supported in a write; write IN (SELECT column FROM table)"
        if self.order is not None and self.limit is None:
            return "ORDER BY without LIMIT is not supported in a write"
        for f in t.find_all(E.Func):
            n = (f.name if isinstance(f, E.Anonymous) else "strftime" if isinstance(f, E.TimeToStr) else type(f).__name__).lower()
            given = f.expressions if isinstance(f, E.Anonymous) else f.this
            quoted = [c.name for c in f.find_all(E.Column) if not c.table and c.this.args.get("quoted")]      # SQLite reads "now" as 'now' when no column has the name
            if n in COUNTERS or n in TIMED and (not given or any(x.lower() in CLOCK for x in quoted + [x.this for x in f.find_all(E.Literal) if x.is_string])):
                return f"{n} changes by itself"
        for c in t.find_all(E.Column):
            if c.name.lower() in ROWID and c.name.lower() not in (x.lower() for x in self.schema[self._home(c, t)][1]):
                return f"{c.name} is not kept in the log of changes; name the key column instead"
        if self.dialect == "sqlite" and any(self._late(e) for _, e in self.sets):
            return "a subquery in SET reads the table that the statement changes and may be worked out after rows have changed"
        if self.dialect == "sqlite":
            return self._time_values()[0]
        return None

    def _time_values(self):
        """The time values that the date functions of SQLite are given, read from the words of the statement: (why not, columns).
        Followed are a number, NULL, a text that does not ask for the clock, and a column of a governed table (columns: {(table, column)}
        of these, whose rows must not hold 'now'). Anything that the statement works out may come to 'now' and is refused."""
        words = sqlglot.Dialect.get_or_raise("sqlite").tokenize(self.sql)
        kind = [w.token_type.name for w in words]
        tables = [t for t in self.schema if t == self.table or any(x.name.lower() == t.lower() for x in self.tree.find_all(E.Table))]
        aliases = {a.alias.lower() for a in self.tree.find_all(E.Alias)}
        columns = set()
        for i, word in enumerate(words[:-1]):
            name = word.text.lower()
            if name not in TIMED or kind[i + 1] != "L_PAREN" or kind[i] == "STRING" or i and kind[i - 1] == "INTO":
                continue
            given, depth = [[]], 0
            for j in range(i + 2, len(words)):
                if depth == 0 and kind[j] == "R_PAREN":
                    break
                depth += {"L_PAREN": 1, "R_PAREN": -1}.get(kind[j], 0)
                if depth == 0 and kind[j] == "COMMA":
                    given.append([])
                else:
                    given[-1].append(j)
            values = given[:2] if name == "timediff" else given[1:2] if name == "strftime" else given[:1]
            if not values or not all(values):
                return f"{name} changes by itself", columns                      # no time value: the clock
            for at in values:
                while len(at) > 2 and kind[at[-2]] == "COLLATE":
                    at = at[:-2]
                while len(at) > 1 and kind[at[0]] == "L_PAREN" and kind[at[-1]] == "R_PAREN":
                    at = at[1:-1]
                if len(at) == 2 and kind[at[0]] in ("DASH", "PLUS") and kind[at[1]] == "NUMBER":
                    at = at[1:]
                last = words[at[-1]].text.lower()
                if len(at) == 1 and kind[at[0]] in ("NUMBER", "NULL"):
                    continue
                if len(at) == 1 and kind[at[0]] in ("STRING", "IDENTIFIER") and last in CLOCK:
                    return f"{name} changes by itself", columns
                if len(at) == 1 and kind[at[0]] == "STRING":
                    continue
                if len(at) in (1, 3) and all(kind[j] == "DOT" for j in at[1::2]) and kind[at[0]] != "STRING":
                    here = {(t, c) for t in tables for c in self.schema[t][1] if c.lower() == last}
                    if here and last not in aliases:
                        columns |= here
                        continue
                    if len(at) == 1 and kind[at[0]] == "IDENTIFIER":              # "2027-01-01": no column has the name, so SQLite takes the text
                        continue
                return f"{name}: its time value is worked out by the statement and could be 'now'; give a column, a number or a text", columns
        return None, columns

    def _late(self, expression):
        """Is a subquery of this SET expression that reads the changed table possibly worked out after rows have changed? SQLite works it out
        once, before the first row changes, only if it looks at no row outside and is reached in every row (not through CASE, coalesce, AND, IN)."""
        found = [s for s in expression.find_all(E.Subquery, E.Exists) if not any(isinstance(p, (E.Subquery, E.Exists)) for p in self._up(s, expression))]
        for s in found:
            if not any(x.name.lower() == self.table.lower() for x in s.find_all(E.Table)):
                continue
            p = s
            while p is not expression:
                p = p.parent
                if not isinstance(p, (E.Paren, E.Add, E.Sub, E.Mul, E.Div, E.Mod, E.Neg, E.DPipe, E.Cast)):
                    return True
            if any(self._source(c, s) is None for c in s.find_all(E.Column)):
                return True
        return False

    def _source(self, c, tree):
        """the table of a column if a selection inside tree has it (the nearest one first, as SQLite looks), else None"""
        for p in self._up(c, tree):
            src = (p.args.get("from_") or p.args.get("from")) if isinstance(p, E.Select) else None
            if src is None:
                continue
            for tb in [src.this] + [j.this for j in p.args.get("joins") or []]:
                name = next((x for x in self.schema if x.lower() == tb.name.lower()), None) if isinstance(tb, E.Table) else None
                if name and (c.table.lower() == tb.alias_or_name.lower() if c.table else c.name.lower() in (x.lower() for x in self.schema[name][1])):
                    return name
        return None

    def _home(self, c, tree):
        """the table of a column, as SQLite finds it: in a selection around it, else the table that is written"""
        return self._source(c, tree) or self.table

    def _alike(self, run):
        """SQLite compares the result of a subquery by the type affinity of its column, and a recorded value that stands in its place has none.
        True if no comparison in the statement can tell the two apart: every such result is stored by SET, used inside an expression,
        or compared with a column of the same affinity (SQLite only). A column without type affinity (declared without a type or as BLOB)
        gives no recorded value: it holds 5 and 5.0, which are equal as values and not the same to a statement."""
        tree = self.canonical() if self.cls == "chain" else self.tree
        types = {}

        def kind(column):
            table = self._home(column, tree)
            if table not in types:
                types[table] = {c.lower(): affinity(t) for c, t in column_types(run, table).items()}
            return types[table].get(column.name.lower(), "number")               # rowid

        def bare(e):
            while isinstance(e, (E.Paren, E.Collate)):
                e = e.this
            return e

        for s in tree.find_all(E.Subquery):
            column = s.this.expressions[0].unalias()
            if isinstance(column, E.Column) and kind(column) == "none":
                return False
            node = s
            while isinstance(node.parent, (E.Paren, E.Collate)):
                node = node.parent
            p = node.parent
            if isinstance(p, E.In):
                if node.arg_key == "expressions":                                 # a value in a list counts without affinity either way
                    continue
                other = p.this if node.arg_key == "query" else None
            elif isinstance(p, COMPARE) or isinstance(p, E.Is) and not isinstance(p.expression, (E.Null, E.Boolean)):
                if p.parent is tree and p.arg_key == "expressions":               # SET column = (subquery): stored, not compared
                    continue
                other = p.expression if node is p.this else p.this
            elif isinstance(p, (E.Between, E.Like, E.ILike, E.Glob, E.Subquery, E.Tuple, E.Values)) or isinstance(p, E.Case) and node.arg_key == "this" \
                    or isinstance(p, E.If) and node.arg_key == "this" and p.parent.args.get("this") is not None:
                other = None
            else:
                continue                                                          # inside arithmetic or a function: no affinity either way
            other = bare(other)
            if not isinstance(other, E.Column) or not isinstance(column, E.Column) or kind(other) != kind(column):
                return False
        return True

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
        self.new_at = [1 + len(shown) + i for i in range(len(sets))]
        names = list(shown) + [c + " new" for c, _ in sets] + [f"order {i}" for i in range(len(order))]
        q = lambda c: f"{self.alias}.{c}"
        exprs = [q(c) for c in shown] + [f"({text(e, d)})" for _, e in sets] + [f"({text(e, d)})" for e in order]
        w = all_of(conj(where)) if where is not None else None
        return Part(self.table, self.key, names, exprs, text(w, d) if w is not None else None, self.alias)

    def preview(self, run):
        """run(sql) -> rows. Takes the preview, returns (rows of the listing, parts to watch); Refused if it would not be true to the statement."""
        why = self.unfollowed()
        if why:
            raise Refused(why)
        if self.dialect == "sqlite":
            for t, c in sorted(self._time_values()[1]):             # a row that holds 'now' would be judged by the clock
                if run(f"SELECT 1 FROM {t} WHERE lower(CAST({c} AS TEXT)) IN ('now', 'subsec', 'subsecond') LIMIT 1"):
                    raise Refused(f"the column {c} of {t} holds 'now' in some row, which a date function reads as the clock")
        self.cls, self.why = self.by_text
        # classify() goes by the shape of the statement alone; before a listing is taken the inner selection has to be a plain one over its own table
        if self.cls == "extreme" and self._extreme(strict=True) is None or self.cls == "lookup" and any(self._lookup(x, strict=True) is None for x in self.tree.find_all(E.Subquery)):
            self.cls, self.why = "reads", "the inner selection is not a plain one over its own table"
        if self.dialect == "sqlite" and self.cls in ("lookup", "chain") and not self._alike(run):
            self.cls, self.why = "reads", "a recorded value would not be compared as the subquery is"
        d = self.dialect
        if self.cls == "row":
            if self.kind == "insert":
                return self._insert(run)
            p = self._row_part(self.where, self.sets); rows = run(p.select(self.table)); p.shown = {r[0]: tuple(r[1:]) for r in rows}
            return rows, [p]
        if self.cls == "first":
            if self.order is not None:                      # the database has to take the order itself: it refuses totals, for one
                try:
                    run(f"SELECT {self.alias}.{self.key} FROM {self.table} AS {self.alias} ORDER BY {', '.join(text(o, d) for o in self.order.expressions)} LIMIT 0")
                except Exception as x:
                    raise Refused(f"ORDER BY: {x}") from None
            # LIMIT without an order means "any n rows"; the service fixes them by the order of the keys
            terms = self.terms; p = self._row_part(self.where, self.sets, [e for e, _, _ in terms]); n = self.most; k = len(terms)
            def rk(r):                                      # the place of a listed row; the key breaks ties
                return tuple((0 if first else 2,) if v is None else (1, Down(rank(v)) if desc else rank(v)) for v, (_, desc, first) in zip(r[len(r) - k:], terms)) + (rank(r[0]),)
            rows = sorted(run(p.select(self.table)), key=rk)
            if n >= 0:
                rows = rows[:n]
            p.shown = {r[0]: tuple(r[1:]) for r in rows}
            if len(rows) == n and n > 0:
                m = rk(rows[-1]); p.bound = lambda r: not (m < rk(r))
            elif n == 0:
                p.bound = lambda r: False
            return rows, [p]
        if self.cls == "extreme":
            a, largest, rest = self._extreme(); w = all_of(rest)
            p = self._row_part(w, self.sets, [a]); al = run(p.select(self.table)); vs = [r[-1] for r in al if r[-1] is not None]
            m = (max(vs, key=rank) if largest else min(vs, key=rank)) if vs else None
            rows = [r for r in al if m is not None and r[-1] == m]; p.shown = {r[0]: tuple(r[1:]) for r in rows}
            p.bound = (lambda r: r[-1] is not None) if m is None else (lambda r: r[-1] is not None and (rank(r[-1]) >= rank(m) if largest else rank(r[-1]) <= rank(m)))
            return rows, [p]
        if self.cls == "lookup":
            parts = []; tree = self.tree.copy()
            for s in [x for x in tree.find_all(E.Subquery)]:
                u, ukey, y, k = self._lookup(s)
                p = Part(u, ukey, [y], [f"{u}.{y}"], f"{u}.{ukey} = {text(k, d)}", u); got = run(p.select(u)); p.shown = {r[0]: tuple(r[1:]) for r in got}; parts.append(p)
                s.replace(literal(got[0][1] if got else None))
            q = Plan(tree.sql(dialect=d), self.schema, d); rows, ps = q.preview(run)
            found = [(f"{p.table}.{p.names[0]} of row", k, *v) for p in parts for k, v in p.shown.items()]
            self.before, self.new_at = len(found) + q.before, q.new_at
            return found + rows, parts + ps                                              # the looked-up values are shown, too
        if self.cls == "chain":
            return self._chain(run)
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
        if self.limit is not None and self.why == "join":          # such a statement could be listed but not run
            raise Refused("LIMIT together with FROM or USING is not supported in a write")
        d = self.dialect; parts = []
        # USING, NATURAL and * read columns that the statement does not name: then every column of the tables read is watched
        wide = any(j.args.get("using") or j.args.get("method") for j in self.tree.find_all(E.Join)) or any(
            isinstance(x, E.Star) or isinstance(x, E.Column) and isinstance(x.this, E.Star) for s in self.tree.find_all(E.Select) for x in s.expressions)
        refs = [(tb, tb.alias or tb.name) for tb in self.tree.find_all(E.Table)]
        for tb, al in refs:
            name = self._name(tb.name); key, cols = self.schema[name]; low = {c.lower() for c in cols}
            used = set()
            for c in self.tree.find_all(E.Column):
                if (c.table and c.table.lower() == al.lower()) or (not c.table and c.name.lower() in low):
                    used.add(c.name.lower())
            if name == self.table:
                used |= {c.lower() for c, _ in self.sets}
            show = [c for c in cols if (wide or c.lower() in used) and c != key]
            # a column without type affinity holds 5 and 5.0, which are equal as values and not the same to a statement: the type is watched, too
            bare = {c.lower() for c, t in column_types(run, name).items() if affinity(t) == "none"} if self.dialect == "sqlite" else set()
            typed = [c for c in show if c.lower() in bare]
            p = Part(name, key, show + [f"typeof {c}" for c in typed], [f"{name}.{c}" for c in show] + [f"typeof({name}.{c})" for c in typed], None, name)
            if any(q.table == p.table and q.names == p.names for q in parts):
                continue
            p.shown = {r[0]: tuple(r[1:]) for r in run(p.select(name))}; parts.append(p)
        if self.kind == "insert":
            self.listing_sql = text(self.tree.expression, d)
            return run(self.listing_sql), parts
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
        self.new_at = [2 + 2 * i for i in range(len(self.sets))]
        if self.order is not None or self.limit is not None:
            q = q.order_by(*[o.copy() for o in (self.order.expressions if self.order else [])], E.column(self.key, table=self.alias))
        if self.limit is not None and self.most >= 0:
            q = q.limit(self.most)
        self.listing_sql = q.distinct().sql(dialect=d) if (extra is not None or self.tree.args.get("using")) else q.sql(dialect=d)
        return run(self.listing_sql), parts

    def final(self, rows):
        """the statement to run once the preview is confirmed. With LIMIT the listed rows are named by their keys:
        SQLite takes ORDER BY and LIMIT in a write only when it was built with an option"""
        if self.limit is None:
            return self.sql
        t = self.tree.copy(); t.set("order", None); t.set("limit", None)
        keys = E.In(this=E.column(self.key), expressions=[E.convert(r[0]) for r in rows] or [E.Null()])
        t.set("where", E.Where(this=E.And(this=E.Paren(this=self.where.this.copy()), expression=keys) if self.where is not None else keys)); return t.sql(dialect=self.dialect)

    @property
    def exact(self):
        return self.cls != "reads"
