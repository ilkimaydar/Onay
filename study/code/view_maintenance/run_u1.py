"""run_u1.py: the measured runs of PLAN_U1.md (view maintenance by DBSP, watching of read rows, size of the table).

Usage: python3 -B run_u1.py PART --rep R --work DIR --out DIR [--quick]
  PART  A (selections, same previews as Table S5), B (previews the log cannot decide), C (size of the table)
Every way of every setting runs in a process of its own (python3 run_u1.py one SPEC), so that memory can be read.
CODE (the library that is measured) is taken from the folder given by the variable CP5_CODE.
"""
import argparse, collections, hashlib, json, os, pickle, random, shutil, sqlite3, statistics as st, subprocess, sys, time

CODE = os.environ["CP5_CODE"]
sys.path.insert(0, CODE); sys.path.insert(0, CODE + "/exp")
import sqlglot
from sqlglot import exp as X
from bugs import COLS
from run_cost import Duck, Sqlite, SCHEMA, TYPES, base_file, clock
from run_combined import design
from run_rival import Touched
from watch.hosts import DuckHost, SQLiteHost, Watch
from watch.plan import Plan

BINARY = os.environ.get("CP5_IVM", "")
STEPS_A = {1: 10000, 10: 10000, 100: 8000, 1000: 600}
STATE = {"bug": ("id", ["id"] + COLS)}


def rss_mb():
    return int(open("/proc/self/statm").read().split()[1]) * 4096 / 1e6


def sha(told):
    return hashlib.sha256(repr([(int(k), p, bool(v)) for k, p, v in told]).encode()).hexdigest()[:16]


def load(work):
    return pickle.load(open(os.path.join(work, "prep.pkl"), "rb"))


# ---------------------------------------------------------------- statements of part B
def template(t, product, component, status, k):
    q = lambda s: "'" + s.replace("'", "''") + "'"
    if t == 1:
        return f"UPDATE bug SET owner = 'u0' WHERE component = {q(component)} AND status = {q(status)} AND owner IN (SELECT owner FROM bug WHERE status = {q(status)} GROUP BY owner HAVING COUNT(*) > {k})"
    if t == 2:
        return f"UPDATE bug SET resolution = 'DUPLICATE' WHERE product = {q(product)} AND id NOT IN (SELECT MIN(id) FROM bug WHERE product = {q(product)} GROUP BY title)"
    return f"UPDATE bug SET resolution = 'STALE' WHERE product = {q(product)} AND status = {q(status)} AND id < (SELECT AVG(id) FROM bug WHERE product = {q(product)} AND status = {q(status)})"


INDEXES_B = [["status", "owner"], ["component", "status"], ["product", "title"], ["product", "status"]]


def add_indexes(path, lists):
    db = sqlite3.connect(path, isolation_level=None)
    for i, cs in enumerate(lists):
        db.execute(f"CREATE INDEX x_{i} ON bug({', '.join(cs)})")
    db.execute("ANALYZE"); db.close()


def draw_templates(rows, path, n, seed=1):
    """previews of the three templates in turn, each listing 1 to 500 rows; constants from random bugs"""
    db = sqlite3.connect(path); r = random.Random(seed); ids = sorted(rows); out = []; seen = set(); tries = 0
    P, C, S = COLS.index("product"), COLS.index("component"), COLS.index("status")
    while len(out) < n and tries < 200 * n:
        tries += 1; t = len(out) % 3 + 1; x = rows[r.choice(ids)]; k = r.choice((1, 5, 20))
        sql = template(t, x[P], x[C], x[S], k)
        if sql in seen:
            continue
        seen.add(sql); plan = Plan(sql, SCHEMA)
        assert plan.cls == "reads", (plan.cls, sql)
        listing = db.execute(f"SELECT id FROM bug WHERE {plan.tree.args['where'].this.sql(dialect='sqlite')}").fetchall()
        if 1 <= len(listing) <= 500:
            out.append({"t": t, "product": x[P], "component": x[C], "status": x[S], "k": k, "sql": sql, "rows": len(listing)})
    db.close(); return out


