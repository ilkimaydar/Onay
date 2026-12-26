"""evaluate.py: reads result.json and prints the numbers of the plan, the verdict on every expectation, and the values for the paragraph and the table (PLAN.md, sections 4 and 5). Runs without a server.

Usage: python3 -B evaluate.py RESULT.json [OUT.json]
"""
import collections
import json
import statistics as st
import sys

med = st.median
PAPER = {"write": 35, "log": 45, "watcher": 113, "rival": 119, "all": 16.1, "polling": 14, "polling_upkeep": 260, "notice": (7.8, 14.5)}      # SQLite in the manuscript (run CP5-R5 and CP5-S3): microseconds, milliseconds, changes per second
WHAT = {"plain log": "wal_level = replica", "plain log, a second server": "a server equal to the first one", "log for logical decoding": "wal_level = logical, nobody reads", "with a reader": "the same, a watcher with 100 previews reads", "with old rows": "logical, REPLICA IDENTITY FULL", "with old rows and a reader": "the same, a watcher with 100 totals reads",
        "triggers": "plain log, triggers of the paper", "triggers, old rows": "plain log, triggers with old rows", "one combined index": "logical, one index for the previews", "one for each type": "logical, an index for each type of statement", "one on each column": "logical, nine indexes of one column"}


def fmt(xs, d=1): return f"{med(xs):,.{d}f} [{min(xs):,.{d}f}, {max(xs):,.{d}f}]"


def by(runs, *keys):
    g = collections.defaultdict(dict)
    for x in runs: g[tuple(x[k] for k in keys)][x["rep"]] = x
    return g


def exactness(P, say):
    """all comparisons of the answers; returns (comparisons, wrong ones, classes with too little)"""
    n = wrong = 0; thin = []; T = {}
    parts = [("small tables", P.get("exact"))] + [(k, v) for k, v in (P.get("trackers") or {}).items()]
    for name, x in parts:
        if not x: continue
        t = x["tally"]; wrong += t.get("WRONG", 0) + t.get("other listing than the server's", 0); g = collections.defaultdict(dict)
        for k, v in t.items():
            if k.count("|") == 2: who, cls, what = k.split("|"); g[who, cls][what] = v
        say(f"\n{name}: " + ", ".join(f"{k} {v:,}" for k, v in t.items() if "|" not in k))
        for (who, cls), v in sorted(g.items()):
            n += v["compared"]; say(f"  {who:8s}{cls:12s} compared {v['compared']:8,}  outdated {v.get('outdated', 0):7,}  answer changed {v.get('changes of the answer', 0):6,}" + (f"  asked for a run {v['asks for a run']:,} of {v.get('holds', 0):,}" if "asks for a run" in v else ""))
            if name == "small tables" and (v["compared"] < 1000 or v.get("changes of the answer", 0) < 50): thin.append(f"{who} {cls}")
        T[name] = {f"{a}|{b}": v for (a, b), v in g.items()}
    for x in (P.get("writer") or {}).get("runs", []):
        if "wrong" in x.get("reader", {}): n += x["reader"]["compared"]; wrong += x["reader"]["wrong"]
    for x in (P.get("delay") or {}).get("runs", []):
        if x["wrong"] is not None: n += min(100, x["previews"]); wrong += x["wrong"]
    if P.get("load"): x = P["load"]; n += x["compared in the end"]; wrong += x["wrong answers in the end"] + x["wrong lists of changed rows in the end"]
    if P.get("after"): wrong += len(P["after"]["different_notices"])
    return n, wrong, thin, T


