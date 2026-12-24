"""reach.py: how many UPDATE, DELETE and INSERT statements written by a language model can be watched from the log alone?

Corpus: gretelai/synthetic_text_to_sql (Hugging Face, Apache-2.0). Each row has a statement and the CREATE TABLE and
INSERT statements of its tables. classify(): class by syntax (watch/plan.py). mix(): test of the class without that code:
SQLite runs the statement itself on small random contents, states with equal previews are mixed row by row (Theorem 1).
Usage: python3 -B reach.py OUT.json [--rows FILE.json] [--jobs 8] [--tests 3000] [--states 60]
"""
import argparse, collections, hashlib, json, multiprocessing as mp, os, random, sqlite3, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sqlglot
import sqlglot.expressions as E
from sqlglot.errors import SqlglotError
from watch.plan import Plan, Refused, subqueries, volatile

CLOCK = {"now", "curdate", "curtime", "getdate", "sysdate", "current_date", "current_timestamp", "current_time", "currentdate", "currenttimestamp", "currenttime", "today", "utc_date", "utc_timestamp", "localtimestamp", "currentdatetime"}
NAMES = {"row": "row condition", "first": "first n rows", "extreme": "largest or smallest value", "lookup": "looked-up value", "chain": "rows found by inner selections, recorded"}


def corpus():
    import pandas as pd
    from huggingface_hub import HfApi, hf_hub_download
    info = HfApi().dataset_info("gretelai/synthetic_text_to_sql"); files = sorted(s.rfilename for s in info.siblings if s.rfilename.endswith(".parquet")); src = []; parts = []
    for f in files:
        p = hf_hub_download("gretelai/synthetic_text_to_sql", f, repo_type="dataset", revision=info.sha)
        src.append({"name": f, "bytes": os.path.getsize(p), "sha256": hashlib.sha256(open(p, "rb").read()).hexdigest()}); parts.append(pd.read_parquet(p, columns=["id", "sql", "sql_context", "sql_task_type"]))
    d = pd.concat(parts, ignore_index=True); print("corpus", info.sha, src, len(d), flush=True)
    return {"source": "hf:gretelai/synthetic_text_to_sql", "revision": info.sha, "licence": "Apache-2.0", "files": src}, d.to_dict("records")


def parse(sql):
    for d in (None, "mysql", "postgres", "sqlite", "tsql"):
        try:
            t = [x for x in sqlglot.parse(sql, read=d) if x is not None]
            if t and not any(isinstance(x, E.Command) for x in t):
                return t, d
        except (SqlglotError, RecursionError, ValueError, AttributeError):
            pass
    return None, None


def still(tree):
    """clock functions get the value they had at the preview"""
    def f(n):
        k = (n.name if isinstance(n, E.Anonymous) else type(n).__name__).lower() if isinstance(n, E.Func) or type(n).__name__ in ("CurrentDate", "CurrentTimestamp", "CurrentTime") else ""
        return E.Literal.string("2024-06-15") if k in CLOCK else n
    return tree.transform(f)


def schema(context):
    """{table: (key, [columns])}, column types, values that the context inserts"""
    ts, _ = parse(context or ""); out, types, vals = {}, {}, collections.defaultdict(list)
    for t in ts or []:
        if isinstance(t, E.Create) and isinstance(t.this, E.Schema):
            n = t.this.this.name; cols = []; key = None
            for c in t.this.expressions:
                if isinstance(c, E.ColumnDef):
                    cols.append(c.name); types[n, c.name] = c.args["kind"].sql() if c.args.get("kind") else ""
                    if any(isinstance(k.kind, E.PrimaryKeyColumnConstraint) for k in c.args.get("constraints") or []): key = c.name if key is None else ""
                elif isinstance(c, E.PrimaryKey):
                    p = [x.name for x in c.expressions]; key = p[0] if len(p) == 1 else ""
            if cols: out[n] = (key or "_rid", cols + ([] if key else ["_rid"]))
        elif isinstance(t, E.Insert) and isinstance(t.expression, E.Values):
            n = (t.this.this if isinstance(t.this, E.Schema) else t.this).name; cs = [c.name for c in t.this.expressions] if isinstance(t.this, E.Schema) else None
            for tup in t.expression.expressions[:6]:
                if isinstance(tup, E.Tuple):
                    c2 = cs or out.get(n, ("", []))[1]
                    for c, v in zip(c2, tup.expressions): vals[n, c].append(v.sql())
    return out, types, vals


