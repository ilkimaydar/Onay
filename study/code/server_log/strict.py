"""strict.py: what a PostgreSQL server checks before it runs a statement, and SQLite does not. For rehearsals and tests only (needs the parser library pglast; there is no server here).

The first run on a server (CP5-60b) stopped at a query that the grammar of PostgreSQL and SQLite both accept: ORDER BY "prio" is ambiguous. So every text that the job sends is now also held against the rules that
come after the grammar, for the small part of the language that this job uses:
  names     tables, columns, aliases and prepared statements exist; a bare name is not ambiguous; an output column has the name that the server gives it (CASE ... ELSE prio END is called prio)
  order     a bare name in ORDER BY means the output column of that name, if there is one; in GROUP BY the column of the table
  types     both sides of a comparison, the values of CASE, COALESCE, IN, UNION and of a new row have to fit; a condition is a truth value and no number
  totals    no total in WHERE; beside a total only columns of GROUP BY
  sessions  a prepared statement belongs to one connection and its name is free there
Where the server would accept a text but understand it in another way than SQLite, this is refused, too. What this file does not know, it refuses: a person looks at it before it is sent.
"""
import json
import re

from pglast import ast as A
from pglast import enums as N
from pglast.parser import parse_plpgsql_json, parse_sql

NUMBER = ("int", "big", "numeric", "float")
TYPE = {"int4": "int", "integer": "int", "int8": "big", "bigint": "big", "bigserial": "big", "varchar": "text", "text": "text", "bool": "bool", "boolean": "bool", "numeric": "numeric", "float8": "float", "oid": "oid", "regclass": "regclass", "pg_lsn": "lsn", "name": "name"}
CALLS = {"pg_current_snapshot": ((), "snapshot"), "pg_current_xact_id": ((), "xid8"), "pg_logical_emit_message": (("bool", "text", "text"), "lsn"), "pg_prewarm": (("regclass",), "big"), "pg_reload_conf": ((), "bool"), "pg_current_wal_insert_lsn": ((), "lsn"), "pg_wal_lsn_diff": (("lsn", "lsn"), "numeric"),
         "pg_create_logical_replication_slot": (("name", "name"), None), "pg_drop_replication_slot": (("name",), "void"), "pg_terminate_backend": (("int",), "bool"), "pg_backend_pid": ((), "int")}
SYSTEM = {"pg_class": [("oid", "oid"), ("relname", "name")], "pg_index": [("indexrelid", "oid"), ("indrelid", "oid")]}
TOTALS = ("count", "sum", "avg", "max", "min")


class Refused(Exception):
    """the server would refuse this text, or would understand it in another way than SQLite"""


class Scope:
    """the tables that one query can name; up: the query around it"""

    def __init__(self, up=None): self.rel, self.up, self.bare, self.totals = {}, up, [], 0

    def add(self, name, cols):
        if name in self.rel: raise Refused(f'table name "{name}" specified more than once')
        self.rel[name] = cols

    def find(self, f):
        s = self
        while s is not None:
            if len(f) == 1:
                hit = [(a, t) for a, cs in s.rel.items() for c, t in cs if c == f[0]]
                if len(hit) > 1: raise Refused(f'column reference "{f[0]}" is ambiguous')
                if hit: return s, ("column", id(s), hit[0][0], f[0]), hit[0][1]
            elif f[0] in s.rel:
                hit = [t for c, t in s.rel[f[0]] if c == f[1]]
                if len(hit) != 1: raise Refused(f"column {'.'.join(f)} " + ("is ambiguous" if hit else "does not exist"))
                return s, ("column", id(s), *f), hit[0]
            s = s.up
        raise Refused(f'column "{f[0]}" does not exist' if len(f) == 1 else f'missing FROM-clause entry for table "{f[0]}"')


def called(e):
    """(strength, name) of an output column without AS, as the server chooses it"""
    if isinstance(e, A.ColumnRef): n = [x.sval for x in e.fields if isinstance(x, A.String)]; return (2, n[-1]) if n else (0, None)
    if isinstance(e, A.FuncCall): return 2, e.funcname[-1].sval
    if isinstance(e, A.TypeCast): s, n = called(e.arg); return (s, n) if s > 1 else (1, e.typeName.names[-1].sval)
    if isinstance(e, A.CaseExpr): s, n = called(e.defresult); return (s, n) if s > 1 else (1, "case")
    if isinstance(e, A.CoalesceExpr): return 2, "coalesce"
    if isinstance(e, A.RowExpr): return 2, "row"
    if isinstance(e, A.A_ArrayExpr): return 2, "array"
    if isinstance(e, A.SubLink):
        if e.subLinkType == N.SubLinkType.EXISTS_SUBLINK: return 2, "exists"
        if e.subLinkType == N.SubLinkType.EXPR_SUBLINK: t = e.subselect.targetList[0]; return 2, t.name or called(t.val)[1] or "?column?"
    return 0, None


