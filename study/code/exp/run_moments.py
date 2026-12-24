"""run_moments.py: the conditions of the recovered statements at random moments instead of the moment before the write (PLAN_ADDENDUM_R3.md).

A recovered condition fits the state at the write, so an earlier preview can differ for this reason alone. Here every statement with a condition is asked
at moments that have nothing to do with its write: the program follows how many bugs the condition selects through the whole history, draws moments
uniformly from the time in which it selects at least ten (the size of a bulk write), takes the preview there and compares it again one wait later.
Reading "any time": the whole history; reading "near": the 90 days before and the 90 days after the write. Same entries, same rule for changes of others
(the last change of an entry comes from another person than the writer) as in run_bugs.py.
Usage: python3 -B run_moments.py TRACKER OUTDIR [--data FOLDER] [--windows windows.json] [--draws 20] [--boot 2000] [--control 60]
"""
import argparse, csv, gzip, json, os, time
import numpy as np
import bugs
from bugs import COLS, DAY, TITLE
from run_bugs import GRID, interval

LAST, NEAR = 30 * DAY, 90 * DAY


class Life:
    """one condition through the whole history"""

    def __init__(self, H, g):
        self.H, self.g = H, g; cond, nots = g["cond"], g["nots"]; ma, mb = bugs.mask(cond, nots, H.before), bugs.mask(cond, nots, H.after)
        self.show = show = sorted(set(cond) | set(nots) | set(g["set"]) | {TITLE}); both = np.flatnonzero(ma & mb); diff = (H.before[both][:, show] != H.after[both][:, show]).any(axis=1)
        self.rel = np.sort(np.concatenate([np.flatnonzero(ma != mb), both[diff]])); self.ma, self.mb = ma[self.rel], mb[self.rel]; self.when = H.when[self.rel]; self.bug = H.bug[self.rel]
        self.a, self.b = H.before[self.rel][:, show], H.after[self.rel][:, show]; self.other = H.who[self.rel] != g["who"]
        n = np.cumsum(self.mb.astype(np.int64) - self.ma.astype(np.int64)); end = np.flatnonzero(np.append(self.when[1:] != self.when[:-1], True)) if len(self.rel) else np.zeros(0, int)
        self.t, self.n = self.when[end], n[end]                       # number of selected bugs from t[i] on

    def moments(self, k, lo, hi, rng, least=bugs.MINROWS):
        """k moments, uniform over the seconds of [lo, hi) in which at least `least` bugs are selected; their total length in days"""
        a = np.maximum(self.t, lo); b = np.minimum(np.append(self.t[1:], hi), hi); ok = (self.n >= least) & (b > a); a, b = a[ok], b[ok]
        if not len(a): return np.zeros(0, np.int64), 0.0
        c = np.cumsum(b - a); u = np.sort(rng.integers(0, c[-1], k)); i = np.searchsorted(c, u, side="right"); return b[i] - (c[i] - u), c[-1] / DAY

    def look(self, T, w):
        """preview taken at T (all transactions up to T), looked at again before T + w: outdated by anybody, outdated by others, number of entries that differ"""
        x, y = np.searchsorted(self.when, T, side="right"), np.searchsorted(self.when, T + w, side="left")
        if y <= x: return False, False, 0
        b = self.bug[x:y]; _, f = np.unique(b, return_index=True); _, l = np.unique(b[::-1], return_index=True); f, l = x + f, y - 1 - l      # first and last change of each bug
        was, now = self.ma[f], self.mb[l]; d = (was != now) | (was & now & (self.a[f] != self.b[l]).any(axis=1)); return bool(d.any()), bool((d & self.other[l]).any()), int(d.sum())


def slow(H, g, show, T, w):
    """the same answer from the rebuilt table"""
    out = []
    for t in (T + 1, T + w):
        cur = bugs.state_at(H, t); out.append({int(b): tuple(cur[b, show].tolist()) for b in bugs.select(g["cond"], g["nots"], cur)})
    return out