def classify(row):
    """-> dict(kind, cls, why) or a reason why the row is not counted"""
    sql = (row["sql"] or "").strip()
    if sql[:6].upper() not in ("UPDATE", "DELETE", "INSERT"):
        return None
    kind = sql[:6].upper(); t, d = parse(sql)
    if t is None: return {"kind": kind, "cls": "unread", "why": "not parsed"}
    if len(t) != 1: return {"kind": kind, "cls": "several", "why": "several statements"}
    if not isinstance(t[0], (E.Update, E.Delete, E.Insert)): return {"kind": kind, "cls": "unread", "why": type(t[0]).__name__}
    s, types, vals = schema(row["sql_context"]); tree = still(t[0])
    v = volatile(tree)
    if v: return {"kind": kind, "cls": "random", "why": v}
    low = {k.lower(): k for k in s}
    for tb in tree.find_all(E.Table):
        if tb.name.lower() not in low: return {"kind": kind, "cls": "unread", "why": "table not in the context"}
    if tree.args.get("with_") or tree.args.get("with"): return {"kind": kind, "cls": "reads", "why": "WITH"}
    if kind == "INSERT" and isinstance(tree.expression, E.Values):
        return {"kind": "INSERT VALUES", "cls": "row" if not subqueries(tree) else "reads", "why": "given rows"}
    try:
        p = Plan(tree.sql(dialect="sqlite"), {k: v for k, v in s.items()}, "sqlite")
    except (Refused, SqlglotError, KeyError, AttributeError, RecursionError) as e:
        return {"kind": kind, "cls": "unread", "why": str(e)[:40] or type(e).__name__}
    return {"kind": "INSERT SELECT" if kind == "INSERT" else kind, "cls": p.cls, "why": p.why}


# ---- test of the class by mixing states; the statement itself is run by SQLite
def lit(e):
    if isinstance(e, E.Neg) and isinstance(e.this, E.Literal): return -(lit(e.this) or 0)
    if isinstance(e, E.Literal):
        if e.is_string: return e.this
        try: return int(e.this)
        except ValueError: return float(e.this)
    return None


