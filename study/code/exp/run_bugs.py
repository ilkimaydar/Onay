"""run_bugs.py: how often changes overtake real bulk writes, and who notices (PLAN.md, Section 2).

Usage: python3 -B run_bugs.py TRACKER OUTDIR [--data FOLDER] [--windows windows.json] [--limit N] [--boot 2000]
"""
import argparse, csv, gzip, hashlib, json, multiprocessing as mp, os, sqlite3, time
import numpy as np
import bugs
from bugs import COLS, DAY

GRID = [("1 min", 60), ("10 min", 600), ("1 h", 3600), ("8 h", 28800), ("1 day", DAY), ("3 days", 3 * DAY), ("7 days", 7 * DAY), ("30 days", 30 * DAY)]
CURVE = [60 * x for x in (1, 2, 5, 10, 20, 40, 60, 120, 240, 480, 960, 1440, 2880, 4320, 7200, 10080, 20160, 43200)]
POLL = [("run again every minute", 60), ("run again every 10 minutes", 600), ("run again every hour", 3600)]
WAYS = ["ours", "any write to the table", "change under the condition", "change of a used column", "versions of listed rows", "values of listed rows"] + [p[0] for p in POLL]
KEY = {"any write to the table": "table", "change under the condition": "condition", "change of a used column": "used", "versions of listed rows": "version"}


def code_hash():
    h = hashlib.sha256()
    for f in ("bugs.py", "run_bugs.py"):
        h.update(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f), "rb").read())
    return h.hexdigest()


def one(tl, w):
    r = tl.at(w)
    if not r["could"]:
        return None
    said = {"ours": r["outdated"], "values of listed rows": r["values"]}
    when = {"ours": r["first"], "values of listed rows": None}
    for name, k in KEY.items():
        said[name], when[name] = r[k], r[k + "_first"]
    for name, tau in POLL:
        said[name], when[name] = bugs.polled(r["steps"], w, tau)
    return r, said, when


def interval(num, den, who, boot, rng):
    """share with a 95 percent interval, resampling persons"""
    p, inv = np.unique(who, return_inverse=True)
    a, b = np.bincount(inv, num, len(p)), np.bincount(inv, den, len(p))
    if b.sum() == 0:
        return None, None, None
    q = rng.integers(0, len(p), (boot, len(p)))
    d = b[q].sum(1); x = a[q].sum(1)[d > 0] / d[d > 0]
    return a.sum() / b.sum(), float(np.quantile(x, 0.025)), float(np.quantile(x, 0.975))


def control(H, writes, tls, w, k, seed):
    """the same question answered by SQLite on the rebuilt table"""
    rng = np.random.default_rng(seed); pick = sorted(rng.choice(len(writes), min(k, len(writes)), replace=False).tolist())
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, " + ", ".join(f"{c} INT" for c in COLS) + ")")
    db.execute("PRAGMA synchronous=OFF")
    points = sorted([(writes[j]["t"] - w, 1, j, 0) for j in pick] + [(writes[j]["t"], 0, j, 1) for j in pick])   # after <= t-w; before < t
    a, got = 0, {}
    ins = "INSERT OR REPLACE INTO bug VALUES (" + ",".join("?" * 11) + ")"
    for tt, right, j, end in points:
        b = int(np.searchsorted(H.when, tt, side="right" if right else "left"))
        if b > a:
            u, i = np.unique(H.bug[a:b][::-1], return_index=True)
            im = H.after[b - 1 - i]
            db.execute("BEGIN"); db.executemany(ins, ([int(x)] + y for x, y in zip(u, im.tolist()))); db.execute("COMMIT"); a = b
        g = writes[j]; show = tls[j].show
        if g["kind"] == "condition":
            c = [f"{COLS[c]} IN ({','.join(map(str, sorted(v)))})" for c, v in g["cond"].items()] + [f"{COLS[c]} <> {v}" for c, v in g["nots"].items()]
        else:
            c = [f"id IN ({','.join(map(str, sorted(g['bugs'])))})"]
        got[j, end] = set(db.execute(f"SELECT id, {', '.join(COLS[c] for c in show)} FROM bug WHERE {' AND '.join(c)}").fetchall())
    wrong = 0; compared = 0
    for j in pick:
        r = tls[j].at(w); x, y = got[j, 0], got[j, 1]
        if writes[j]["kind"] == "list":
            ids = {q[0] for q in x}; y = {q for q in y if q[0] in ids}
        if r["could"]:
            compared += 1; wrong += (x != y) != r["outdated_all"] or len(x) != r["rows"]
    return {"sqlite": sqlite3.sqlite_version, "writes": len(pick), "compared": compared, "wrong": wrong, "window_s": w}


def _child(i): return _reading(i)[:2]