def main():
    a = argparse.ArgumentParser(); a.add_argument("tracker"); a.add_argument("out"); a.add_argument("--data", default="data"); a.add_argument("--windows"); a.add_argument("--draws", type=int, default=20); a.add_argument("--boot", type=int, default=2000); a.add_argument("--control", type=int, default=60)
    a = a.parse_args(); t0 = time.time(); os.makedirs(a.out, exist_ok=True); sums = bugs.fetch(a.data) if a.tracker != "toy" else {}; H = bugs.load(a.data, a.tracker); W = bugs.statements(H, bugs.mine(H)); C = [(j, g) for j, g in enumerate(W) if g["kind"] == "condition"]
    who_no = {p: i for i, p in enumerate(sorted({g["who"] for g in W}))}; first, last = int(H.when[0]), int(H.when[-1]) - LAST; grid = list(GRID); print("loaded", H.stat, "conditions", len(C), round(time.time() - t0, 1), "s", flush=True)
    if a.windows and os.path.exists(a.windows):
        z = json.load(open(a.windows))
        for name, v in (("agent plan", z["tracelab"]["tools"].get("ExitPlanMode")), ("agent pull request", (z.get("aidev") or {}).get("merge"))): grid += [(name, max(1, int(round(q)))) for q in v["percentiles_1_100"][:99]] if v else []
    S, days, check = {}, {}, []; f = gzip.open(os.path.join(a.out, f"moments_{a.tracker}.csv.gz"), "wt", newline=""); cw = csv.writer(f); cw.writerow(["reading", "write", "person", "moment", "selected", "window", "seconds", "outdated", "outdated_all", "differ"])
    for j, g in C:
        L = Life(H, g)
        for reading, lo, hi in (("any time", first, last), ("near", max(first, g["t"] - NEAR), min(last, g["t"] + NEAR))):
            T, d = L.moments(a.draws, lo, hi, np.random.default_rng([1, j, reading == "near"])); days.setdefault(reading, []).append(d)
            for t in T.tolist():
                n = int(L.n[np.searchsorted(L.t, t, side="right") - 1]); check.append((j, t, L.look(t, DAY), n, reading))
                for name, w in grid if reading == "any time" else GRID:
                    al, oth, m = L.look(t, w); S.setdefault((reading, name), {}).setdefault(j, []).append((oth, al))
                    if name in dict(GRID): cw.writerow([reading, j, who_no[g["who"]], t - first, n, name, w, int(oth), int(al), m])
    f.close(); print("looked", round(time.time() - t0, 1), "s", flush=True); rng = np.random.default_rng(1); wrong = 0; pick = rng.choice(len(check), min(a.control, len(check)), replace=False) if check else []
    for i in pick:                                                    # control: the rebuilt table gives the same number of bugs and the same answer
        j, t, (al, oth, m), n, _ = check[i]; g = W[j]; x, y = slow(H, g, sorted(set(g["cond"]) | set(g["nots"]) | set(g["set"]) | {TITLE}), t, DAY); wrong += (x != y) != al or len(x) != n or sum(x.get(b) != y.get(b) for b in x.keys() | y.keys()) != m
    res = {"tracker": a.tracker, "commit": bugs.COMMIT, "sha256": {k: v for k, v in sums.items() if k.startswith(a.tracker)}, "conditions": len(C), "draws": a.draws, "control": {"compared": len(pick), "wrong": int(wrong)}, "tables": {}}
    for (reading, name), v in S.items():                              # every statement has the same weight
        js = sorted(v); p = np.array([who_no[W[j]["who"]] for j in js]); o, al = (np.array([np.mean([q[i] for q in v[j]]) for j in js]) for i in (0, 1)); sh, sa = (interval(z, np.ones(len(js)), p, a.boot, np.random.default_rng(1)) for z in (o, al))
        res["tables"][f"{reading}|{name}"] = {"statements": len(js), "persons": len(set(p.tolist())), "looks": sum(map(len, v.values())), "outdated": float(sh[0]), "lo": sh[1], "hi": sh[2], "outdated_all_changes": float(sa[0]), "all_lo": sa[1], "all_hi": sa[2]}
    res["days_with_ten_bugs_median"] = {k: float(np.median(v)) for k, v in days.items()}; res["never_ten_bugs"] = {k: int(sum(x == 0 for x in v)) for k, v in days.items()}; res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, f"moments_{a.tracker}.json"), "w"), indent=1)
    for k, x in res["tables"].items(): print(f"{k:32s} statements {x['statements']} looks {x['looks']} outdated by others {100 * x['outdated']:.1f} [{100 * x['lo']:.1f}, {100 * x['hi']:.1f}] by anybody {100 * x['outdated_all_changes']:.1f} percent")
    print("control", res["control"], "median days with ten bugs", res["days_with_ten_bugs_median"], "never", res["never_ten_bugs"], "| seconds", res["seconds"])


if __name__ == "__main__":
    main()