def fits(v, t):
    """can this quoted text be read as a value of the type?"""
    if v is None or t in ("text", "name", "unknown"): return True
    if t in ("int", "big"): return bool(re.fullmatch(r"\s*[+-]?\d+\s*", v))
    if t in ("numeric", "float"): return bool(re.fullmatch(r"\s*[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*", v, re.I))
    if t == "bool": return v.strip().lower() in ("t", "f", "true", "false", "yes", "no", "on", "off", "1", "0")
    if t == "lsn": return bool(re.fullmatch(r"[0-9A-Fa-f]{1,8}/[0-9A-Fa-f]{1,8}", v))
    if t.endswith("[]"): return v == "{}"
    return t == "regclass"


class Session:
    """one connection; tables: function that gives {table: [(column, type)]} of its database at this moment"""

    def __init__(self, tables): self.tables, self.prepared, self.functions, self.seen, self.params, self.shape = tables, {}, {}, set(), (), None

    def check(self, sql):
        """raises Refused if the server would refuse the text or read it in another way"""
        t = self.tables(); shape = tuple(sorted((k, tuple(v)) for k, v in t.items()))
        if shape != self.shape: self.shape, self.seen = shape, set()
        if sql in self.seen: return
        for r in parse_sql(sql): self.statement(r.stmt, t)
        if len(self.seen) < 50000 and not sql.startswith(("PREPARE", "DEALLOCATE", "CREATE")): self.seen.add(sql)

    # ---- statements
    def statement(self, q, tables):
        self.cat = tables; self.params = ()
        if isinstance(q, A.SelectStmt): return self.select(q)
        if isinstance(q, A.PrepareStmt):
            if q.name in self.prepared: raise Refused(f'prepared statement "{q.name}" already exists')
            self.params = tuple(self.type(x) for x in q.argtypes or ()); p = self.params; out = self.select(q.query) if isinstance(q.query, A.SelectStmt) else self.statement(q.query, tables); self.prepared[q.name] = p, out; return out
        if isinstance(q, A.ExecuteStmt):
            if q.name not in self.prepared: raise Refused(f'prepared statement "{q.name}" does not exist')
            want, out = self.prepared[q.name]; have = [self.expr(x, Scope()) for x in q.params or ()]
            if len(have) != len(want): raise Refused(f'wrong number of parameters for prepared statement "{q.name}"')
            for h, w in zip(have, want): self.assign(h, w, f"parameter of {q.name}")
            return out
        if isinstance(q, A.ExplainStmt): self.statement(q.query, tables); return [("QUERY PLAN", "text", None)]
        if isinstance(q, A.InsertStmt): return self.insert(q)
        if isinstance(q, A.UpdateStmt): return self.update(q)
        if isinstance(q, A.DeleteStmt):
            if q.usingClause: raise Refused("DELETE ... USING is not known here")
            s = Scope(self.outer()); self.source(q.relation, s); return self.condition(q.whereClause, s, "WHERE")
        if isinstance(q, A.IndexStmt):
            cs = dict(self.table(q.relation.relname))
            for p in q.indexParams:
                if p.name not in cs: raise Refused(f'column "{p.name}" does not exist')
            return []
        if isinstance(q, A.TruncateStmt): return [self.table(r.relname) for r in q.relations] and []
        if isinstance(q, A.CreateStmt):
            names = [c.colname for c in q.tableElts]
            if q.relation.relname in self.cat: raise Refused(f'relation "{q.relation.relname}" already exists')
            if len(set(names)) < len(names): raise Refused("a column is specified more than once")
            return [self.type(c.typeName) for c in q.tableElts] and []
        if isinstance(q, A.CreateFunctionStmt): self.functions[q.funcname[-1].sval] = None; return []      # its text comes with body()
        if isinstance(q, A.CreateTrigStmt): return self.trigger(q)
        if isinstance(q, (A.TransactionStmt, A.VariableSetStmt, A.VariableShowStmt, A.AlterTableStmt, A.VacuumStmt, A.CheckPointStmt, A.CreateExtensionStmt, A.CreatePublicationStmt, A.AlterSystemStmt, A.DeallocateStmt, A.CreatedbStmt, A.DropdbStmt, A.ReplicaIdentityStmt)): return []
        raise Refused(f"a statement of a kind that nobody has looked at: {type(q).__name__}")

    def outer(self): return getattr(self, "around", None)

    def body(self, sql):
        """a function in PL/pgSQL: its statements are checked when the trigger tells the table"""
        name = re.search(r"CREATE FUNCTION (\w+)", sql)[1]; texts = []

        def walk(x):
            if isinstance(x, dict):
                if "query" in x and "parseMode" in x: texts.append((x["query"], x["parseMode"]))
                for y in x.values(): walk(y)
            elif isinstance(x, list): [walk(y) for y in x]
        walk(json.loads(parse_plpgsql_json(sql))); self.functions[name] = texts

    def trigger(self, q):
        f = q.funcname[-1].sval; cs = self.table(q.relation.relname)
        if self.functions.get(f) is None: raise Refused(f"function {f}() does not exist")
        self.around = Scope(); self.around.add("new", cs); self.around.add("old", cs); self.around.add("", [("tg_op", "text")])
        try:
            for text, mode in self.functions[f]:
                for r in parse_sql(text if mode == 0 else "SELECT " + text): self.statement(r.stmt, self.cat)
        finally: self.around = None
        return []

    def table(self, name):
        if name in self.cat: return self.cat[name]
        if name in SYSTEM: return SYSTEM[name]
        raise Refused(f'relation "{name}" does not exist')

    def type(self, t):
        n = t.names[-1].sval
        if n not in TYPE: raise Refused(f"a type that nobody has looked at: {n}")
        return TYPE[n] + ("[]" if t.arrayBounds else "")

    def assign(self, have, want, where):
        """may the value go into a column or a parameter of this type without a word?"""
        t, c = have
        if t == "unknown" and fits(c[1], want) or t == want or t in NUMBER and want in NUMBER or t == "text" and want == "name": return
        raise Refused(f"{where} is of type {want} but expression is of type {t}" + (f": {c[1]!r}" if t == "unknown" else ""))

    def insert(self, q):
        cs = self.table(q.relation.relname); names = [c.name for c in q.cols] if q.cols else [c for c, _ in cs]; ty = dict(cs)
        for n in names:
            if n not in ty: raise Refused(f'column "{n}" of relation "{q.relation.relname}" does not exist')
        if len(set(names)) < len(names): raise Refused("a column is specified more than once")
        for row in q.selectStmt.valuesLists or [None]:
            vs = [self.expr(v, Scope(self.outer())) for v in row] if row is not None else [(t, c) for _, t, c in self.select(q.selectStmt)]
            if len(vs) > len(names): raise Refused("INSERT has more expressions than target columns")
            if q.cols and len(vs) < len(names): raise Refused("INSERT has more target columns than expressions")
            for n, v in zip(names, vs): self.assign(v, ty[n], f'column "{n}"')
        return []

    def update(self, q):
        if q.fromClause: raise Refused("UPDATE ... FROM is not known here")
        s = Scope(self.outer()); self.source(q.relation, s); ty = dict(self.table(q.relation.relname)); seen = set()
        for t in q.targetList:
            if t.name not in ty: raise Refused(f'column "{t.name}" of relation "{q.relation.relname}" does not exist')
            if t.name in seen: raise Refused(f'multiple assignments to same column "{t.name}"')
            seen.add(t.name); self.assign(self.expr(t.val, s), ty[t.name], f'column "{t.name}"')
        if s.totals: raise Refused("aggregate functions are not allowed in UPDATE")
        return self.condition(q.whereClause, s, "WHERE")

    def condition(self, e, s, where):
        if e is None: return []
        n = s.totals; self.truth(e, s, where)
        if where == "WHERE" and s.totals > n: raise Refused("aggregate functions are not allowed in WHERE")
        return []

    # ---- queries
    def source(self, f, s):
        if isinstance(f, A.RangeVar): s.add(f.alias.aliasname if f.alias else f.relname, list(self.table(f.relname)))
        elif isinstance(f, A.RangeSubselect):
            if f.alias is None: raise Refused("subquery in FROM must have an alias")
            s.add(f.alias.aliasname, [(n, "text" if t == "unknown" else t) for n, t, _ in self.select(f.subquery, s.up)])
        elif isinstance(f, A.RangeFunction) and f.functions[0][0].funcname[-1].sval == "unnest":
            ts = [self.expr(a, Scope())[0] for a in f.functions[0][0].args]; names = [c.sval for c in f.alias.colnames or ()]
            if any(not t.endswith("[]") for t in ts): raise Refused("unnest needs arrays")
            if len(names) != len(ts): raise Refused(f'table "{f.alias.aliasname}" has {len(ts)} columns available but {len(names)} columns specified')
            s.add(f.alias.aliasname, [(n, t[:-2]) for n, t in zip(names, ts)])
        elif isinstance(f, A.JoinExpr):
            self.source(f.larg, s); self.source(f.rarg, s)
            if f.usingClause or f.isNatural: raise Refused("JOIN ... USING is not known here")
            self.condition(f.quals, s, "JOIN/ON")
        else: raise Refused(f"a source that nobody has looked at: {type(f).__name__}")

    def select(self, q, up=None):
        """[(name, type, form)] of the output columns; two forms are equal exactly if the server takes the expressions for the same"""
        up = up or self.outer(); arms = []
        while q.op != N.SetOperation.SETOP_NONE:
            if not q.all or q.sortClause or q.limitCount: raise Refused("of the set operations only UNION ALL without an order is known here")
            arms.append(q.rarg); q = q.larg
        if arms:
            outs = [self.select(a, up) for a in [q, *reversed(arms)]]
            if len({len(o) for o in outs}) > 1: raise Refused("each UNION query must have the same number of columns")
            return [(outs[0][i][0], self.common([(o[i][1], o[i][2]) for o in outs], "UNION"), None) for i in range(len(outs[0]))]
        s = Scope(up)
        for f in q.fromClause or (): self.source(f, s)
        self.condition(q.whereClause, s, "WHERE"); s.bare = []; out = []
        for t in q.targetList or ():
            if isinstance(t.val, A.ColumnRef) and isinstance(t.val.fields[-1], A.A_Star): raise Refused("SELECT * is not known here")
            ty, c = self.expr(t.val, s); out.append((t.name or called(t.val)[1] or "?column?", ty, c))
        shown, s.bare = s.bare, []; groups = []
        for g in q.groupClause or ():                         # a bare name means the column of the table, only then the output column
            groups.append(self.expr(g, s)[1])
        s.bare = []
        if q.havingClause is not None: self.truth(q.havingClause, s, "HAVING")
        for o in q.sortClause or ():
            e = o.node; n = e.fields[0].sval if isinstance(e, A.ColumnRef) and len(e.fields) == 1 else None; hit = [c for m, _, c in out if m == n] if n else []
            if isinstance(e, A.A_Const): raise Refused("ORDER BY with a number of a column is not known here")
            if any(c != hit[0] for c in hit): raise Refused(f'ORDER BY "{n}" is ambiguous')
            if hit:
                try: same = s.find([n])[1] == hit[0]
                except Refused: same = True                   # only the output column has this name
                if not same: raise Refused(f'ORDER BY "{n}" means the output column, SQLite takes the column of the table')
                continue
            c = self.expr(e, s)[1]
            if q.distinctClause and c not in [x for _, _, x in out]: raise Refused("for SELECT DISTINCT, ORDER BY expressions must appear in select list")
        if q.groupClause or s.totals:
            for c in shown + s.bare:
                if c not in groups: raise Refused(f'column "{c[2]}.{c[3]}" must appear in the GROUP BY clause or be used in an aggregate function')
        for x in (q.limitCount, q.limitOffset):
            if x is not None and self.expr(x, Scope())[0] not in ("int", "big"): raise Refused("argument of LIMIT must be a whole number")
        return out

    # ---- expressions
    def truth(self, e, s, where):
        t, c = self.expr(e, s)
        if not (t == "bool" or t == "unknown" and fits(c[1], "bool")): raise Refused(f"argument of {where} must be type boolean, not type {t}")
        return c

    def common(self, xs, what):
        """the type in which several values meet"""
        known = [t for t, _ in xs if t != "unknown"]
        if not known: return "text"
        t = max(known, key=NUMBER.index) if all(k in NUMBER for k in known) else known[0]
        if any(k != t and not (k in NUMBER and t in NUMBER) for k in known): raise Refused(f"{what} types {' and '.join(sorted(set(known)))} cannot be matched")
        for k, c in xs:
            if k == "unknown" and not fits(c[1], t): raise Refused(f"invalid input syntax for type {t}: {c[1]!r}")
        return t

    def compare(self, a, op, b):
        (x, c), (y, d) = a, b
        if x == "unknown" and y == "unknown": return
        if x == "unknown" or y == "unknown":
            v, t = (c[1], y) if x == "unknown" else (d[1], x)
            if not fits(v, t): raise Refused(f"invalid input syntax for type {t}: {v!r}")
            if t in ("record", "void", "snapshot"): raise Refused(f"operator does not exist: {x} {op} {y}")
            return
        if x == y or x in NUMBER and y in NUMBER or {x, y} <= {"text", "name"} or {x, y} <= {"oid", "regclass", "int"}: return
        raise Refused(f"operator does not exist: {x} {op} {y}")

    def expr(self, e, s):
        """(type, form) of an expression"""
        if isinstance(e, A.ColumnRef):
            home, c, t = s.find([f.sval for f in e.fields]); home.bare.append(c) if not getattr(self, "inside", 0) else None; return t, c
        if isinstance(e, A.A_Const):
            if e.isnull: return "unknown", ("text", None)
            v = e.val
            if isinstance(v, A.Integer): return "int", ("number", v.ival or 0)
            if isinstance(v, A.Float): return ("big" if re.fullmatch(r"\d+", v.fval) and int(v.fval) < 2 ** 63 else "numeric"), ("number", v.fval)
            if isinstance(v, A.Boolean): return "bool", ("truth", bool(v.boolval))
            if isinstance(v, A.String): return "unknown", ("text", v.sval)
            raise Refused(f"a constant that nobody has looked at: {type(v).__name__}")
        if isinstance(e, A.ParamRef):
            if not 1 <= e.number <= len(self.params): raise Refused(f"there is no parameter ${e.number}")
            return self.params[e.number - 1], ("parameter", e.number)
        if isinstance(e, A.A_Expr): return self.operator(e, s)
        if isinstance(e, A.BoolExpr): w = {N.BoolExprType.AND_EXPR: "AND", N.BoolExprType.OR_EXPR: "OR", N.BoolExprType.NOT_EXPR: "NOT"}[e.boolop]; return "bool", (w, *[self.truth(x, s, w) for x in e.args])
        if isinstance(e, A.NullTest): return "bool", ("null", int(e.nulltesttype), self.expr(e.arg, s)[1])
        if isinstance(e, A.CaseExpr):
            if e.arg is not None: raise Refused("CASE with a value is not known here")
            w = [(self.truth(x.expr, s, "CASE/WHEN"), self.expr(x.result, s)) for x in e.args]; d = self.expr(e.defresult, s) if e.defresult is not None else ("unknown", ("text", None)); return self.common([r for _, r in w] + [d], "CASE"), ("case", tuple((c, r[1]) for c, r in w), d[1])
        if isinstance(e, A.CoalesceExpr): xs = [self.expr(x, s) for x in e.args]; return self.common(xs, "COALESCE"), ("coalesce", *[c for _, c in xs])
        if isinstance(e, A.RowExpr): return "record", ("row", *[self.expr(x, s)[1] for x in e.args or ()])
        if isinstance(e, A.A_ArrayExpr): xs = [self.expr(x, s) for x in e.elements or ()]; return self.common(xs, "ARRAY") + "[]", ("array", *[c for _, c in xs])
        if isinstance(e, A.TypeCast): return self.cast(e, s)
        if isinstance(e, A.SubLink): return self.sublink(e, s)
        if isinstance(e, A.FuncCall): return self.call(e, s)
        raise Refused(f"an expression that nobody has looked at: {type(e).__name__}")

    def operator(self, e, s):
        k, op, K = e.kind, e.name[-1].sval, N.A_Expr_Kind
        if k in (K.AEXPR_BETWEEN, K.AEXPR_NOT_BETWEEN, K.AEXPR_IN):
            l = self.expr(e.lexpr, s); r = [self.expr(x, s) for x in e.rexpr]; [self.compare(l, "=" if k == K.AEXPR_IN else ">=", x) for x in r]; return "bool", (int(k), op, l[1], *[c for _, c in r])
        if e.lexpr is None:
            t, c = self.expr(e.rexpr, s)
            if op not in "+-" or t not in NUMBER: raise Refused(f"operator does not exist: {op} {t}")
            return t, (op, c)
        l, r = self.expr(e.lexpr, s), self.expr(e.rexpr, s); form = (int(k), op, l[1], r[1])
        if k in (K.AEXPR_DISTINCT, K.AEXPR_NOT_DISTINCT) or k == K.AEXPR_OP and op in ("=", "<>", "<", ">", "<=", ">="): self.compare(l, op, r); return "bool", form
        if k == K.AEXPR_LIKE:
            if l[0] not in ("text", "unknown") or r[0] not in ("text", "unknown"): raise Refused(f"operator does not exist: {l[0]} ~~ {r[0]}")
            if "\\" in str(r[1][1]): raise Refused("a backslash in LIKE: PostgreSQL takes it for a sign of its own, SQLite does not")
            return "bool", form
        if k == K.AEXPR_OP and op in ("+", "-", "*", "%"):
            if any(t not in NUMBER and not (t == "unknown" and fits(c[1], "int")) for t, c in (l, r)) or l[0] == r[0] == "unknown" or op == "%" and "float" in (l[0], r[0]): raise Refused(f"operator does not exist: {l[0]} {op} {r[0]}")
            return self.common([l, r], op), form
        if op == "/": raise Refused("a division: of two whole numbers it gives a whole number, look whether this is meant")
        raise Refused(f"an operator that nobody has looked at: {op}")

    def cast(self, e, s):
        t, c = self.expr(e.arg, s); to = self.type(e.typeName); form = ("cast", to, c)
        if t == "unknown":
            if not fits(c[1], to): raise Refused(f"invalid input syntax for type {to}: {c[1]!r}")
            if to == "regclass": self.table(c[1])
            return to, form
        if t == to or t in NUMBER and to in NUMBER or to == "text" and t in ("record", "snapshot", "xid8", "lsn", "int", "big", "name") or {t, to} <= {"oid", "regclass"} or t.endswith("[]") and to.endswith("[]") and (t == to or t == "text[]" and all(x[1] is None for x in c[1:])): return to, form
        raise Refused(f"a change of type that nobody has looked at: {t} to {to}")

    def sublink(self, e, s):
        T = N.SubLinkType; out = self.select(e.subselect, s)
        if e.subLinkType == T.EXISTS_SUBLINK: return "bool", ("exists", id(e))
        if len(out) != 1: raise Refused("subquery has too many columns" if e.subLinkType == T.ANY_SUBLINK else "subquery must return only one column")
        t = "text" if out[0][1] == "unknown" else out[0][1]
        if e.subLinkType == T.EXPR_SUBLINK: return t, ("query", id(e))
        if e.subLinkType == T.ANY_SUBLINK: self.compare(self.expr(e.testexpr, s), "=", (t, ("query", None))); return "bool", ("in", id(e))
        raise Refused("a subquery of a kind that nobody has looked at")

    def call(self, e, s):
        n = e.funcname[-1].sval
        if n in TOTALS:
            if getattr(self, "inside", 0): raise Refused("aggregate function calls cannot be nested")
            self.inside = 1
            try: xs = [self.expr(x, s) for x in e.args or ()]
            finally: self.inside = 0
            s.totals += 1; form = (n, bool(e.agg_star), bool(e.agg_distinct), *[c for _, c in xs])
            if e.agg_star: return "big", form
            t = xs[0][0]
            if n == "count": return "big", form
            if n in ("sum", "avg"):
                if t not in NUMBER: raise Refused(f"function {n}({t}) does not exist")
                return {"sum": {"int": "big", "big": "numeric"}.get(t, t), "avg": "float" if t == "float" else "numeric"}[n], form
            if t == "bool": raise Refused(f"function {n}(boolean) does not exist")
            return "text" if t == "unknown" else t, form
        if n not in CALLS: raise Refused(f"a function that nobody has looked at: {n}")
        want, t = CALLS[n]; xs = [self.expr(x, s) for x in e.args or ()]
        if len(xs) != len(want): raise Refused(f"function {n} does not exist with {len(xs)} arguments")
        for x, w in zip(xs, want): self.assign(x, w, f"argument of {n}")
        return t or "record", (n, *[c for _, c in xs])