def mix(job):
    row, seed, nstates = job; r = random.Random(seed); c = classify(row)
    out = {"cls": c["cls"], "kind": c["kind"]}
    if c["kind"] == "INSERT VALUES":                                   # nothing to mix: holds while the given keys are free
        out["not_run"] = "given rows"; return out
    try:
        t, _ = parse(row["sql"]); tree = still(t[0]); s, types, vals = schema(row["sql_context"]); low = {k.lower(): k for k in s}
        used = list(dict.fromkeys(low[x.name.lower()] for x in tree.find_all(E.Table))); target = low[(tree.this.this if isinstance(tree.this, E.Schema) else tree.this).name.lower()]
        db = sqlite3.connect(":memory:", isolation_level=None)
        for n in used:
            k, cols = s[n]; db.execute(f'CREATE TABLE "{n}"(' + ", ".join(f'"{x}" {"INTEGER PRIMARY KEY" if x == "_rid" else "" if x == k else types.get((n, x), "").split("(")[0].split(" ")[0]}' + (" PRIMARY KEY" if x == k != "_rid" else "") for x in cols) + ")")
        pool = {}
        consts = [v for v in (lit(e) for e in tree.find_all(E.Literal, E.Neg)) if v is not None]
        numbers = [v for v in consts if isinstance(v, (int, float))]; words = [v for v in consts if isinstance(v, str)]
        for n in used:
            k, cols = s[n]
            for x in cols:
                p = [db.execute("SELECT " + v).fetchone()[0] for v in dict.fromkeys(vals.get((n, x), [])[:4])] if vals.get((n, x)) else []
                near = [v for cmp in tree.find_all(E.EQ, E.NEQ, E.GT, E.GTE, E.LT, E.LTE, E.In, E.Between, E.Like) if any(q.name.lower() == x.lower() for q in cmp.find_all(E.Column)) for v in (lit(e) for e in cmp.find_all(E.Literal, E.Neg)) if v is not None]
                num = [v for v in near if isinstance(v, (int, float))]; p += near + [v + 1 for v in num] + [v - 1 for v in num]
                if not p: p = [1, 2] if "INT" in types.get((n, x), "").upper() or x.lower().endswith("id") else (numbers[:2] or [1, 2]) + words[:1] + ["a"]
                p = list(dict.fromkeys(p)); pool[n, x] = p[:6] if x == k else p[:6] + [None]
        slots = []                                                     # (table, key value)
        for n in used:
            k, _ = s[n]; ks = [1, 2, 3] if k == "_rid" else list(dict.fromkeys([v for v in pool[n, k] if v is not None] + ([1, 2, 3] if not any(isinstance(v, str) for v in pool[n, k]) else ["k1", "k2"])))[:3]
            slots += [(n, v) for v in ks]
        rand = lambda n, kv: None if r.random() < 0.3 else tuple(kv if x == s[n][0] else r.choice(pool[n, x]) for x in s[n][1])
        key, cols = s[target]; ki = cols.index(key); subs = [q.this.sql(dialect="sqlite") for q in tree.find_all(E.Subquery)] if c["cls"] == "lookup" else Plan(tree.sql(dialect="sqlite"), s, "sqlite").inner() if c["cls"] == "chain" else []      # what the preview shows or records besides the rows
        st = tree.copy(); order, limit = st.args.get("order"), st.args.get("limit")
        if limit is not None:                                          # SQLite without the LIMIT option: the first n keys
            q = E.select(E.column(key)).from_(E.to_table(target)); q = q.where(st.args["where"].this.copy()) if st.args.get("where") else q
            q = q.order_by(*[o.copy() for o in (order.expressions if order else [])], E.column(key)).limit(int(limit.expression.this))
            st.set("order", None); st.set("limit", None); st.set("where", E.Where(this=E.In(this=E.column(key), query=E.Subquery(this=q))))
        text = st.sql(dialect="sqlite")
        def preview(d):
            for n in used: db.execute(f'DELETE FROM "{n}"')
            for (n, _), row_ in zip(slots, d):
                if row_ is not None: db.execute(f'INSERT INTO "{n}" VALUES (' + ",".join("?" * len(row_)) + ")", row_)
            look = tuple(tuple(db.execute(q).fetchall()) for q in subs)
            had = {q[ki]: q for q in db.execute(f'SELECT * FROM "{target}"')}
            db.execute("BEGIN")
            try: got = db.execute(text + " RETURNING *").fetchall()
            finally: db.execute("ROLLBACK")
            return look, tuple(sorted(((had.get(g[ki]), g) for g in got), key=repr)) if not isinstance(tree, E.Insert) else tuple(sorted(got, key=repr))
        pairs = 0; bad = None
        for _ in range(6):
            d = tuple(rand(n, k) for n, k in slots); v = preview(d); same = [d]; cur = d
            for _ in range(nstates):                                   # a walk among states with the same preview
                e = list(cur)
                for i in r.sample(range(len(e)), r.choice((1, 1, 2))): e[i] = rand(*slots[i])
                e = tuple(e)
                if e not in same and preview(e) == v: same.append(e); cur = e
            for a, b in ((x, y) for x in same[-12:] for y in same[-12:] if x is not y):
                for i in range(len(a)):
                    if a[i] != b[i]:
                        m = a[:i] + (b[i],) + a[i + 1:]; pairs += 1
                        if preview(m) != v: bad = bad or {"sql": row["sql"][:300], "a": repr(a)[:300], "b": repr(b)[:300], "key": repr(slots[i])}
                        if bad and c["cls"] == "reads": break
                if bad: break
            if bad: break
        out.update(mixed=pairs, counterexample=bad)
    except (sqlite3.Error, SqlglotError, KeyError, ValueError, AttributeError, IndexError, TypeError, OverflowError) as e:
        out["not_run"] = f"{type(e).__name__}: {e}"[:80]
    return out


