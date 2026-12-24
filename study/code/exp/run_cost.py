"""run_cost.py: what watching costs, measured on the bug tracker's own table and its last changes (PLAN.md, Section 4).

Table: the tracker before its last 20,000 transactions, which are then replayed one by one. Open previews: columns of the
condition from real bulk writes, constants from the table as it stands (amendment 2), one to 500 rows listed.
Usage: python3 -B run_cost.py OUTDIR [--tracker mozilla] [--data data] [--toy] [--seconds 4] [--reps 5]
"""
import argparse, json, os, pickle, random, shutil, sqlite3, statistics as st, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import bugs
from bugs import COLS
from watch.hosts import DuckHost, SQLiteHost, Watch
from watch.plan import Plan

SCHEMA = {"bug": ("id", ["id"] + COLS)}; TYPES = {"bug": dict({"id": "INTEGER"}, **{c: "VARCHAR" for c in COLS})}
clock = time.perf_counter


def words(H):
    """codes -> texts; owners are numbers, titles are filler of the usual length"""
    v = [[x if x is not None else "" for x in c] for c in H.values]
    v[8] = [f"u{i}" for i in range(len(v[8]))]; v[9] = None
    return lambda c, x: f"title {x:07d} " + "lorem ipsum dolor sit amet consectetur " if c == 9 else v[c][x]


def prepare(H, tail):
    T = words(H); m = len(H.when); cut = max(1, m - tail); k = int(np.searchsorted(H.when, H.when[cut], side="left"))
    start = bugs.state_at(H, H.when[cut]); rows = {int(H.ids[i]): tuple(T(c, x) for c, x in enumerate(r)) for i, r in enumerate(start.tolist()) if r[0] >= 0}
    tx = []
    for a in range(k, m):
        i = int(H.ids[H.bug[a]]); b, f = H.before[a].tolist(), H.after[a].tolist()
        tx.append((i, None if b[0] < 0 else tuple(T(c, x) for c, x in enumerate(b)), tuple(T(c, x) for c, x in enumerate(f)), [c for c in range(len(COLS)) if b[c] != f[c]]))
    return rows, tx


def statements(H, rows, n, seed):
    """shapes from real condition writes, constants from the table"""
    W = [g for g in bugs.statements(H, bugs.mine(H)) if g["kind"] == "condition"]; T = words(H); r = random.Random(seed); ids = sorted(rows)
    by = {}
    out = []; tries = 0; q = lambda s: "'" + s.replace("'", "''") + "'"
    col = np.array([[hash(rows[i][c]) for c in range(9)] for i in ids], dtype=np.int64)
    while len(out) < n and tries < 200 * n + 1000:
        tries += 1; g = r.choice(W); cs = sorted(g["cond"]); x = rows[r.choice(ids)]; sel = np.ones(len(ids), bool)
        for c in cs: sel &= col[:, c] == hash(x[c])
        for c in g["set"]: sel &= col[:, c] != hash(T(c, g["set"][c]))
        if 1 <= int(sel.sum()) <= 500:
            out.append("UPDATE bug SET " + ", ".join(f"{COLS[c]} = {q(T(c, v))}" for c, v in g["set"].items()) + " WHERE " + " AND ".join([f"{COLS[c]} = {q(x[c])}" for c in cs] + [f"{COLS[c]} <> {q(T(c, v))}" for c, v in g["set"].items()]))
    return out


class Sqlite:
    name = "sqlite"
    def __init__(self, base, work): self.base, self.file = base, work
    def open(self, log, old, index=False):
        for x in ("", "-wal", "-shm"):
            if os.path.exists(self.file + x): os.remove(self.file + x)
        shutil.copyfile(self.base, self.file); self.db = sqlite3.connect(self.file, isolation_level=None, cached_statements=4000)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL"); self.db.execute("PRAGMA cache_size=-200000")
        if index:
            for c in COLS[:9]: self.db.execute(f"CREATE INDEX i_{c} ON bug({c})")
            self.db.execute("ANALYZE")
        self.host = SQLiteHost(self.db, SCHEMA, old)
        if log: self.host.govern("bug")
        self.db.execute("SELECT SUM(LENGTH(title)) FROM bug").fetchone()
    def write(self, t):
        i, b, f, ch = t; e = self.db.execute; e("BEGIN IMMEDIATE")
        if b is None: e("INSERT INTO bug VALUES (?,?,?,?,?,?,?,?,?,?,?)", (i,) + f)
        else: e("UPDATE bug SET " + ", ".join(COLS[c] + " = ?" for c in ch) + " WHERE id = ?", [f[c] for c in ch] + [i])
        e("COMMIT")
    def close(self): self.db.close()


