"""random small trackers: Timeline against a recomputation by hand from the listed definitions"""
import json, os, random, sys
import numpy as np, pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "exp"))
import bugs
from bugs import COLS, FILES


def make(folder, seed):
    rng = random.Random(seed); nb, T = 40, 4000
    hist = {c: {} for c in COLS}; rep = {}; log = []
    for b in range(1, nb + 1):
        t = rng.randrange(0, T // 2); rep[str(b)] = {"opening": t, "reporter": rng.randrange(4)}
        for c in COLS:
            hist[c][str(b)] = [{"when": t, "what": f"{c}{rng.randrange(3)}", "who": rep[str(b)]["reporter"]}]
    ev = []
    for _ in range(300):
        b = rng.randrange(1, nb + 1); ev.append((rng.randrange(rep[str(b)]["opening"] + 1, T), rng.randrange(4), b, rng.choice(COLS), None))
    for _ in range(6):                                     # bulk writes with a real condition
        t = rng.randrange(T // 2, T - 100); ev.append((t, rng.randrange(4), None, rng.choice(COLS[:9]), rng.sample(COLS[:9], 2)))
    for t, who, b, c, cond in sorted(ev, key=lambda x: (x[0], x[1], x[2] or 0)):
        def now(bb, cc): return hist[cc][str(bb)][-1]["what"]
        if b is not None:
            v = f"{c}{rng.randrange(3)}"
            if hist[c][str(b)][-1]["when"] <= t: hist[c][str(b)].append({"when": t, "what": v, "who": who})
        else:
            vals = {cc: f"{cc}{rng.randrange(3)}" for cc in cond}; new = f"{c}{rng.randrange(3)}"; tt = t
            for bb in range(1, nb + 1):
                if all(now(bb, cc) == v for cc, v in vals.items()) and now(bb, c) != new and all(hist[cc][str(bb)][-1]["when"] <= tt for cc in COLS):
                    hist[c][str(bb)].append({"when": tt, "what": new, "who": who}); tt += rng.randrange(0, 3)
    d = os.path.join(folder, "v02", "toy"); os.makedirs(d)
    json.dump({"reports": rep}, open(os.path.join(d, "reports.json"), "w"))
    for c in COLS:
        f = FILES.get(c, c); json.dump({f: hist[c]}, open(os.path.join(d, f + ".json"), "w"))


def listing(g, cur, show):
    out = {}
    for b in range(len(cur)):
        x = cur[b]
        if x[0] < 0: continue
        if g["kind"] == "list": ok = b in g["bugs"]
        else: ok = all(x[c] in v for c, v in g["cond"].items()) and all(x[c] != v for c, v in g["nots"].items())
        if ok: out[b] = tuple(x[show])
    return out


@pytest.mark.parametrize("seed", range(25))
def test_timeline(tmp_path, monkeypatch, seed):
    monkeypatch.setattr(bugs, "MINROWS", 2); make(tmp_path, seed)
    H = bugs.load(tmp_path, "toy"); W = bugs.statements(H, bugs.mine(H)); assert W
    kinds = set()
    for g in W:
        kinds.add(g["kind"]); tl = bugs.Timeline(H, g, days=1); show = tl.show
        end = listing(g, bugs.state_at(H, g["t"]), show)
        if g["kind"] == "condition": assert set(end) == g["bugs"]
        for w in (5, 60, 300, 1500):
            t0 = g["t"] - w; s0 = bugs.state_at(H, t0 + 1); start = listing(g, s0, show); r = tl.at(w)
            assert r["rows"] == len(start) and r["could"] == (2 * len(set(start) & g["bugs"]) >= len(g["bugs"]))
            if not r["could"]: continue
            # play every transaction after the preview
            idx = [a for a in range(len(H.when)) if t0 < H.when[a] < g["t"]]
            cur = s0.copy(); lastby = {}; first = first_all = None; steps = []; table = cond = vers = used = None
            prev = dict(start)
            for a in idx:
                b = int(H.bug[a]); cur[b] = H.after[a]; now = listing(g, cur, show)
                if g["kind"] == "list": now = {k: v for k, v in now.items() if k in start}
                if now.get(b) != prev.get(b): lastby[b] = int(H.who[a])
                D = {k for k in set(now) | set(start) if now.get(k) != start.get(k)}; O = {k for k in D if lastby[k] != g["who"]}
                tt = int(H.when[a]) - t0
                if D and first_all is None: first_all = tt
                if O and first is None: first = tt
                oth = H.who[a] != g["who"]
                if oth and table is None: table = tt
                if oth and used is None and now.get(b) != prev.get(b): used = tt
                if oth and vers is None and b in start: vers = tt
                steps.append((tt, bool(O))); prev = now
            now = prev
            D = {k for k in set(now) | set(start) if now.get(k) != start.get(k)}; O = {k for k in D if lastby[k] != g["who"]}
            assert r["outdated_all"] == bool(D) and r["outdated"] == bool(O) and r["first"] == first and r["first_all"] == first_all
            assert r["differ"] == len(O) and r["entered"] == sum(k not in start for k in O) and r["unseen"] == sum(k in now for k in O)
            assert r["table_first"] == table and r["used_first"] == used and r["version_first"] == vers
            assert r["values"] == any(k in start for k in O)
            for tau in (7, 50, 400):
                last = (-(-w // tau) - 1) * tau; st = [d for x, d in steps if x <= last]; said = bool(st and st[-1]); seen = None
                for q in range(tau, last + 1, tau):
                    z = [d for x, d in steps if x <= q]
                    if z and z[-1]: seen = q; break
                assert bugs.polled(r["steps"], w, tau) == (said, seen)
    if seed == 0: print(kinds)
