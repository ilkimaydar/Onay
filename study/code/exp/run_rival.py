"""run_rival.py: the strongest rival of the watcher. Both test the conditions of all open previews on the changed rows in one query. For a preview
that a change touches (the new row satisfies its condition, or the key is among its rows as they were shown or as they are now), the watcher runs the
row query on the changed rows, and the rival runs the whole preview query on the table again and compares the result with the shown one.

Same table, previews and transactions as in run_cost.py. Every way replays the same first transactions, so the means per change can be compared.
Usage: python3 -B run_rival.py OUTDIR [--tracker mozilla] [--data data] [--toy] [--reps 3] [--minutes 10] [--scale 1]
"""
import argparse, hashlib, json, os, random, sqlite3, statistics as st, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugs
from run_cost import Duck, Sqlite, base_file, clock, prepare, previews, statements
from watch.hosts import Watch

STEPS = {"sqlite": {1: 10000, 10: 10000, 100: 8000, 1000: 600}, "duckdb": {1: 200, 10: 200, 100: 100, 1000: 16}}      # transactions that are replayed


class Touched(Watch):
    """tests the conditions on the changed rows as Watch(together=True), then runs each touched preview again on the table"""

    def __init__(self, host):
        super().__init__(host, together=True); self.full, self.extra, self.now, self.again = {}, {}, {}, 0

    def add(self, pid, plan, parts):
        super().add(pid, plan, parts); self.full[pid] = (parts[0].select("bug"), parts[0].shown); self.extra[pid] = set(); self.now[pid] = True

    def step(self):
        h, t = self.host, "bug"; a, b = h.pos[t], h.position(t)
        if a == b: return {}
        h.pos[t] = b; keys = h.written(t, (a)); ids, q = self._common(t); touched = {}
        for r in h.run(q, (a,)):
            for x, v in zip(ids, r[1:]):
                if v: touched[x] = 1
        for k in keys:
            for x in self.lists[t].get(k, ()): touched[x] = 1
        out = {}
        for x in touched:
            pid = x[0]; q, shown = self.full[pid]; got = {r[0]: tuple(r[1:]) for r in h.run(q)}; self.again += 1; new = got.keys() - shown.keys()
            for k in new - self.extra[pid]: self.lists[t].setdefault(k, set()).add(x)                     # a row that has entered can leave again
            for k in self.extra[pid] - new: self.lists[t][k].discard(x)
            self.extra[pid] = new; holds = got == shown
            if holds != self.now[pid]: self.now[pid] = holds; out[pid] = holds
        return out


def replay(E, tx, sql, way, n, steps, index):
    plans = previews(E, sql)[:n]; E.open(True, False, index); h = E.host; w = Touched(h) if way == "rival" else Watch(h, together=True); h.pos["bug"] = h.position("bug")
    for i, (p, parts, _) in enumerate(plans): w.add(i, p, parts)
    wr, wa, told, hit = [], [], [], 0
    for k, t in enumerate(tx[:steps]):
        c = getattr(w, "again", 0); x = clock(); E.write(t); y = clock(); g = w.step(); z = clock(); hit += getattr(w, "again", 0) > c
        wr.append((y - x) * 1e6); wa.append((z - y) * 1e6); told += [(k, p, bool(v)) for p, v in sorted(g.items())]
    E.close(); s = sorted(wa[5:])
    return {"transactions": len(wa), "write_us": st.median(wr), "watch_mean_us": st.mean(wa[5:]), "watch_us": st.median(s), "watch_p95_us": s[int(0.95 * len(s))], "watch_p99_us": s[int(0.99 * len(s))], "watch_max_us": s[-1], "notices": len(told), "reruns": getattr(w, "again", 0),
            "changes_with_rerun": hit, "answers": hashlib.sha256(repr(told).encode()).hexdigest()[:16]}


def main():
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--tracker", default="mozilla"); a.add_argument("--data", default="data"); a.add_argument("--toy", action="store_true"); a.add_argument("--reps", type=int, default=3); a.add_argument("--tail", type=int, default=20000)
    a.add_argument("--sizes", default="1,10,100,1000"); a.add_argument("--minutes", type=float, default=10); a.add_argument("--scale", type=float, default=1); a = a.parse_args()
    t0 = time.time(); os.makedirs(a.out, exist_ok=True)
    if not a.toy: bugs.fetch(a.data)
    H = bugs.load(a.data, a.tracker); rows, tx = prepare(H, a.tail); sizes = [int(x) for x in a.sizes.split(",")]; sql = statements(H, rows, max(sizes), 1); del H; print("rows", len(rows), "transactions", len(tx), "previews", len(sql), round(time.time() - t0, 1), "s", flush=True)
    import duckdb
    res = {"tracker": a.tracker, "rows": len(rows), "previews": len(sql), "cpu": next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), ""), "sqlite": sqlite3.sqlite_version, "duckdb": duckdb.__version__, "steps": STEPS, "runs": []}
    tmp = tempfile.mkdtemp(prefix="dbs_", dir=os.path.join(a.out, "..")); engines = []
    for cls in (Sqlite, Duck):
        base = os.path.join(tmp, cls.name + ".base"); base_file(cls.name, rows, base); E = cls(base, os.path.join(tmp, cls.name + ".work")); engines.append(E); previews(E, sql); print(cls.name, "ready", round(time.time() - t0, 1), "s", flush=True)

    def save():
        tab = {}
        for x in res["runs"]: tab.setdefault((x["engine"], x["way"], x["previews"]), []).append(x)
        res["table"] = [dict(engine=e, way=w, previews=n, reps=len(v), transactions=v[0]["transactions"], notices=v[0]["notices"], reruns=v[0]["reruns"], changes_with_rerun=v[0]["changes_with_rerun"], same_answers=len({x["answers"] for x in v}) == 1, **{k: st.median(x[k] for x in v) for k in ("write_us", "watch_mean_us", "watch_us", "watch_p95_us", "watch_p99_us", "watch_max_us")}) for (e, w, n), v in tab.items()]
        A = {}
        for x in res["runs"]: A.setdefault((x["engine"], x["previews"]), set()).add(x["answers"])
        res["different_answers"] = sum(len(v) > 1 for v in A.values()); res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, "rival.json"), "w"), indent=1)
    for rep in range(a.reps):
        for E in engines:
            conf = [(w, n, i) for n in sizes for w, i in (("watcher", False), ("rival", False), ("rival", True))]; random.Random(rep).shuffle(conf)
            for w, n, i in conf:
                if time.time() - t0 > 60 * a.minutes: print("limit reached in repetition", rep, "of", E.name, flush=True); break
                x = replay(E, tx, sql, w, min(n, len(sql)), max(6, int(a.scale * STEPS[E.name][n])), i); x.update(engine=E.name, way=w + (", indexes" if i else ""), previews=n, rep=rep); res["runs"].append(x)
            save(); print(E.name, "repetition", rep, round(time.time() - t0, 1), "s", flush=True)
    for x in sorted(res["table"], key=lambda x: (x["engine"], x["previews"], x["way"])): print(f"{x['engine']:7s}{x['way']:16s} n {x['previews']:5d} reps {x['reps']} tx {x['transactions']:6d} mean {x['watch_mean_us']:10.1f} median {x['watch_us']:10.1f} p99 {x['watch_p99_us']:10.1f} max {x['watch_max_us']:10.0f} us  notices {x['notices']} reruns {x['reruns']}")
    print("settings in which the ways gave different notices:", res["different_answers"], "| seconds", res["seconds"])


if __name__ == "__main__":
    main()