# ---------------------------------------------------------------- conditions of part A, for the engine
def parts_of_selection(plan, part, pid):
    eq, neq = [], []
    for c in part.where and conj(sqlglot.parse_one(part.where, read="sqlite")) or []:
        while isinstance(c, X.Paren):
            c = c.this
        assert isinstance(c, (X.EQ, X.NEQ)) and isinstance(c.this, X.Column) and c.expression.is_string, c.sql()
        (eq if isinstance(c, X.EQ) else neq).append((COLS.index(c.this.name), c.expression.this))
    assert eq, "a selection without an equality"
    cols = [COLS.index(n) for n in part.names if not n.endswith(" new")]
    vals = [e.this for _, e in plan.sets]
    assert all(e.is_string for _, e in plan.sets) and part.bound is None
    shown = [(k, list(v)) for k, v in part.shown.items()]
    return {"pid": pid, "eq": eq, "neq": neq, "shown_cols": cols, "set_vals": vals, "shown": shown}


def conj(e):
    while isinstance(e, X.Paren):
        e = e.this
    return conj(e.this) + conj(e.expression) if isinstance(e, X.And) else [e]


# ---------------------------------------------------------------- one way of one setting, in its own process
class Reads:
    """the service for previews that the log cannot decide: watch the rows read; when they change, run the preview query.
    After a run the watched copy is brought up to date from the changes just read (not read again from the table)."""

    def __init__(self, host, plans):
        self.host, self.w, self.plans = host, Watch(host, together=True), {}
        self.runs = self.same = 0; self.now = {}; self.shown = {}; self.watch_s = self.run_s = 0.0
        for i, (p, parts, rows) in enumerate(plans):
            self.w.add(i, p, parts); self.plans[i] = p; self.shown[i] = sorted(rows, key=repr); self.now[i] = True

    def rebase(self, pid):
        _, parts, w = self.w.open[pid]
        for (i, k), x in w.diff.items():
            p = parts[i]
            if x is None:
                p.shown.pop(k, None); self.w.lists[p.table].get(k, set()).discard((pid, i))
            else:
                p.shown[k] = x
        w.diff.clear()

    def step(self):
        a = clock(); said = self.w.step(); b = clock(); out = {}
        for pid, holds in said.items():
            if holds:          # the read rows are as at the last run again; the answer of that run stands
                continue
            rows = sorted(self.host.run(self.plans[pid].listing_sql), key=repr); self.runs += 1
            ok = rows == self.shown[pid]; self.same += ok; self.rebase(pid)
            if ok != self.now[pid]:
                self.now[pid] = ok; out[pid] = ok
        self.watch_s += b - a; self.run_s += clock() - b
        return out


class Again:
    """no watching: every preview query runs after every commit"""

    def __init__(self, host, plans):
        self.host = host; self.q = [(p.listing_sql, sorted(rows, key=repr)) for p, _, rows in plans]; self.now = [True] * len(plans)
        self.runs = self.same = 0; self.pos = host.pos

    def step(self):
        out = {}
        for i, (q, shown) in enumerate(self.q):
            ok = sorted(self.host.run(q), key=repr) == shown; self.runs += 1; self.same += ok
            if ok != self.now[i]:
                self.now[i] = ok; out[i] = ok
        return out


