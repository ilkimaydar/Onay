"""analyze.py: the numbers of run U1 from its stored files (PLAN_U1.md, PLAN_U1_deviations.md).

Usage: python3 -B analyze.py RESULTS_DIR  ->  RESULTS_DIR/result.json and a printed table. Reads only part*_rep*.json.
Reported per way and setting: the median over the three repetitions of the mean time after a change, with lowest and highest,
the median memory added by the open previews, and the checks of the notices.
"""
import collections, glob, json, os, statistics as st, sys

out = sys.argv[1]
runs = []                                           # (part, rep, run)
for rep in (0, 1, 2):
    for part in "ABC":
        d = json.load(open(os.path.join(out, f"part{part}_rep{rep}.json")))
        rows = d["runs"]
        again = os.path.join(out, f"partB_dbsp_rep{rep}.json")
        if part == "B" and os.path.exists(again):          # D8: the engine rows of the first program are replaced
            rows = [x for x in rows if x["engine"] != "dbsp"] + json.load(open(again))["runs"]
        for x in rows:
            if part == "B" and str(x["setting"]) == "100":        # D9: these are the same 10 previews, with 200 changes
                x["setting"] = "10, 200 changes"
        runs += [(part, rep, x) for x in rows]

G = collections.defaultdict(list)
for part, rep, x in runs:
    G[part, str(x["setting"]), x["engine"], x["way"]].append(x)

table = []
for (part, setting, engine, way), v in sorted(G.items()):
    e = {"part": part, "setting": setting, "engine": engine, "way": way, "reps": len(v), "changes": sorted({x["transactions"] for x in v})}
    for k in ("mean_us", "median_us", "p95_us", "open_ms"):
        e[k] = st.median(x[k] for x in v)
    e["mean_us_lo"] = min(x["mean_us"] for x in v); e["mean_us_hi"] = max(x["mean_us"] for x in v)
    e["memory_mb"] = st.median(x["rss_open_mb"] - x["rss_before_mb"] for x in v)
    e["notices"] = sorted({x["notices"] for x in v}); e["notices_sha"] = sorted({x["notices_sha"] for x in v})
    if "runs" in v[0]:
        e["confirm_runs"] = sorted({x["runs"] for x in v})
        if "runs_same" in v[0]:
            e["confirm_runs_same"] = sorted({x["runs_same"] for x in v})
            e["confirm_share_same"] = sum(x["runs_same"] for x in v) / sum(x["runs"] for x in v)
    if "watch_us_total" in v[0]:
        e["watch_part"] = st.median(x["watch_us_total"] / (x["watch_us_total"] + x["run_us_total"]) for x in v)
    if engine == "dbsp":
        e["initial_view_matches"] = sorted({str(x.get("initial_view_matches")) for x in v})
        e["empty_step_us"] = st.median(x["empty_step_us"] for x in v)
    table.append(e)

# the checks of PLAN_U1: at one setting every way tells the same notices (DuckDB in part A ran fewer changes: own group)
checks = []
S = collections.defaultdict(dict)
for e in table:
    if not (e["part"] == "A" and e["engine"] == "duckdb"):
        S[e["part"], e["setting"]][e["engine"] + " " + e["way"]] = tuple(e["notices_sha"])
for k, v in sorted(S.items()):
    checks.append({"part": k[0], "setting": k[1], "ways": len(v), "same_notices": len(set(v.values())) == 1 and all(len(x) == 1 for x in v.values())})

T = {(e["part"], e["setting"], e["engine"], e["way"]): e for e in table}
W = lambda n: T["A", str(n), "sqlite", "watcher"]
Dold = lambda n: T["A", str(n), "dbsp", "dbsp, old and new rows"]
Dnew = lambda n: T["A", str(n), "dbsp", "dbsp, new rows"]
sizes = sorted(int(e["setting"]) for e in table if e["part"] == "C" and e["way"] == "watcher")
expect = {
    "1 all ways send the same notices": all(c["same_notices"] for c in checks),
    "2 D-old takes less time than W at every n": {n: Dold(n)["mean_us"] < W(n)["mean_us"] for n in (1, 10, 100, 1000)},
    "3 D-new adds at least ten times the memory of W at n=100": Dnew(100)["memory_mb"] >= 10 * W(100)["memory_mb"],
    "4 part B n=10: D takes at most a tenth of the time of WR": T["B", "10", "dbsp", "dbsp, new rows"]["mean_us"] <= T["B", "10", "sqlite", "reads, index"]["mean_us"] / 10,
    "5 at least half of the confirming runs find the preview unchanged": {f"{e['setting']} {e['engine']} {e['way']}": round(e["confirm_share_same"], 3) for e in table if "confirm_share_same" in e and e["way"].startswith("reads")},
    "6 W at the large table at most 1.25 times W at the small one": T["C", str(sizes[-1]), "sqlite", "watcher"]["mean_us"] / T["C", str(sizes[0]), "sqlite", "watcher"]["mean_us"],
}
rule = {"D-old more than twice as fast as W at n=100": W(100)["mean_us"] > 2 * Dold(100)["mean_us"], "D-new more than twice as fast as W at n=100": W(100)["mean_us"] > 2 * Dnew(100)["mean_us"]}
json.dump({"table": table, "checks": checks, "expectations": expect, "decision_rules": rule}, open(os.path.join(out, "result.json"), "w"), indent=1)

for e in table:
    print(f"{e['part']} {e['setting']:>8} {e['engine']:7s} {e['way']:24s} mean {e['mean_us']:10.1f} [{e['mean_us_lo']:10.1f} {e['mean_us_hi']:10.1f}] med {e['median_us']:10.1f} p95 {e['p95_us']:10.1f} open {e['open_ms']:8.0f} mem {e['memory_mb']:7.1f}"
          + (f" runs {e['confirm_runs']} same {e.get('confirm_share_same', 0):.2f}" if "confirm_runs" in e else "") + (f" watch {e['watch_part']:.3f}" if "watch_part" in e else "") + (f" init {e['initial_view_matches']} empty {e['empty_step_us']:.0f}" if e["engine"] == "dbsp" else ""))
print(json.dumps(checks)); print(json.dumps(expect, indent=1)); print(rule)
