"""run_combined.py: the strongest rival with combined indexes (PLAN_R4.md).

run_rival.py gave the rival no index or one index on each column. An administrator who knows the statements would create combined indexes. This program adds
two such sets and leaves everything else as it was (table, previews, transactions, both ways of finding an outdated preview, order of the settings by chance):
  one    one combined index: the columns that at least half of the open previews compare with '=', the most frequent first
  types  one combined index for every type of statement. A type is the set of columns that a condition compares with '='. A type whose columns are a prefix of an
         index needs none of its own, so the types are split into the smallest number of chains of nested sets (Dilworth), one index per chain. Within a step of a
         chain the column with more different values comes first. The columns that the conditions exclude with '<>' stand at the end.
The indexes belong to the open previews of the setting, and they exist before the first change. Each set is built once per engine, then the file is copied.
Measures: as in run_rival.py (mean, median, 99th percentile of the time after the commit), and the mean time of the write, because every index makes it slower.
Usage: python3 -B run_combined.py OUTDIR [--tracker mozilla] [--data data] [--toy] [--reps 3] [--minutes 14] [--scale 1]
"""
import argparse, collections, hashlib, json, os, random, shutil, sqlite3, statistics as st, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlglot
from sqlglot import exp as X
import bugs
from bugs import COLS
from run_cost import Duck, Sqlite, base_file, clock, prepare, previews, statements
from run_rival import STEPS, Touched
from watch.hosts import Watch

KINDS = {"no index": "none", "one per column": "column", "one combined": "one", "combined per type": "types"}


def shape(sql):
    """columns compared with '=' and with '<>' in the condition of a statement"""
    w = sqlglot.parse_one(sql, read="sqlite").args["where"]
    return frozenset(e.left.name for e in w.find_all(X.EQ)), frozenset(e.left.name for e in w.find_all(X.NEQ))


def chains(sets):
    """the smallest number of chains A < B < ... that cover all sets (maximum matching in the order by inclusion)"""
    S = sorted(sets, key=lambda s: (len(s), sorted(s))); after, before = {}, {}

    def grow(i, seen):
        for j in range(len(S)):
            if S[i] < S[j] and j not in seen:
                seen.add(j)
                if j not in before or grow(before[j], seen): after[i], before[j] = j, i; return True
        return False
    for i in range(len(S)): grow(i, set())
    out = []
    for i in range(len(S)):
        if i not in before:
            c = [S[i]]
            while i in after: i = after[i]; c.append(S[i])
            out.append(c)
    return out


def design(kind, sql, distinct):
    """the lists of columns to be indexed"""
    P = [shape(s) for s in sql]; many = lambda cs: sorted(cs, key=lambda c: (-distinct[c], c))
    if kind == "none": return []
    if kind == "column": return [[c] for c in COLS[:9]]
    if kind == "one":
        n = collections.Counter(c for e, _ in P for c in e); return [[c for c, k in sorted(n.items(), key=lambda x: (-x[1], -distinct[x[0]], x[0])) if 2 * k >= len(P)]]
    out = []
    for ch in chains({e for e, _ in P if e}):
        cs = []
        for s in ch: cs += many(s - set(cs))
        ne = {c for e, n in P if e in ch for c in n}; out.append(cs + many(ne - set(cs)))
    return out


def build(E, tmp, kind, n, idx):
    """a copy of the base file with these indexes; the file of the last setting is replaced"""
    p = os.path.join(tmp, f"{E.name}.{kind}.{n}"); t = clock()
    if os.path.exists(p): return p, None
    shutil.copyfile(E.base, p)
    if E.name == "sqlite": db = sqlite3.connect(p, isolation_level=None)
    else:
        import duckdb; db = duckdb.connect(p)
    for i, cs in enumerate(idx): db.execute(f"CREATE INDEX c_{i} ON bug({', '.join(cs)})")
    if E.name == "duckdb": db.execute("CHECKPOINT")
    elif idx: db.execute("ANALYZE")
    db.close(); return p, round(clock() - t, 2)


def replay(E, tx, plans, way, steps, file):
    base, E.base = E.base, file; E.open(True, False, False); E.base = base
    h = E.host; w = Touched(h) if way == "rival" else Watch(h, together=True); h.pos["bug"] = h.position("bug")
    for i, (p, parts, _) in enumerate(plans): w.add(i, p, parts)
    wr, wa, told, hit = [], [], [], 0
    for k, t in enumerate(tx[:steps]):
        c = getattr(w, "again", 0); x = clock(); E.write(t); y = clock(); g = w.step(); z = clock(); hit += getattr(w, "again", 0) > c
        wr.append((y - x) * 1e6); wa.append((z - y) * 1e6); told += [(k, p, bool(v)) for p, v in sorted(g.items())]
    E.close(); s = sorted(wa[5:])
    return {"transactions": len(wa), "write_us": st.median(wr), "write_mean_us": st.mean(wr[5:]), "watch_mean_us": st.mean(wa[5:]), "watch_us": st.median(s), "watch_p95_us": s[int(0.95 * len(s))], "watch_p99_us": s[int(0.99 * len(s))], "watch_max_us": s[-1], "notices": len(told),
            "reruns": getattr(w, "again", 0), "changes_with_rerun": hit, "answers": hashlib.sha256(repr(told).encode()).hexdigest()[:16]}