def one(spec):
    D = load(spec["work"]); tx = D["tx"][:spec["steps"]]; engine = spec["engine"]
    del D
    E = (Sqlite if engine == "sqlite" else Duck)(spec["base"], spec["file"])
    E.open(True, False, False)                                    # log of new rows
    h = E.host; before = rss_mb(); t0 = clock(); plans = []
    for s in spec["sql"]:
        p = Plan(s, SCHEMA, engine); rows, parts = p.preview(h.run)
        plans.append((p, parts, rows))
    h.pos["bug"] = h.position("bug")
    way = spec["way"]
    if way == "watcher":
        w = Watch(h, together=True)
        for i, (p, parts, _) in enumerate(plans):
            w.add(i, p, parts)
    elif way == "affected":
        w = Touched(h)
        for i, (p, parts, _) in enumerate(plans):
            w.add(i, p, parts)
    elif way == "reads":
        w = Reads(h, plans)
    else:
        for p, parts, _ in plans:
            parts.clear()
        w = Again(h, plans)
    open_ms = (clock() - t0) * 1e3; after_open = rss_mb()
    after, write, told = [], [], []
    for k, t in enumerate(tx):
        x = clock(); E.write(t); y = clock(); g = w.step(); z = clock()
        write.append((y - x) * 1e6); after.append((z - y) * 1e6); told += [(k, p, bool(v)) for p, v in sorted(g.items())]
    E.close()
    out = {"after_us": after, "write_us": write, "told": told, "open_ms": open_ms, "rss_before_mb": before, "rss_open_mb": after_open, "rss_end_mb": rss_mb(),
           "sqlite": sqlite3.sqlite_version, "rows_listed": [len(r) for _, _, r in plans]}
    if way in ("reads", "again"):
        out.update(runs=w.runs, runs_same=w.same)
    if way == "reads":
        out.update(watch_us_total=w.watch_s * 1e6, run_us_total=w.run_s * 1e6)
    if way == "affected":
        out.update(runs=w.again)
    json.dump(out, open(spec["result"], "w"))


# ---------------------------------------------------------------- settings
def summary(x):
    a = x.pop("after_us"); w = x.pop("write_us"); x.pop("log_us", None); warm = 5 if len(a) > 20 else 0; s = sorted(a[warm:])
    x["transactions"] = len(a); x["mean_us"] = st.mean(s); x["median_us"] = st.median(s); x["p95_us"] = s[int(0.95 * (len(s) - 1))]; x["max_us"] = s[-1]
    x["write_median_us"] = st.median(w); told = x.pop("told"); x["notices"] = len(told); x["notices_sha"] = sha(told)
    return x


def python_way(a, tmp, name, engine, way, base, sqls, steps):
    spec = {"work": a.work, "engine": engine, "way": way, "base": base, "file": os.path.join(tmp, "work." + engine), "sql": sqls, "steps": steps, "result": os.path.join(tmp, "result.json")}
    p = os.path.join(tmp, "spec.json"); json.dump(spec, open(p, "w"))
    subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "one", p], check=True)
    x = summary(json.load(open(spec["result"]))); x.update(engine=engine, way=name); return x


def dbsp_way(a, tmp, name, mode, logged, previews, txfile, steps):
    spec = os.path.join(tmp, "ivm.json"); res = os.path.join(tmp, "ivm_result.json"); db = os.path.join(tmp, "work.ivm")
    for s in ("", "-wal", "-shm"):
        if os.path.exists(db + s):
            os.remove(db + s)
    shutil.copyfile(logged, db)
    json.dump({"mode": mode, "previews": previews, "steps": steps}, open(spec, "w"))
    subprocess.run([BINARY, spec, txfile, db, res], check=True)
    x = summary(json.load(open(res))); x.update(engine="dbsp", way=name)
    assert x.pop("mode") == mode
    x.pop("previews")
    return x


def with_log(base, path):
    """a copy of the base file whose triggers log old and new rows"""
    shutil.copyfile(base, path); db = sqlite3.connect(path, isolation_level=None); db.execute("PRAGMA journal_mode=WAL")
    SQLiteHost(db, SCHEMA, old=True).govern("bug"); db.execute("PRAGMA wal_checkpoint(TRUNCATE)"); db.execute("PRAGMA journal_mode=DELETE"); db.close()
    return path


def tx_file(D, tmp, steps):
    p = os.path.join(tmp, f"tx.{steps}.json")
    json.dump([[i, None if b is None else list(b), list(f), ch] for i, b, f, ch in D["tx"][:steps]], open(p, "w")); return p


