"""run_repeat.py: all times of the section on cost once more, in one run and with one statistic (PLAN_R5.md).

The earlier runs gave these times in three parts, with medians beside means, and in DuckDB two of six repetitions of the watcher were slow. Here every round
holds every setting, the order of the settings and of the ways within a setting is drawn by a seed, and a fixed piece of work between two replays shows whether
the machine itself was slow. Table, previews and transactions are those of run_cost.py, run_rival.py and run_combined.py.

Ways after each committed change
  watcher          the row query on the changed rows
  touched, KIND    tests the conditions as the watcher, runs each touched preview again on the table (the strongest rival)
  all, KIND        runs every open preview again on the table
  watcher, ten     the watcher, but it looks at the log after every tenth change only
  fingerprint      the watcher with one number for each preview (reads old and new rows)
  nothing, KIND    no watcher: the time of the write itself, with or without the log
KIND: the indexes for the previews, as in run_combined.py: none, column (one on each column), one (one combined), types (one combined for each type)
Times: the first five changes of a replay fill the caches and are not counted (for "all" the first one); then the mean over the changes.
Usage: python3 -B run_repeat.py OUTDIR [--tracker mozilla] [--data data] [--toy] [--rounds 5] [--minutes 22] [--scale 1]
"""
import argparse, collections, gc, json, os, random, resource, shutil, sqlite3, statistics as st, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugs
from bugs import COLS
from run_combined import build, design, shape
from run_cost import TYPES, SCHEMA, Duck, Sqlite, base_file, clock, prepare, previews, statements
from run_rival import STEPS, Touched
from watch.hosts import DuckHost, Watch

SIZES = (1, 10, 100, 1000); WARM = 5
ALL = {("sqlite", "none"): {1: 20, 10: 4, 100: 1}, ("sqlite", "one"): {1: 40, 10: 40, 100: 10, 1000: 2}, ("sqlite", "types"): {1: 40, 10: 40, 100: 10, 1000: 2}, ("duckdb", "none"): {1: 40, 10: 10, 100: 4, 1000: 1}}      # counted changes; one more goes first


def blocks():
    """the settings of one round: (engine, name, number of previews, ways); DuckDB with one hundred previews stands in it four times"""
    out = []
    for n in SIZES: out.append(("sqlite", "size", n, ["watcher"] + [f"touched, {k}" for k in ("none", "column", "one", "types")] + [f"all, {k}" for k in ("none", "one", "types") if n in ALL["sqlite", k]]))
    for n in (1, 10, 1000): out.append(("duckdb", "size", n, ["watcher", "touched, none", "all, none"]))
    out += [("duckdb", "size", 100, ["watcher", "touched, none"])] * 3 + [("duckdb", "size", 100, ["watcher", "touched, none", "touched, types", "all, none", "watcher, ten"])]
    out += [("sqlite", "writes", 0, ["nothing, no log", "nothing, none", "nothing, column", "nothing, one 100", "nothing, types 100", "nothing, types 1000"]), ("duckdb", "writes", 0, ["nothing, no log", "nothing, none"]), ("sqlite", "fingerprint", 100, ["fingerprint"])]
    return out


def schedule(rounds, seed=5):
    """the order of all replays: the settings of a round and the ways of a setting are shuffled"""
    r = random.Random(seed); out = []
    for i in range(rounds):
        b = [(e, k, n, list(w)) for e, k, n, w in blocks()]; r.shuffle(b)
        for j, (e, k, n, w) in enumerate(b): r.shuffle(w); out += [(i, j, e, k, n, x) for x in w]
    return out


