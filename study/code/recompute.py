"""recompute.py: the printed numbers of our experiments once more, from the raw rows of the runs, by a way of its own (nothing of the program that filled the
paper is used). Usage: python3 -B recompute.py RESULTS [OUT.json]    RESULTS holds CP5-S1 to CP5-S4, as in the archive.

  CP5-S1  pairs_eclipse.csv.gz, pairs_mozilla.csv.gz   one row per bulk write, window and reading
  CP5-S2  proposals.csv                                counts of voted edits, grouped
  CP5-S3  result.json                                  every single replay of the cost experiment and of the service
  CP5-S4  result.json                                  counts per class, tests, comparisons
"""
import collections, csv, glob, gzip, json, os, statistics as st, sys


def res(folder):
    d = json.load(open(os.path.join(folder, "result.json"))); return d.get("result", d)


def trackers(folder):
    out = {}
    for k, name in (("ecl", "eclipse"), ("moz", "mozilla")):
        f = glob.glob(os.path.join(folder, "**", f"pairs_{name}.csv.gz"), recursive=True)
        if not f: continue
        n, bad = collections.Counter(), collections.Counter(); say = collections.defaultdict(lambda: [0, 0, 0, 0]); unseen = writes = 0
        for r in csv.DictReader(gzip.open(f[0], "rt")):
            if r["variant"] != "main": continue
            g = (r["kind"], r["window"]); o = r["outdated"] == "1"; n[g] += 1; bad[g] += o
            if g == ("condition", "1 day"):
                writes += 1; unseen += int(r["unseen"]) > 0
                for c in r:
                    if c.startswith("said:"): v = say[c[5:]]; s = r[c] == "1"; v[0] += o; v[1] += o and not s; v[2] += not o; v[3] += (not o) and s
        pc = lambda a, b: 100 * a / b if b else None
        for key, g in (("cond.1min", ("condition", "1 min")), ("cond.1d", ("condition", "1 day")), ("cond.7d", ("condition", "7 days")), ("list.1d", ("list", "1 day"))): out[f"{k}.{key}"] = pc(bad[g], n[g])
        m, f_ = (lambda w: pc(say[w][1], say[w][0])), (lambda w: pc(say[w][3], say[w][2]))
        out.update({f"{k}.rerun_unseen": pc(unseen, writes), f"{k}.versions.missed": m("versions of listed rows"), f"{k}.predicate.missed": m("change under the condition"), f"{k}.predicate.false": f_("change under the condition"), f"{k}.anywrite.false": f_("any write to the table"), f"{k}.hourly.missed": m("run again every hour")})
        for w, v in say.items(): out[f"{k}.table.{w}.missed"], out[f"{k}.table.{w}.false"] = m(w), f_(w)
    return out


def voted(folder):
    f = glob.glob(os.path.join(folder, "**", "proposals.csv"), recursive=True)
    if not f: return {}
    dec = over = quarter = other = fail = found = appl = marked = after = 0
    for r in csv.DictReader(open(f[0])):
        r = {k: int(v) for k, v in r.items()}; c = r["count"]; s = r["status"]
        if s in (4, 6): fail += c; found += c * r["at_decision"]
        if s == 2: appl += c; marked += c * r["at_decision"]
        if s in (2, 3, 4, 6):                                     # applied, voted down, failed because of another change
            dec += c; other += c * r["by_other"]
            if r["overtaken"]: over += c; quarter += c * (r["left20"] >= 5); after += c * (r["votes_after"] > 0)
    v = res(folder)["meta"].get("votes_complete", True); d = {"mb.decided": dec, "mb.overtaken": over, "mb.overtaken_pct": 100 * over / dec, "mb.quarter_pct": 100 * quarter / over, "mb.by_other_pct": 100 * other / dec, "mb.failed": fail, "mb.applied": appl, "mb.found_pct": 100 * found / fail, "mb.marked_pct": 100 * marked / appl}
    return dict(d, **({"mb.voteafter_pct": 100 * after / over} if v else {}))


def cost(folder):
    d = res(folder); out = {}; c = d["cost"]
    for e in ("sqlite", "duckdb"):
        med = lambda m, n, b=1, k="watch_us": st.median(x[k] for x in c["runs"] if (x["engine"], x["mode"], x["previews"], x["batch"]) == (e, m, n, b))
        w = med("one query for all", 100); one = min(c[f"{e} rerun ms per preview, no index"], c[f"{e} rerun ms per preview, indexes"]); wr = med("writes only", 0, 1, "write_us")
        out.update({f"cost.{e}.watch100": w, f"cost.{e}.watch1": med("one query for all", 1), f"cost.{e}.watch1000": med("one query for all", 1000), f"cost.{e}.batch100": med("one query for all", 100, 10), f"cost.{e}.rerun100": min(med("run again", 100), med("run again, indexes", 100)), f"cost.{e}.breakeven": 100 * one * 1e3 / 10 / w, f"cost.{e}.write": wr, f"cost.{e}.log": med("log only", 0, 1, "write_us") - wr})
    q = [x for x in d["service"]["runs"] if x["open"] == 100]; out["service.median_ms"], out["service.p95_ms"] = st.median(x["delay_median_ms"] for x in q), st.median(x["delay_p95_ms"] for x in q); return out


def reach(folder):
    d = res(folder); q = d["reach"]; ud, n = q["update_delete"], q["update_delete_read"]; T = q["tests"]; ex = [T[c] for c in ("row", "first", "extreme", "lookup") if c in T]
    out = {"reach.statements": n, "reach.share": 100 * sum(ud.get(c, 0) for c in ("row", "first", "extreme", "lookup")) / n, "reach.tested": sum(x["with_pairs"] for x in ex), "reach.counter": sum(x["with_counterexample"] for x in ex), "reach.others_tested": T["reads"]["with_pairs"], "reach.others_counter": T["reads"]["with_counterexample"]}
    out["exact.compared"] = sum(v for e in ("exact_sqlite", "exact_duckdb") for k, v in d[e].items() if k.endswith(" compared")); return out


def main(folder):
    out = {}
    for name, f in (("CP5-S1", trackers), ("CP5-S2", voted), ("CP5-S3", cost), ("CP5-S4", reach)):
        if os.path.isdir(os.path.join(folder, name)): out.update(f(os.path.join(folder, name)))
    return out


if __name__ == "__main__":
    o = main(sys.argv[1]); json.dump(o, open(sys.argv[2], "w"), indent=1) if len(sys.argv) > 2 else print(json.dumps(o, indent=1))