def selection_previews(base, sqls):
    """as the watcher lists them, for the engine"""
    db = sqlite3.connect(base); out = []
    for i, s in enumerate(sqls):
        p = Plan(s, SCHEMA); _, parts = p.preview(lambda q: db.execute(q).fetchall())
        assert p.cls == "row" and len(parts) == 1
        out.append(parts_of_selection(p, parts[0], i))
    db.close(); return out


def save(a, res):
    res["seconds"] = round(time.time() - res["t0"], 1)
    tag = "_dbsp" if os.environ.get("CP5_DBSP_ONLY") and a.part == "B" else ""
    json.dump(res, open(os.path.join(a.out, f"part{a.part}{tag}_rep{a.rep}.json"), "w"), indent=1)


def header(a):
    return {"part": a.part, "rep": a.rep, "t0": time.time(), "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "load_at_start": os.getloadavg()[0],
            "cpu": next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), ""), "cpus": os.cpu_count(), "runs": []}


def note(x):
    print(f"{x['setting']:>8}  {x['engine']:7s}{x['way']:26s} tx {x['transactions']:6d} mean {x['mean_us']:11.1f} us  open {x['open_ms']:9.1f} ms  memory {x['rss_open_mb'] - x['rss_before_mb']:7.1f} MB  notices {x['notices']:4d} {x['notices_sha']}" + (f"  runs {x['runs']}" if "runs" in x else ""), flush=True)


def part_a(a, tmp):
    D = load(a.work); sizes = [1, 10, 100, 1000]; base = os.path.join(a.work, "base.sqlite")
    logged = with_log(base, os.path.join(tmp, "logged"))
    distinct = {c: len({r[i] for r in D["rows"].values()}) for i, c in enumerate(COLS)}
    res = header(a); r = random.Random(100 + a.rep)
    order = sizes[:]; r.shuffle(order)
    for n in order:
        sqls = D["sql"][:n]; steps = STEPS_A[n] // (20 if a.quick else 1)
        idx = os.path.join(a.work, f"base.one.{n}.sqlite")
        if not os.path.exists(idx):
            shutil.copyfile(base, idx); add_indexes(idx, design("one", sqls, distinct))
        pv = selection_previews(base, sqls); txf = tx_file(D, tmp, steps)
        ways = [("watcher", lambda: python_way(a, tmp, "watcher", "sqlite", "watcher", base, sqls, steps)),
                ("affected, no index", lambda: python_way(a, tmp, "affected, no index", "sqlite", "affected", base, sqls, steps)),
                ("affected, one index", lambda: python_way(a, tmp, "affected, one index", "sqlite", "affected", idx, sqls, steps)),
                ("dbsp, old and new rows", lambda: dbsp_way(a, tmp, "dbsp, old and new rows", "old", logged, pv, txf, steps)),
                ("dbsp, new rows", lambda: dbsp_way(a, tmp, "dbsp, new rows", "new", logged, pv, txf, steps))]
        if n in (1, 100) and not a.quick:
            ways.append(("watcher, DuckDB", lambda: python_way(a, tmp, "watcher", "duckdb", "watcher", os.path.join(a.work, "base.duckdb"), sqls, 100 if n == 100 else 200)))
        r.shuffle(ways)
        for name, f in ways:
            if name.startswith("affected") and n == 1000 and a.quick:
                continue
            x = f(); x["setting"] = n; res["runs"].append(x); note(x); save(a, res)