def writer(P, say, N):
    g = by(P["runs"], "way"); reps = P["repetitions"]; say(f"\nThe writer: one change in one transaction, {P['fast']:,} changes without waiting for the disk, {reps} repetitions. Microseconds for a write, median of the repetitions [lowest, highest]")
    say(f"  {'way':28s}{'write':>24s}{'more than plain log (?: not clear)':>26s}{'percent':>9s}{'processor of the server':>26s}{'bytes of log':>14s}{'waiting for the disk':>27s}")
    if not g[("plain log",)]: say("  the plain log was not measured, so there is nothing to compare with"); return
    for w in WHAT:
        x = g[(w,)]; ref = g[("plain log",)]; x = {r: x[r] for r in x if r in ref}
        if not x: say(f"  {w:28s} not measured"); continue
        off = [x[r]["off"]["mean_us"] for r in x]; d = [x[r]["off"]["mean_us"] - ref[r]["off"]["mean_us"] for r in x]; c = [x[r]["off"]["cpu_us"] for r in x]; b = [x[r]["log"].get("record_bytes", x[r]["log"].get("bytes", 0)) for r in x if "log" in x[r]]
        pages = [x[r]["log"].get("page_bytes", 0) for r in x if "log" in x[r]]; on = [x[r]["on"]["mean_us"] for r in x if "on" in x[r]]; N["writer." + w] = {"write": med(off), "more": med(d), "more_lo": min(d), "more_hi": max(d), "clear": min(d) > 0 or max(d) < 0, "percent": 100 * med(d) / med([ref[r]["off"]["mean_us"] for r in ref]), "cpu": med(c), "bytes": med(b) if b else None, "page_bytes": med(pages) if pages else None, "on": med(on) if on else None}
        say(f"  {w:28s}{fmt(off):>24s}{fmt(d) + ('' if min(d) > 0 or max(d) < 0 else ' ?') if w != 'plain log' else '':>26s}{N['writer.' + w]['percent']:>8.1f}%{fmt(c):>26s}{med(b) if b else 0:>14,.0f}{fmt(on, 0) if on else '':>27s}")
    a, b = g[("log for logical decoding",)], g[("with old rows",)]; d = [b[r]["off"]["mean_us"] - a[r]["off"]["mean_us"] for r in a if r in b]
    if d: N["writer.old rows over the log"] = {"more": med(d), "more_lo": min(d), "more_hi": max(d), "clear": min(d) > 0 or max(d) < 0, "percent": 100 * med(d) / N["writer.log for logical decoding"]["write"]}
    r = [x["reader"] for x in P["runs"] if x["way"] == "with a reader"]
    if r: say(f"  the reader: {med([x['watcher_cpu_ns'] / 1e3 / x['transactions'] for x in r]):.1f} microseconds of processor time for a change in the watcher, {med([x['sender_cpu_ns'] / 1e3 / x['transactions'] for x in r]):.1f} in the sender, {med([x['transactions'] / x['looks'] for x in r]):.0f} changes at each look")


def crossing(points, target):
    """the number of changes at one look for which the look costs as much as target; straight lines between the measured points; None: above the last one"""
    points = sorted(points)
    if target <= points[0][1]: return points[0][0] * target / points[0][1]
    for (a, x), (b, y) in zip(points, points[1:]):
        if x <= target <= y: return a + (b - a) * (target - x) / (y - x) if y > x else a
    return None


def after(P, say, N):
    g = by(P["runs"], "previews", "way"); say(f"\nAfter the commit, {P['repetitions']} repetitions. Microseconds for one look at the log or one run of all previews, median of the repetitions [lowest, highest]")
    say(f"  {'open':>6s} {'way':30s}{'time':>30s}{'processor, everyone':>30s}{'here':>9s}{'sender':>9s}{'server':>10s}{'changes':>9s}{'runs':>6s}")
    for (n, w), v in sorted(g.items()):
        per = lambda k: [x[k] * x["changes"] / x["looks"] for x in v.values()]; t, c = [x["look_us"] for x in v.values()], per("cpu_us"); x = next(iter(v.values())); N[f"after.{n}.{w}"] = {"time": med(t), "cpu": med(c), "time_change": med([y["mean_us"] for y in v.values()]), "cpu_change": med([y["cpu_us"] for y in v.values()]), "changes_a_look": x["changes"] / x["looks"], "reruns": x["reruns"], "changes": x["changes"]}
        say(f"  {n:6d} {w:30s}{fmt(t, 0):>30s}{fmt(c, 0):>30s}{med(per('cpu_here_us')):>9.0f}{med(per('cpu_sender_us')):>9.0f}{med(per('cpu_server_us')):>10.0f}{x['changes']:>9,}{x['reruns']:>6d}")
    for n in sorted({k[0] for k in g}):
        best = lambda pre, k: min((w for m, w in g if m == n and w.startswith(pre)), key=lambda w: N[f"after.{n}.{w}"][k]); W = N.get(f"after.{n}.watcher")
        if W is None or not all(any(m == n and w.startswith(p) for m, w in g) for p in ("touched", "all")): say(f"  {n} open previews: watcher or rivals not measured"); continue
        for k in ("cpu", "time"):
            r, a = best("touched", k), best("all", k); N[f"rival.{n}.{k}"] = {"way": r, "factor": N[f"after.{n}.{r}"][k] / W[k]}; N[f"polling.{n}.{k}"] = {"way": a, "one_run_us": N[f"after.{n}.{a}"][k], "changes_per_second": N[f"after.{n}.{a}"][k] / 10 / W[k]}
            say(f"  {n} open previews, {'processor time' if k == 'cpu' else 'time'}: strongest rival ({r}) {N[f'rival.{n}.{k}']['factor']:.2f} times the watcher; a run of all previews every ten seconds ({a}) costs less from {N[f'polling.{n}.{k}']['changes_per_second']:.1f} changes per second")