def main():
    a = argparse.ArgumentParser(); a.add_argument("tracker"); a.add_argument("out"); a.add_argument("--data", default="data"); a.add_argument("--windows")
    a.add_argument("--limit", type=int, default=0); a.add_argument("--boot", type=int, default=2000); a.add_argument("--control", type=int, default=200); a = a.parse_args()
    t0 = time.time(); os.makedirs(a.out, exist_ok=True)
    sums = bugs.fetch(a.data); H = bugs.load(a.data, a.tracker); print("loaded", H.stat, round(time.time() - t0, 1), "s", flush=True)
    W = bugs.statements(H, bugs.mine(H)); print("writes", len(W), {k: sum(g["kind"] == k for g in W) for k in ("condition", "list")}, round(time.time() - t0, 1), "s", flush=True)
    if a.limit:
        W = W[:a.limit]
    res = {"tracker": a.tracker, "commit": bugs.COMMIT, "sha256": {k: v for k, v in sums.items() if k.startswith(a.tracker)}, "code_sha256": code_hash(), "input": H.stat,
           "writes": {"all": len(W), "persons": len({g["who"] for g in W}), "with_gone_rows": sum(not g["exists_all"] for g in W)}, "tables": {}}
    for k in ("condition", "list"):
        s = [len(g["bugs"]) for g in W if g["kind"] == k]
        res["writes"][k] = {"n": len(s), "rows_median": float(np.median(s)) if s else None, "rows_max": max(s) if s else None,
                            "columns": {c: sum(COLS.index(c) in g["set"] for g in W if g["kind"] == k) for c in COLS[:9]},
                            "conditions_median": float(np.median([len(g["cond"]) + len(g["nots"]) for g in W if g["kind"] == k])) if s else None}
    grid = [(n, w, "grid") for n, w in GRID]
    if a.windows and os.path.exists(a.windows):
        z = json.load(open(a.windows))
        for name, v in (("agent plan", z.get("tracelab", {}).get("tools", {}).get("ExitPlanMode")), ("agent question", z.get("tracelab", {}).get("tools", {}).get("AskUserQuestion")), ("agent pull request", z.get("aidev", {}).get("merge"))):
            if v:
                grid += [(name, max(1, int(round(q))), "measured") for q in v["percentiles_1_100"][:99]]      # the last one is the maximum
    variants = [("main", "listed", False), ("without title", "no title", False), ("all columns", "all", False), ("general condition", "listed", True)]
    fcsv = gzip.open(os.path.join(a.out, f"pairs_{a.tracker}.csv.gz"), "wt", newline=""); cw = csv.writer(fcsv)
    cw.writerow(["variant", "write", "person", "kind", "window", "seconds", "rows", "outdated", "outdated_all", "first", "differ", "entered", "left", "unseen"] + [f"said:{x}" for x in WAYS] + [f"when:{x}" for x in WAYS])
    who_no = {p: i for i, p in enumerate(sorted({g["who"] for g in W}))}
    def save(): res["seconds"] = round(time.time() - t0, 1); json.dump(res, open(os.path.join(a.out, f"bugs_{a.tracker}.json"), "w"), indent=1, default=lambda x: x.item() if hasattr(x, "item") else str(x))

    def reading(i):
        """one of the four readings; returns its table, its rows for the CSV file and, for the main one, the timelines and the points of the curve"""
        vname, disp, gen = variants[i]; rng = np.random.default_rng(1 if i == 0 else [1, i]); rows, lines, tls, curve = [], [], {}, {}
        for j, g in enumerate(W):
            tl = bugs.Timeline(H, g, 30, disp, gen)
            if vname == "main":
                tls[j] = tl
            for name, w, kind in (grid if vname == "main" else grid[:len(GRID)]):
                x = one(tl, w)
                if x is None:
                    continue
                r, said, when = x
                rows.append((j, who_no[g["who"]], g["kind"], name, w, r, said, when))
                if kind == "grid":
                    lines.append([vname, j, who_no[g["who"]], g["kind"], name, w, r["rows"], int(r["outdated"]), int(r["outdated_all"]), r["first"], r["differ"], r["entered"], r["left"], r["unseen"]]
                                 + [int(said[x]) for x in WAYS] + [when[x] for x in WAYS])
        if vname == "main":                          # points of the curve in the figure
            for kind in ("condition", "list"):
                for w in CURVE:
                    x = [(who_no[g["who"]], tls[j].at(w)) for j, g in enumerate(W) if g["kind"] == kind]
                    x = [(p, r["outdated"]) for p, r in x if r["could"]]
                    if x:
                        sh = interval(np.array([o for _, o in x], float), np.ones(len(x)), np.array([p for p, _ in x]), a.boot, rng)
                        curve.setdefault(kind, []).append({"seconds": w, "pairs": len(x), "outdated": sh[0], "lo": sh[1], "hi": sh[2]})
        out = {}
        for kind in ("condition", "list"):
            for name in dict.fromkeys(n for n, _, _ in grid):
                s = [x for x in rows if x[2] == kind and x[3] == name]
                if not s:
                    continue
                who = np.array([x[1] for x in s]); od = np.array([x[5]["outdated"] for x in s]); ow = np.array([x[4] for x in s], float)
                sh = interval(od.astype(float), np.ones(len(s)), who, a.boot, rng); sa = np.mean([x[5]["outdated_all"] for x in s])
                e = {"pairs": len(s), "writes": len({x[0] for x in s}), "outdated": sh[0], "lo": sh[1], "hi": sh[2], "outdated_all_changes": float(sa), "ways": {}}
                f = np.array([x[5]["first"] if x[5]["outdated"] else np.nan for x in s], float)
                if od.any():
                    e["part_of_wait_left_median"] = float(np.nanmedian(1 - f / ow)); e["rows_that_differ_median"] = float(np.median([x[5]["differ"] for x in s if x[5]["outdated"]]))
                    e["with_new_rows"] = float(np.mean([x[5]["entered"] > 0 for x in s if x[5]["outdated"]])); e["rows_nobody_approved_mean"] = float(np.mean([x[5]["unseen"] for x in s]))
                    e["rerun_changes_unseen_rows"] = float(np.mean([x[5]["unseen"] > 0 for x in s])); e["replay_overwrites"] = float(np.mean([x[5]["differ"] - x[5]["entered"] > 0 for x in s]))
                for m in WAYS:
                    sd = np.array([x[6][m] for x in s]); miss = interval((od & ~sd).astype(float), od.astype(float), who, a.boot, rng); fal = interval((~od & sd).astype(float), (~od).astype(float), who, a.boot, rng)
                    dl = [x[7][m] - x[5]["first"] for x in s if x[5]["first"] is not None and x[7][m] is not None and x[7][m] >= x[5]["first"]]
                    e["ways"][m] = {"missed": miss[0], "missed_lo": miss[1], "missed_hi": miss[2], "false": fal[0], "false_lo": fal[1], "false_hi": fal[2], "delay_median_s": float(np.median(dl)) if dl else None}
                out[f"{kind}|{name}"] = e
        return out, lines, tls, curve

    global _reading; _reading = reading              # the other three readings run beside the main one, each in a process of its own
    pool = mp.get_context("fork").Pool(3); others = [pool.apply_async(_child, (i,)) for i in (1, 2, 3)]; pool.close()
    out, lines, tls, curve = reading(0); cw.writerows(lines); res["tables"]["main"] = out; res["curve"] = curve; print("main", round(time.time() - t0, 1), "s", flush=True); save()
    res["control"] = control(H, W, tls, DAY, a.control, 1); print("control", res["control"], round(time.time() - t0, 1), "s", flush=True); save()
    for i, o in zip((1, 2, 3), others):
        out, lines = o.get(); cw.writerows(lines); res["tables"][variants[i][0]] = out; print(variants[i][0], round(time.time() - t0, 1), "s", flush=True); save()
    fcsv.close()
    # candidates for a real example, by a fixed rule: condition write of at most 60 bugs, outdated by others within a day; smallest first
    ex = []
    for j, g in enumerate(W):
        if g["kind"] == "condition" and len(g["bugs"]) <= 60:
            r = tls[j].at(DAY)
            if r["could"] and r["outdated"]:
                tl = tls[j]; a0 = int(np.searchsorted(tl.when, g["t"] - DAY, side="right"))
                ev = [{"s": int(tl.when[q]) - g["t"] + DAY, "bug": int(H.ids[tl.bug[q]]), "before": tl.lists[z][0] is not None, "after": tl.lists[z][1] is not None, "other": bool(tl.other[q]),
                       "columns": [COLS[c] for c in range(len(COLS)) if H.before[tl.i0 + q, c] != H.after[tl.i0 + q, c]] if tl.lists[z][0] is not None or H.before[tl.i0 + q, 0] >= 0 else ["new"]}
                      for z, q in enumerate(tl.rel) if q >= a0]
                ex.append({"write": j, "t": g["t"], "bugs": len(g["bugs"]), "rows": r["rows"], "entered": r["entered"], "left": r["left"], "first_s": r["first"], "conditions": [COLS[c] for c in g["cond"]], "sets": [COLS[c] for c in g["set"]],
                           "listed_at_the_end": [int(H.ids[b]) for b in sorted(g["bugs"])], "events": ev[:30]})
    res["examples"] = sorted(ex, key=lambda x: (x["bugs"], x["t"]))[:40]; save()
    print("written", res["seconds"], "s")


if __name__ == "__main__":
    main()