def part_b(a, tmp):
    D = load(a.work); base = os.path.join(a.work, "base.sqlite"); idx = os.path.join(a.work, "base.templates.sqlite")
    if not os.path.exists(idx):
        shutil.copyfile(base, idx); add_indexes(idx, INDEXES_B)
    pf = os.path.join(a.work, "templates.json")
    if not os.path.exists(pf):
        json.dump(draw_templates(D["rows"], idx, 100), open(pf, "w"), indent=1)
    T = json.load(open(pf)); logged = with_log(base, os.path.join(tmp, "logged"))
    res = header(a); res["templates_rows_listed"] = [x["rows"] for x in T]; res["templates"] = collections.Counter(x["t"] for x in T)
    r = random.Random(200 + a.rep); limits = json.loads(a.steps)
    order = [1, 10, 100]; r.shuffle(order)
    dbsp_only = os.environ.get("CP5_DBSP_ONLY")
    for n in order:
        # n = 1 takes each of the three templates in its own setting
        groups = [(f"1 (T{j + 1})", [T[j]]) for j in range(3)] if n == 1 else [(str(n), T[:n])]
        for setting, chosen in groups:
            sqls = [x["sql"] for x in chosen]; steps = limits[str(n)]; txf = tx_file(D, tmp, steps)
            pv = [dict(pid=i, t=x["t"], product=x["product"], component=x["component"], status=x["status"], k=x["k"]) for i, x in enumerate(chosen)]
            db = sqlite3.connect(idx)
            for i, x in enumerate(chosen):                                              # the views must start as the database lists them
                p = Plan(x["sql"], SCHEMA); _ = db.execute(f"SELECT id FROM bug WHERE {p.tree.args['where'].this.sql(dialect='sqlite')}").fetchall(); pv[i]["shown"] = [(k, []) for (k,) in _]
            db.close()
            ways = [("dbsp, new rows", lambda: dbsp_way(a, tmp, "dbsp, new rows", "new", logged, pv, txf, steps))]
            if n < 100:
                ways += [("reads, index", lambda: python_way(a, tmp, "reads, index", "sqlite", "reads", idx, sqls, steps)),
                         ("reads, no index", lambda: python_way(a, tmp, "reads, no index", "sqlite", "reads", base, sqls, steps)),
                         ("again, index", lambda: python_way(a, tmp, "again, index", "sqlite", "again", idx, sqls, steps)),
                         ("reads, DuckDB", lambda: python_way(a, tmp, "reads", "duckdb", "reads", os.path.join(a.work, "base.duckdb"), sqls, steps))]
            if n == 100 and a.rep == 0:                                                 # ground truth for the notices at n = 100 (check only)
                ways.append(("again, index", lambda: python_way(a, tmp, "again, index", "sqlite", "again", idx, sqls, steps)))
            r.shuffle(ways)
            if dbsp_only:                       # the run again of the engine after the repair of its output (PLAN_U1_deviations.md, D8)
                ways = [w for w in ways if w[0].startswith("dbsp")]
            for name, f in ways:
                x = f(); x["setting"] = setting; res["runs"].append(x); note(x); save(a, res)