def upkeep(N, say):
    """100 previews: the log on the side of the watcher and the indexes on the side of the runs of all previews, in processor time of the server"""
    need = ["writer." + w for w in ("plain log", "log for logical decoding", "one combined index", "one for each type")] + ["after.100." + w for w in ("watcher", "watcher, every 10", "watcher, every 100", "watcher, every 1000", "all, none", "all, one", "all in one statement, one", "all, types", "all in one statement, types")]
    if any(k not in N for k in need): say("  the upkeep: not everything that it needs was measured"); return
    c = lambda w: N["writer." + w]["cpu"]; W = N["after.100.watcher"]["cpu"] + c("log for logical decoding") - c("plain log"); out = {}
    for name, ways, w in (("no index", ("all, none",), "log for logical decoding"), ("one combined index", ("all, one", "all in one statement, one"), "one combined index"), ("one for each type", ("all, types", "all in one statement, types"), "one for each type")):
        a = min(N["after.100." + x]["cpu"] for x in ways); d = W - (c(w) - c("log for logical decoding")); out[name] = a / 10 / d if d > 0 else None
    real = {k: v for k, v in out.items() if v is not None}; k = min(real, key=real.get) if real else None; N["polling.100.upkeep"] = {"by_index": out, "way": k, "changes_per_second": real.get(k)}
    say(f"  with the upkeep of the log and of the indexes: " + ", ".join(f"{k}: " + ("never" if v is None else f"from {v:,.1f} changes per second") for k, v in out.items()))
    best = N["after.100." + N["polling.100.cpu"]["way"]]["cpu"]; pts = [(1, N["after.100.watcher"]["cpu"])] + [(b, N[f"after.100.watcher, every {b}"]["cpu"]) for b in (10, 100, 1000)]; b = crossing(pts, best); N["polling.100.same_interval"] = {"changes_per_second": b / 10 if b else None, "points": pts}
    say(f"  if the watcher also looks only every ten seconds: runs of all previews cost less " + (f"from {b / 10:.1f} changes per second" if b else f"only above {pts[-1][0] / 10:.0f} changes per second"))


def delays(P, say, N):
    g = by(P["runs"], "previews", "rate"); say(f"\nThe notice, {P['repetitions']} repetitions, two writers. Milliseconds, median of the repetitions [lowest, highest]")
    for (n, r), v in sorted(g.items()):
        f = lambda k, q: [x[k][q] for x in v.values()]; N[f"notice.{n}.{r}"] = {"median": med(f("notice_after_commit_ms", "median")), "p95": med(f("notice_after_commit_ms", "p95")), "answer_median": med(f("notice_after_answer_ms", "median")), "answer_p95": med(f("notice_after_answer_ms", "p95")), "commit": med(f("commit_takes_ms", "median")), "notices": sum(x["notices"] for x in v.values())}
        say(f"  {n:5d} previews, {r:4d} changes a second: after the time stamp of the commit half {fmt(f('notice_after_commit_ms', 'median'), 2)}, 95 percent {fmt(f('notice_after_commit_ms', 'p95'), 2)}; after the answer to the writer half {fmt(f('notice_after_answer_ms', 'median'), 2)}, 95 percent {fmt(f('notice_after_answer_ms', 'p95'), 2)}; the commit itself takes {fmt(f('commit_takes_ms', 'median'), 2)}; {N[f'notice.{n}.{r}']['notices']} notices")