class Duck(Sqlite):
    name = "duckdb"
    def open(self, log, old, index=False):
        import duckdb
        for x in ("", ".wal"):
            if os.path.exists(self.file + x): os.remove(self.file + x)
        shutil.copyfile(self.base, self.file); self.db = duckdb.connect(self.file); self.db.execute("SET threads=1"); self.log = log
        if index:
            for c in COLS[:9]: self.db.execute(f"CREATE INDEX i_{c} ON bug({c})")
        self.host = DuckHost(self.db, SCHEMA, TYPES, old)
        if log: self.host.govern("bug")
    def write(self, t):
        i, b, f, ch = t; e = self.db.execute; e("BEGIN")
        if b is None: e("INSERT INTO bug VALUES (?,?,?,?,?,?,?,?,?,?,?)", (i,) + f)
        else: e("UPDATE bug SET " + ", ".join(COLS[c] + " = ?" for c in ch) + " WHERE id = ?", [f[c] for c in ch] + [i])
        if self.log: self.host.record("bug", [(i, (i,) + f, None if b is None else (i,) + b)])
        e("COMMIT")


def base_file(kind, rows, path):
    data = [(i,) + r for i, r in rows.items()]
    if kind == "sqlite":
        db = sqlite3.connect(path, isolation_level=None); db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, " + ", ".join(c + " VARCHAR" for c in COLS) + ")"); db.execute("BEGIN")
        db.executemany("INSERT INTO bug VALUES (?,?,?,?,?,?,?,?,?,?,?)", data); db.execute("COMMIT"); db.close()
    else:
        import duckdb, pandas as pd
        db = duckdb.connect(path); df = pd.DataFrame(data, columns=["id"] + COLS, dtype=object); df["id"] = df["id"].astype("int64"); db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, " + ", ".join(c + " VARCHAR" for c in COLS) + ")"); db.execute("INSERT INTO bug SELECT * FROM df"); db.execute("CHECKPOINT"); db.close()


TAKEN = {}


def previews(E, sql):
    """The previews of all statements, taken once per engine on the table of the start (with indexes, to be quick). The watchers never change them."""
    if E.name not in TAKEN:
        E.open(False, False, True); r = []
        for s in sql:
            p = Plan(s, SCHEMA, E.name); rows, parts = p.preview(E.host.run); r.append((p, parts, {x[0]: tuple(x[1:]) for x in rows}))
        E.close(); TAKEN[E.name] = r
    return TAKEN[E.name]


def replay(E, tx, sql, mode, n, batch, limit, index=False):
    """returns per transaction: time of the write, time of the watching (both in microseconds)"""
    plans = previews(E, sql)[:n]; E.open(mode not in ("writes only", "run again"), mode == "fingerprint", index); h = E.host; w = None
    if mode in ("one query each", "one query for all", "fingerprint"):
        w = Watch(h, sums=mode == "fingerprint", together=mode == "one query for all"); h.pos["bug"] = h.position("bug")
        for i, (p, parts, _) in enumerate(plans): w.add(i, p, parts)
    a, b, told = [], [], 0; t_end = clock() + limit; k = 0
    qs = [p[1][0].select("bug") for p in plans]
    for k, t in enumerate(tx):
        x = clock(); E.write(t); y = clock()
        if w is not None and (k + 1) % batch == 0: told += len(w.step())
        elif mode == "run again":
            for q, (_, _, shown) in zip(qs, plans): told += {r[0]: r[1:] for r in h.run(q)} != shown
        z = clock()
        a.append((y - x) * 1e6); b.append((z - y) * 1e6)
        if z > t_end: break
    if len(a) > 20: a, b = a[5:], b[5:]                        # the first ones fill the caches
    out = {"transactions": len(a), "write_us": st.median(a), "write_mean_us": st.mean(a), "watch_us": st.median(b) if batch == 1 else st.mean(b), "watch_mean_us": st.mean(b), "watch_p95_us": sorted(b)[int(0.95 * len(b))], "answers_changed": told}
    if mode == "one query each": out["state_bytes_per_preview"] = st.mean(len(pickle.dumps(p[1][0].shown)) for p in plans); out["rows_listed_median"] = st.median(len(p[1][0].shown) for p in plans)
    E.close(); return out


def rerun(E, sql, n, index):
    E.open(False, False, index); h = E.host; qs = []
    for s in sql[:n]:
        p = Plan(s, SCHEMA, E.name); rows, parts = p.preview(h.run); qs.append((parts[0].select("bug"), parts[0].shown))
    ts = []
    for _ in range(4):
        x = clock(); [{r[0]: r[1:] for r in h.run(q)} == s for q, s in qs]; ts.append((clock() - x) * 1e3)
    E.close(); return st.median(ts[1:]) / len(qs)