def part_c(a, tmp):
    D = load(a.work); sqls = D["sql"][:100]; steps = 4000 // (20 if a.quick else 1)
    distinct = {c: len({r[i] for r in D["rows"].values()}) for i, c in enumerate(COLS)}
    files = {}
    for name in ("small", "base", "large"):
        f = os.path.join(a.work, f"scale.{name}.sqlite")
        if not os.path.exists(f):
            rows = D["rows"]
            if name == "small":
                db = sqlite3.connect(os.path.join(a.work, "base.sqlite")); keep = {t[0] for t in D["tx"][:4000]}
                for s in sqls:
                    p = Plan(s, SCHEMA); keep.update(k for (k,) in db.execute(f"SELECT id FROM bug WHERE {p.tree.args['where'].this.sql(dialect='sqlite')}"))
                db.close(); keep &= rows.keys(); rest = sorted(rows.keys() - keep); keep.update(random.Random(7).sample(rest, max(0, min(len(rest), 80000 - len(keep)))))
                base_file("sqlite", {k: rows[k] for k in sorted(keep)}, f)
            else:
                shutil.copyfile(os.path.join(a.work, "base.sqlite"), f)
                if name == "large":                     # further rows that no preview lists: every column of a condition has a value of its own
                    db = sqlite3.connect(f, isolation_level=None); top = max(max(rows), max(t[0] for t in D["tx"])) + 1
                    db.execute("BEGIN")
                    db.executemany("INSERT INTO bug VALUES (?,?,?,?,?,?,?,?,?,?,?)", ((top + i,) + ("pad",) * 9 + (f"title {10 ** 6 + i:07d} lorem ipsum dolor sit amet consectetur ",) for i in range(1500000 - len(rows))))
                    db.execute("COMMIT"); db.close()
        idx = f + ".one"
        if not os.path.exists(idx):
            shutil.copyfile(f, idx); add_indexes(idx, design("one", sqls, distinct))
        db = sqlite3.connect(f); count = db.execute("SELECT COUNT(*) FROM bug").fetchone()[0]; db.close()
        files[name] = (f, idx, count)
    txf = tx_file(D, tmp, steps); res = header(a); r = random.Random(300 + a.rep); order = list(files); r.shuffle(order)
    for name in order:
        f, idx, count = files[name]
        logged = with_log(f, os.path.join(tmp, "logged")); pv = selection_previews(f, sqls)
        ways = [("watcher", lambda: python_way(a, tmp, "watcher", "sqlite", "watcher", f, sqls, steps)),
                ("affected, one index", lambda: python_way(a, tmp, "affected, one index", "sqlite", "affected", idx, sqls, steps)),
                ("dbsp, new rows", lambda: dbsp_way(a, tmp, "dbsp, new rows", "new", logged, pv, txf, steps))]
        r.shuffle(ways)
        for _, g in ways:
            x = g(); x["setting"] = count; res["runs"].append(x); note(x); save(a, res)


def main():
    if sys.argv[1] == "one":
        return one(json.load(open(sys.argv[2])))
    p = argparse.ArgumentParser(); p.add_argument("part"); p.add_argument("--rep", type=int, default=0); p.add_argument("--work", required=True); p.add_argument("--out", required=True); p.add_argument("--quick", action="store_true")
    p.add_argument("--steps", default='{"1": 200, "10": 60, "100": 200}'); a = p.parse_args()
    os.makedirs(a.out, exist_ok=True); tmp = os.path.join(a.work, f"tmp_{a.part}{a.rep}"); os.makedirs(tmp, exist_ok=True)
    for kind in ("sqlite", "duckdb"):
        f = os.path.join(a.work, "base." + kind)
        if not os.path.exists(f):
            base_file(kind, load(a.work)["rows"], f)
    {"A": part_a, "B": part_b, "C": part_c}[a.part](a, tmp)
    shutil.rmtree(tmp)
    redo = os.path.join(a.work, "redo_dbsp")
    if a.part == "C" and a.rep == 2 and os.path.exists(redo):
        os.remove(redo)
        for rep in (0, 1):
            with open(os.path.join(a.out, f"partB_dbsp_rep{rep}.log"), "w") as log:
                rc = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "B", "--rep", str(rep), "--work", a.work, "--out", a.out], env=dict(os.environ, CP5_DBSP_ONLY="1"), stdout=log, stderr=subprocess.STDOUT).returncode
            with open(os.path.join(a.out, "queue.log"), "a") as q:
                q.write(f"again B {rep} (dbsp only) done {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} exit {rc}\n")
    flag = os.path.join(a.work, "chain")
    if os.path.exists(flag):
        # The queue for the shared lock is long: the entry that gets the lock runs all parts and repetitions under it, each in a new process.
        os.remove(flag)
        for rep, part in [(r, q) for r in (0, 1, 2) for q in "ABC"]:
            if (part, rep) == (a.part, a.rep):
                continue
            with open(os.path.join(a.out, f"part{part}_rep{rep}.log"), "w") as log:
                rc = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), part, "--rep", str(rep), "--work", a.work, "--out", a.out], stdout=log, stderr=subprocess.STDOUT).returncode
            with open(os.path.join(a.out, "queue.log"), "a") as q:
                q.write(f"chained {part} {rep} done {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} exit {rc}\n")


if __name__ == "__main__":
    main()