def main():
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--rows"); a.add_argument("--jobs", type=int, default=8); a.add_argument("--tests", type=int, default=3000); a.add_argument("--states", type=int, default=60); a = a.parse_args()
    t0 = time.time(); src, rows = ({"source": a.rows}, json.load(open(a.rows))) if a.rows else corpus()
    rows = [x for x in rows if (x["sql"] or "").strip()[:6].upper() in ("UPDATE", "DELETE", "INSERT")]; print("statements that write", len(rows), flush=True)
    with mp.Pool(a.jobs) as pool:
        cs = pool.map(classify, rows, chunksize=200); tab = collections.Counter((c["kind"], c["cls"], c["why"]) for c in cs)
        for k, v in tab.most_common(40): print(v, k, flush=True)
        r = random.Random(1); jobs = []
        for cls in ("row", "first", "extreme", "lookup", "chain", "reads"):
            i = [j for j, c in enumerate(cs) if c["cls"] == cls and c["kind"] != "INSERT VALUES"]; r.shuffle(i); jobs += [(rows[j], j, a.states) for j in i[:a.tests]]
        ms = pool.map(mix, jobs, chunksize=20)
    test = {}
    for cls in ("row", "first", "extreme", "lookup", "chain", "reads"):
        m = [x for x in ms if x["cls"] == cls]; ran = [x for x in m if "mixed" in x]
        test[cls] = {"statements": len(m), "run": len(ran), "with_pairs": sum(x["mixed"] > 0 for x in ran), "mixed": sum(x["mixed"] for x in ran), "with_counterexample": sum(x["counterexample"] is not None for x in ran),
                     "examples": [x["counterexample"] for x in ran if x["counterexample"]][:5], "not_run": collections.Counter(x["not_run"].split(":")[0] for x in m if "not_run" in x).most_common(6)}
        print(cls, {k: v for k, v in test[cls].items() if k != "examples"}, flush=True)
    k = collections.Counter((c["kind"], c["cls"]) for c in cs); ud = {c: k["UPDATE", c] + k["DELETE", c] for c in {x for _, x in k}}; read = sum(v for c, v in ud.items() if c in ("row", "first", "extreme", "lookup", "chain", "reads"))
    res = {"corpus": src, "statements": len(rows), "classes": [[*x, v] for x, v in sorted(tab.items(), key=lambda q: -q[1])], "update_delete": ud, "update_delete_read": read,
           "share_new_rows_enough": sum(ud.get(c, 0) for c in NAMES if c != "chain") / read if read else None, "share_with_inner_rows": sum(ud.get(c, 0) for c in NAMES) / read if read else None, "tests": test, "sqlglot": sqlglot.__version__, "sqlite": sqlite3.sqlite_version, "seconds": round(time.time() - t0, 1)}
    json.dump(res, open(a.out, "w"), indent=1); print("share for which the new rows are enough", res["share_new_rows_enough"], "with the inner rows recorded", res["share_with_inner_rows"], "of", read, "| seconds", res["seconds"])


if __name__ == "__main__":
    main()