def main():
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--tracker", default="mozilla"); a.add_argument("--data", default="data"); a.add_argument("--toy", action="store_true"); a.add_argument("--reps", type=int, default=3); a.add_argument("--tail", type=int, default=20000)
    a.add_argument("--sizes", default="100,1000,10,1"); a.add_argument("--minutes", type=float, default=14); a.add_argument("--scale", type=float, default=1); a = a.parse_args()
    t0 = time.time(); os.makedirs(a.out, exist_ok=True); left = lambda: 60 * a.minutes - (time.time() - t0)
    if not a.toy: bugs.fetch(a.data)
    H = bugs.load(a.data, a.tracker); rows, tx = prepare(H, a.tail); sizes = [int(x) for x in a.sizes.split(",")]; sql = statements(H, rows, 1000, 1); del H; print("rows", len(rows), "transactions", len(tx), "previews", len(sql), round(time.time() - t0, 1), "s", flush=True)
    distinct = {c: len({r[i] for r in rows.values()}) for i, c in enumerate(COLS)}
    import duckdb
    res = {"tracker": a.tracker, "rows": len(rows), "previews": len(sql), "cpu": next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), ""), "sqlite": sqlite3.sqlite_version, "duckdb": duckdb.__version__, "steps": STEPS, "distinct": distinct,
           "indexes": {}, "types": {}, "plans": {}, "build_seconds": {}, "runs": []}
    for n in sizes:
        s = sql[:n]; res["types"][n] = len({shape(x)[0] for x in s})
        for k in ("one", "types"): res["indexes"][f"{k} {n}"] = design(k, s, distinct)
        print("open previews", n, "types", res["types"][n], "combined indexes", len(res["indexes"][f"types {n}"]), "| the single one", res["indexes"][f"one {n}"], flush=True)
    tmp = tempfile.mkdtemp(prefix="dbs_", dir=os.path.join(a.out, "..")); engines = {}
    for cls in (Sqlite, Duck):
        base = os.path.join(tmp, cls.name + ".base"); base_file(cls.name, rows, base); E = cls(base, os.path.join(tmp, cls.name + ".work")); engines[cls.name] = E; previews(E, sql); print(cls.name, "ready", round(time.time() - t0, 1), "s", flush=True)

    def save():
        tab = {}
        for x in res["runs"]: tab.setdefault((x["engine"], x["way"], x["previews"]), []).append(x)
        res["table"] = [dict(engine=e, way=w, previews=n, reps=len(v), transactions=v[0]["transactions"], indexes=v[0]["indexes"], notices=v[0]["notices"], reruns=v[0]["reruns"], changes_with_rerun=v[0]["changes_with_rerun"], same_answers=len({x["answers"] for x in v}) == 1,
                             **{k: st.median(x[k] for x in v) for k in ("write_us", "write_mean_us", "watch_mean_us", "watch_us", "watch_p95_us", "watch_p99_us", "watch_max_us")}) for (e, w, n), v in tab.items()]
        A = {}
        for x in res["runs"]: A.setdefault((x["engine"], x["previews"]), set()).add(x["answers"])
        res["different_answers"] = sum(len(v) > 1 for v in A.values()); res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, "combined.json"), "w"), indent=1)

    # SQLite first, all sizes, then DuckDB with one hundred previews: there only 3 of 100 changes led to a new run in CP5-R1
    todo = [("sqlite", n) for n in sizes] + [("duckdb", n) for n in sizes if n == 100]
    for name, n in todo:
        E = engines[name]; plans = previews(E, sql)[:n]; steps = max(6, int(a.scale * STEPS[name][n])); files = {}
        if left() < 45: print("limit reached before", name, n, flush=True); break
        for k in ("none", "column", "one", "types") if name == "sqlite" else ("none", "types"):
            idx = design(k, sql[:n], distinct); f, s = build(E, tmp, k, n, idx); files[k] = (f, len(idx)); res["build_seconds"][f"{name} {k} {n}"] = s; print(name, n, k, len(idx), "indexes", os.path.getsize(f) >> 20, "MB", s, "s", flush=True)
        if name == "sqlite":                                            # does the engine use them? the plan of every preview query with the indexes per type
            db = sqlite3.connect(files["types"][0]); c = collections.Counter()
            for _, parts, _ in plans: d = " ".join(r[3] for r in db.execute("EXPLAIN QUERY PLAN " + parts[0].select("bug"))); c["search with an index" if "USING" in d and "INDEX" in d else "scan of the table"] += 1
            res["plans"][n] = dict(c); print("plans with the indexes per type", dict(c), flush=True); db.close()
        for rep in range(a.reps):
            conf = [("watcher", "none")] + [("rival", k) for k in files]; random.Random(1000 * rep + n).shuffle(conf)
            for w, k in conf:
                if left() < 20: print("limit reached in", name, n, "repetition", rep, flush=True); break
                x = replay(E, tx, plans, w, steps, files[k][0]); x.update(engine=name, way=w if w == "watcher" else f"rival, {k}", previews=n, rep=rep, indexes=files[k][1]); res["runs"].append(x)
            save(); print(name, n, "repetition", rep, round(time.time() - t0, 1), "s", flush=True)
        for f, _ in files.values(): os.remove(f)
    if not res["runs"]: sys.exit("no setting was measured")
    for x in sorted(res["table"], key=lambda x: (x["engine"], x["previews"], x["way"])): print(f"{x['engine']:7s}{x['way']:16s} n {x['previews']:5d} indexes {x['indexes']:3d} reps {x['reps']} tx {x['transactions']:6d} mean {x['watch_mean_us']:10.1f} median {x['watch_us']:10.1f} p99 {x['watch_p99_us']:10.1f} write mean {x['write_mean_us']:9.1f} us  notices {x['notices']} reruns {x['reruns']}")
    print("settings in which the ways gave different notices:", res["different_answers"], "| seconds", res["seconds"]); shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