class Machine:
    """a fixed piece of work and the counters of the system"""

    def __init__(self, rows, plans):
        import duckdb
        self.db = duckdb.connect(); self.db.execute("SET threads=1"); h = DuckHost(self.db, SCHEMA, TYPES); h.govern("bug"); w = Watch(h, together=True)
        for i, (p, parts, _) in enumerate(plans[:100]): w.add(i, p, parts)
        k = min(rows); h.record("bug", [(k, (k,) + rows[k], None)]); self.q = w._common("bug")[1]; self.work()

    def work(self):
        """milliseconds of a loop in Python and of the test of one hundred conditions on one fixed row in DuckDB, which is most of a step there"""
        a = clock(); s = 0
        for i in range(400000): s += i * i
        b = clock()
        for _ in range(3): self.db.execute(self.q, (0,)).fetchall()
        return round((b - a) * 1e3, 2), round((clock() - b) * 1e3 / 3, 2)

    @staticmethod
    def counters():
        u = resource.getrusage(resource.RUSAGE_SELF); c = open("/proc/stat").readline().split()[1:]
        return {"cpu_s": u.ru_utime + u.ru_stime, "switches": u.ru_nivcsw, "waits": u.ru_nvcsw, "faults": u.ru_minflt, "written_blocks": u.ru_oublock, "steal": int(c[7]) if len(c) > 7 else 0, "io_wait": int(c[4]), "gc": sum(x["collections"] for x in gc.get_stats())}


def replay(E, tx, plans, way, steps, file, keep=False):
    """one replay; keep: also the times of every single change"""
    how, _, kind = way.partition(", "); base, E.base = E.base, file; E.open(kind != "no log", how == "fingerprint", False); E.base = base; h = E.host; w = None; every = 10 if way == "watcher, ten" else 1
    if how in ("watcher", "touched", "fingerprint"):
        w = Touched(h) if how == "touched" else Watch(h, sums=how == "fingerprint", together=how == "watcher"); h.pos["bug"] = h.position("bug")
        for i, (p, parts, _) in enumerate(plans): w.add(i, p, parts)
    qs = [(i, p[1][0].select("bug"), p[1][0].shown) for i, p in enumerate(plans)] if how == "all" else []; now = {i: True for i, _, _ in qs}
    wr, wa, cpu, told, wal, shrunk, hit = [], [], [], [], 0, 0, 0; duck = E.name == "duckdb"; before = Machine.counters(); t0 = clock()
    for k, t in enumerate(tx[:steps]):
        n = getattr(w, "again", 0); c = time.process_time() if duck else 0; x = clock(); E.write(t); y = clock()
        if w is not None: g = w.step() if (k + 1) % every == 0 else {}
        else:
            g = {}
            for i, q, shown in qs:
                v = {r[0]: tuple(r[1:]) for r in h.run(q)} == shown
                if v != now[i]: now[i] = v; g[i] = v
        z = clock(); hit += getattr(w, "again", 0) > n; wr.append((y - x) * 1e6); wa.append((z - y) * 1e6); told += [(k, p, bool(v)) for p, v in sorted(g.items())]
        if duck:
            cpu.append((time.process_time() - c) * 1e6); s = os.path.getsize(E.file + ".wal") if os.path.exists(E.file + ".wal") else 0; shrunk += s < wal; wal = s      # a log file that shrinks: the engine has made a checkpoint
    wall = clock() - t0; after = Machine.counters(); E.close(); cut = 1 if how == "all" else WARM; a, b = wr[cut:], sorted(wa[cut:]); at = lambda q: b[min(len(b) - 1, int(q * len(b)))]
    out = {"changes": len(wa), "counted": len(b), "write_mean_us": st.mean(a), "write_median_us": st.median(a), "mean_us": st.mean(b), "median_us": st.median(b), "p95_us": at(0.95), "p99_us": at(0.99), "max_us": b[-1], "wall_s": round(wall, 3), **{k: round(after[k] - before[k], 3) for k in after}, "load": os.getloadavg()[0], "reruns": getattr(w, "again", 0), "changes_with_rerun": hit, "told": told}
    if duck: out.update(checkpoints=shrunk, wal_bytes=wal)
    if keep: out["each"] = {"write_us": [round(x) for x in wr], "step_us": [round(x) for x in wa], "cpu_us": [round(x) for x in cpu]}
    return out