def main():
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--tracker", default="mozilla"); a.add_argument("--data", default="data"); a.add_argument("--toy", action="store_true"); a.add_argument("--seconds", type=float, default=4); a.add_argument("--reps", type=int, default=5); a.add_argument("--tail", type=int, default=20000); a.add_argument("--sizes", default="1,10,100,1000"); a.add_argument("--minutes", type=float, default=0); a = a.parse_args()
    t0 = time.time(); os.makedirs(a.out, exist_ok=True)
    if not a.toy: bugs.fetch(a.data)
    H = bugs.load(a.data, a.tracker); rows, tx = prepare(H, a.tail); sizes = [int(x) for x in a.sizes.split(",")]; sql = statements(H, rows, max(sizes), 1); print("rows", len(rows), "transactions", len(tx), "previews", len(sql), round(time.time() - t0, 1), "s", flush=True); print(sql[0])
    del H
    res = {"tracker": a.tracker, "rows": len(rows), "transactions": len(tx), "previews": len(sql), "example": sql[0], "cpu": next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), ""), "sqlite": sqlite3.sqlite_version}
    import duckdb; res["duckdb"] = duckdb.__version__
    tmp = tempfile.mkdtemp(prefix="dbs_", dir=os.path.join(a.out, "..")); runs = []
    def table():
        tab = {}
        for x in runs: tab.setdefault((x["engine"], x["mode"], x["previews"], x["batch"]), []).append(x)
        res["table"] = [dict(engine=e, mode=m, previews=n, batch=b, runs=len(v), write_us=st.median(x["write_us"] for x in v), watch_us=st.median(x["watch_us"] for x in v), watch_lo=min(x["watch_us"] for x in v), watch_hi=max(x["watch_us"] for x in v), watch_p95_us=st.median(x["watch_p95_us"] for x in v),
                             watch_mean_us=st.median(x["watch_mean_us"] for x in v), transactions=st.median(x["transactions"] for x in v), state_bytes=v[0].get("state_bytes_per_preview"), rows_listed=v[0].get("rows_listed_median")) for (e, m, n, b), v in tab.items()]
        res["runs"] = runs; res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, "cost.json"), "w"), indent=1)
    engines = []
    for cls in (Sqlite, Duck):
        base = os.path.join(tmp, cls.name + ".base"); base_file(cls.name, rows, base); E = cls(base, os.path.join(tmp, cls.name + ".work")); engines.append(E); print(cls.name, "file", os.path.getsize(base) // 10 ** 6, "MB", flush=True)
        for index in (False, True):
            for n in (min(100, len(sql)),):
                c = rerun(E, sql, n, index); res[f"{cls.name} rerun ms per preview, {'indexes' if index else 'no index'}"] = c; print(cls.name, "one preview again", "with indexes" if index else "no index", round(c, 4), "ms", flush=True)
        previews(E, sql); print(cls.name, "previews taken", round(time.time() - t0, 1), "s", flush=True)
    conf = [("writes only", 0, 1, False), ("log only", 0, 1, False)] + [(m, n, 1, False) for n in sizes for m in ("one query each", "one query for all", "fingerprint")] + [("run again", n, 1, i) for n in sizes if n <= 100 for i in (False, True)]
    conf += [("one query for all", n, 10, False) for n in sizes]
    for rep in range(a.reps):                                    # every repetition measures both engines, so that a limit cuts whole repetitions
        for E in engines:
            if a.minutes and time.time() - t0 > 60 * a.minutes: print("limit reached before repetition", rep, "of", E.name, flush=True); break
            r = random.Random(rep); order = conf[:]; r.shuffle(order)
            for m, n, b, i in order:
                x = replay(E, tx, sql, m, min(n, len(sql)), b, a.seconds, i); x.update(engine=E.name, mode=m + (", indexes" if i else ""), previews=n, batch=b, rep=rep); runs.append(x)
            if rep == 0: x = replay(E, tx, sql, "writes only", 0, 1, a.seconds, True); x.update(engine=E.name, mode="writes only, indexes", previews=0, batch=1, rep=0); runs.append(x)
            table(); print(E.name, "repetition", rep, round(time.time() - t0, 1), "s", flush=True)
    for x in sorted(res["table"], key=lambda x: (x["engine"], x["mode"], x["batch"], x["previews"])): print(f"{x['engine']:7s}{x['mode']:22s} n {x['previews']:5d} batch {x['batch']:3d} runs {x['runs']} write {x['write_us']:9.1f} us  watch {x['watch_us']:10.1f} us (95th {x['watch_p95_us']:.1f}) tx {x['transactions']:.0f}")
    res["runs"] = runs; res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, "cost.json"), "w"), indent=1); print("written", res["seconds"], "s")


if __name__ == "__main__":
    main()