def expectations(res, N, n, wrong, thin):
    P = res["parts"]; g = lambda k: N.get(k); out = []; add = lambda no, text, value, held: out.append({"no": no, "expected": text, "found": value, "held": held})
    add(1, "no wrong answer in any comparison; every class on the small tables at least 1,000 times compared and 50 times with a changed answer", f"{wrong} wrong in {n:,} comparisons" + (f"; too little: {', '.join(thin)}" if thin else ""), None if not P.get("exact") else wrong == 0 and not thin)
    w = lambda k: g("writer." + k)
    a, b, c, e, d = w("log for logical decoding"), w("with a reader"), w("triggers"), w("plain log, a second server"), w("old rows over the log"); lack = lambda no: add(no, "cost for a writer", "not measured", None)
    add(2, "the log for logical decoding adds less than 10 percent to a write", f"{a['more']:.1f} microseconds, {a['percent']:.1f} percent; two equal servers differ by {e['more']:.1f} [{e['more_lo']:.1f}, {e['more_hi']:.1f}]", a["percent"] < 10) if a and e else lack(2)
    add(3, "with a reader attached a write takes less than 15 percent longer than with the plain log", f"{b['more']:.1f} microseconds, {b['percent']:.1f} percent", b["percent"] < 15) if b else lack(3)
    add(4, "the triggers of the paper add at least five times as much as the log", f"{c['more']:.1f} against {a['more']:.1f} microseconds", c["more"] >= 5 * max(a["more"], 0) and c["percent"] > 10) if a and c else lack(4)
    add(8, "old rows in the log add less than 10 percent to a write with the log", f"{d['more']:.1f} microseconds, {d['percent']:.1f} percent", d["percent"] < 10) if d else lack(8)
    x = g("notice.100.50"); add(5, "half of the notices within 10 milliseconds of the commit, 95 percent within 50 (100 previews, 50 changes a second)", f"{x['median']:.1f} and {x['p95']:.1f} milliseconds" if x else "not measured", x["median"] <= 10 and x["p95"] <= 50 if x else None)
    x = g("rival.100.cpu"); add(6, "with 100 previews the strongest rival needs 0.8 to 1.25 times the processor time of the watcher", f"{x['factor']:.2f} ({x['way']})" if x else "not measured", 0.8 <= x["factor"] <= 1.25 if x else None)
    x = g("polling.100.cpu"); add(7, "a run of all 100 previews every ten seconds costs less than the watcher from some number between 1 and 30 changes per second", f"{x['changes_per_second']:.1f} ({x['way']})" if x else "not measured", 1 <= x["changes_per_second"] <= 30 if x else None)
    x = P.get("load"); add(9, "previews taken under load: at least one stood behind the log, and no answer is wrong", f"{x['previews that needed the numbers of transactions']:,} of {x['previews taken']:,}, {x['wrong answers in the end'] + x['wrong lists of changed rows in the end']} wrong" if x else "not measured", x["previews that needed the numbers of transactions"] > 0 and x["wrong answers in the end"] + x["wrong lists of changed rows in the end"] == 0 if x else None)
    return sorted(out, key=lambda x: x["no"])


def show(res, say=print, out=None):
    P, N = res["parts"], {}; say("=" * 20, "EVALUATION", "of a REHEARSAL, no number is a result" if res.get("rehearsal") else "", "=" * 20); n, wrong, thin, classes = exactness(P, say)
    if P.get("writer"): writer(P["writer"], say, N)
    if P.get("after"): after(P["after"], say, N); upkeep(N, say) if P.get("writer") else None
    if P.get("delay"): delays(P["delay"], say, N)
    if P.get("load"): say("\nPreviews under load: " + ", ".join(f"{k} {v:,}" for k, v in P["load"].items())); x = P["load"]; N["load"] = x
    E = expectations(res, N, n, wrong, thin); say("\nExpectations")
    for e in E: say(f"  {e['no']}. {'HELD    ' if e['held'] else 'not measured' if e['held'] is None else 'NOT HELD'} {e['expected']}: {e['found']}")
    few = [k for k in ("writer", "after", "delay") if P.get(k) and P[k]["repetitions"] < 5]; say("\nrepetitions:", {k: P[k]["repetitions"] for k in ("writer", "after", "delay") if P.get(k)}, "| fewer than five, not to be printed:", few or "none", "| errors:", list(res.get("errors", {})) or "none"); say("ANSWERS:", "FAIL, nothing is printed before the cause is found" if wrong else "PASS" if n else "not compared")
    reads = lambda what: sum(v.get(what, 0) for t in classes.values() for k, v in t.items() if k.endswith("|reads"))      # statements that the log cannot decide: a row that they read has changed, one run decides
    if out: json.dump({"numbers": N, "expectations": E, "comparisons": n, "decided": n - reads("compared"), "reads": {k: reads(v) for k, v in (("compared", "compared"), ("valid", "holds"), ("needless", "asks for a run"))}, "wrong": wrong, "classes": classes, "paper_sqlite": PAPER}, open(out, "w"), indent=1)
    return wrong == 0


if __name__ == "__main__":
    r = json.load(open(sys.argv[1])); sys.exit(0 if show(r.get("result", r), out=sys.argv[2] if len(sys.argv) > 2 else None) else 1)