def compare(runs):
    """number of settings in which two ways sent different notices; the short replays are compared as far as they go"""
    G = collections.defaultdict(list); bad = 0
    for x in runs:
        if x["way"].split(",")[0] in ("watcher", "touched", "all") and x["way"] != "watcher, ten": G[x["engine"], x["previews"]].append(x)
    for v in G.values():
        full = max(v, key=lambda x: x["changes"]); bad += any(x["told"] != [t for t in full["told"] if t[0] < x["changes"]] for x in v)
    return bad


def main():
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--tracker", default="mozilla"); a.add_argument("--data", default="data"); a.add_argument("--toy", action="store_true"); a.add_argument("--rounds", type=int, default=5); a.add_argument("--tail", type=int, default=20000)
    a.add_argument("--minutes", type=float, default=22); a.add_argument("--scale", type=float, default=1); a = a.parse_args(); t0 = time.time(); os.makedirs(a.out, exist_ok=True)
    if not a.toy: bugs.fetch(a.data)
    H = bugs.load(a.data, a.tracker); rows, tx = prepare(H, a.tail); sql = statements(H, rows, 1000, 1); del H; print("rows", len(rows), "transactions", len(tx), "previews", len(sql), round(time.time() - t0, 1), "s", flush=True)
    distinct = {c: len({r[i] for r in rows.values()}) for i, c in enumerate(COLS)}; import duckdb
    res = {"tracker": a.tracker, "rows": len(rows), "previews": len(sql), "cpu": next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), ""), "sqlite": sqlite3.sqlite_version, "duckdb": duckdb.__version__, "steps": STEPS, "all_steps": {f"{e} {k}": v for (e, k), v in ALL.items()}, "warm": WARM, "seed": 5,
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "types": {}, "indexes": {}, "plans": {}, "file_mb": {}, "build_seconds": {}, "runs": []}
    tmp = tempfile.mkdtemp(prefix="dbs_", dir=os.path.join(a.out, "..")); engines, files = {}, {}
    for cls in (Sqlite, Duck):
        base = os.path.join(tmp, cls.name + ".base"); base_file(cls.name, rows, base); E = cls(base, os.path.join(tmp, cls.name + ".work")); engines[cls.name] = E; previews(E, sql); print(cls.name, "ready", round(time.time() - t0, 1), "s", flush=True)
    for e, _, n, ways in blocks():                                       # every file with indexes is built once, before the first round
        for w in ways:
            kind = w.partition(", ")[2]; m = n
            if kind in ("", "ten", "no log"): kind = "none"
            if " " in kind: kind, m = kind.split()[0], int(kind.split()[1])
            if kind in ("none", "column"): m = 0
            if (e, kind, m) in files: continue
            idx = design(kind, sql[:m] if m else sql, distinct); f, s = build(engines[e], tmp, kind, m, idx); files[e, kind, m] = (f, len(idx)); name = f"{e} {kind} {m}"; res["indexes"][name] = idx if kind in ("one", "types") else len(idx); res["build_seconds"][name] = s; res["file_mb"][name] = os.path.getsize(f) >> 20
            if m: res["types"][m] = len({shape(x)[0] for x in sql[:m]})
            if e == "sqlite" and kind in ("one", "types"):                # does the engine use the indexes? the plan of every preview query
                db = sqlite3.connect(f); c = collections.Counter()
                for _, parts, _ in previews(engines[e], sql)[:m]: d = " ".join(r[3] for r in db.execute("EXPLAIN QUERY PLAN " + parts[0].select("bug"))); c["search with an index" if "USING" in d and "INDEX" in d else "scan of the table"] += 1
                res["plans"][name] = dict(c); db.close()
            print("built", name, len(idx), "indexes", res["file_mb"][name], "MB", s, "s", res["plans"].get(name, ""), flush=True)
    M = Machine(rows, previews(engines["duckdb"], sql)); res["work"] = [[round(time.time() - t0, 1), *M.work()]]; plan = schedule(a.rounds); long = 0.0; t_round = time.time()

    def save():
        G = collections.defaultdict(list)
        for x in res["runs"]: G[x["engine"], x["block"], x["previews"], x["way"]].append(x)
        res["table"] = [dict(engine=e, block=b, previews=n, way=w, repetitions=len(v), changes=v[0]["changes"], indexes=v[0]["indexes"], reruns=v[0]["reruns"], changes_with_rerun=v[0]["changes_with_rerun"], notices=len(v[0]["told"]), **{k: st.median(x[k] for x in v) for k in ("mean_us", "median_us", "p95_us", "p99_us", "write_mean_us", "write_median_us")}, lowest_us=min(x["mean_us"] for x in v), highest_us=max(x["mean_us"] for x in v)) for (e, b, n, w), v in G.items()]
        res["different_answers"] = compare(res["runs"]); res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, "repeat.json"), "w"), separators=(",", ":"))
    for i, (rnd, block, e, kind, n, way) in enumerate(plan):
        if i and plan[i - 1][0] != rnd:                                  # only whole rounds: no new one if the longest so far does not fit any more
            long = max(long, time.time() - t_round); t_round = time.time(); save(); print("round", rnd - 1, "done", round(time.time() - t0, 1), "s, work", res["work"][-1][1:], flush=True)
            if 60 * a.minutes - (time.time() - t0) < 1.1 * long: print("no time for another round after", rnd, "rounds", flush=True); break
        E = engines[e]; how, _, k = way.partition(", "); m = n
        if " " in k and k != "no log": k, m = k.split()[0], int(k.split()[1])
        f, ni = files[e, k if k in ("column", "one", "types") else "none", m if k in ("one", "types") else 0]
        if how == "all": steps = 1 + max(1, int(a.scale * ALL[e, k][n]))
        elif kind == "writes": steps = max(WARM + 1, int(a.scale * (8000 if e == "sqlite" else 200)))
        else: steps = max(WARM + 1, int(a.scale * (1000 if how == "fingerprint" else STEPS[e][n])))
        x = replay(E, tx, previews(E, sql)[:n], way, steps, f, keep=e == "duckdb" and n == 100); res["work"].append([round(time.time() - t0, 1), *M.work()])
        x.update(engine=e, block=kind, previews=n, way=way, round=rnd, place=i, indexes=ni, at_s=round(time.time() - t0, 1)); res["runs"].append(x)
    save(); shutil.rmtree(tmp, ignore_errors=True)
    for x in sorted(res["table"], key=lambda x: (x["engine"], x["block"], x["previews"], x["way"])): print(f"{x['engine']:7s}{x['way']:20s} n {x['previews']:5d} indexes {x['indexes']:3d} reps {x['repetitions']:3d} changes {x['changes']:6d} mean {x['mean_us']:11.1f} [{x['lowest_us']:.1f}, {x['highest_us']:.1f}] median {x['median_us']:11.1f} p99 {x['p99_us']:11.1f} write mean {x['write_mean_us']:8.1f} median {x['write_median_us']:8.1f} us  notices {x['notices']} reruns {x['reruns']}")
    for j, name in ((1, "loop in Python"), (2, "conditions in DuckDB")): v = [w[j] for w in res["work"]]; print("fixed work,", name, "median", st.median(v), "lowest", min(v), "highest", max(v), "ms; above 1.25 times the median:", sum(z > 1.25 * st.median(v) for z in v), "of", len(v))
    print("settings in which the ways gave different notices:", res["different_answers"], "| rounds", 1 + max(x["round"] for x in res["runs"]), "| seconds", res["seconds"])


if __name__ == "__main__":
    main()
