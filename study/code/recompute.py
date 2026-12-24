"""recompute.py: the printed numbers of our experiments once more, from the raw rows of the runs, by a way of its own (nothing of the program that filled the
paper is used). Usage: python3 -B recompute.py RESULTS [OUT.json]    RESULTS holds CP5-S1 to CP5-S4, CP5-R1 and CP5-R3, as in the archive.

  CP5-S1  pairs_eclipse.csv.gz, pairs_mozilla.csv.gz   one row per bulk write, window and reading
  CP5-S2  proposals.csv                                counts of voted edits, grouped
  CP5-S3  result.json                                  every single replay of the cost experiment and of the service
  CP5-R1  result.json                                  every single replay with the strongest rival; counts per class, tests, comparisons
  CP5-R4  result.json                                  SQLite once more, every single replay, the rival also with combined indexes (takes the place of SQLite in CP5-R1)
  CP5-R3  moments_eclipse.csv.gz, moments_mozilla.csv.gz   one row per statement, random moment and wait
  CP5-S4  result.json                                  an earlier count of the classes, without selections through other tables; no number of our experiments

The numbers of stored() need the public files themselves (waiting times of 6.2 million pull requests, shares under these waiting times). They are read
from the result of the run; mode FULL of the notebook computes them again. The intervals of Table III are drawn again with another random generator.
"""
import collections, csv, glob, gzip, json, os, random, statistics as st, sys, time
SIGNALS = {"cond": ("change under the condition", ("false",)), "versions": ("versions of listed rows", ("missed", "false")), "ten": ("run again every 10 minutes", ("missed", "false")), "hour": ("run again every hour", ("missed", "false"))}


def res(folder):
    d = json.load(open(os.path.join(folder, "result.json"))); return d.get("result", d)


def interval(by_person, draws=2000, seed=11):
    """95 percent interval of a share in percent, from samples of whole persons; by_person: person -> [part, all]"""
    P, g, v = sorted(by_person), random.Random(seed), []
    for _ in range(draws):
        a = b = 0
        for _ in P: x, y = by_person[g.choice(P)]; a += x; b += y
        if b: v.append(100 * a / b)
    v.sort(); return v[int(0.025 * len(v))], v[int(0.975 * len(v))]


def trackers(folder):
    out = {}
    for k, name in (("ecl", "eclipse"), ("moz", "mozilla")):
        f = glob.glob(os.path.join(folder, "**", f"pairs_{name}.csv.gz"), recursive=True)
        if not f: continue
        n, bad = collections.Counter(), collections.Counter(); say = collections.defaultdict(lambda: [0, 0, 0, 0]); unseen = writes = 0; kinds, persons, day, who = collections.defaultdict(set), set(), set(), {}
        for r in csv.DictReader(gzip.open(f[0], "rt")):
            if r["variant"] != "main": continue
            g = (r["kind"], r["window"]); o = r["outdated"] == "1"; n[g] += 1; bad[g] += o; kinds[r["kind"]].add(r["write"]); persons.add(r["person"])
            if g == ("condition", "1 day"):
                writes += 1; unseen += int(r["unseen"]) > 0; day.add(r["person"])
                for c in r:
                    if c.startswith("said:"): v = say[c[5:]]; s = r[c] == "1"; v[0] += o; v[1] += o and not s; v[2] += not o; v[3] += (not o) and s
                for tag, (way, sides) in SIGNALS.items():
                    s = r["said:" + way] == "1"
                    for side in sides: q = who.setdefault((tag, side), {}).setdefault(r["person"], [0, 0]); q[0] += (o and not s) if side == "missed" else ((not o) and s); q[1] += o if side == "missed" else (not o)
        pc = lambda a, b: 100 * a / b if b else None
        for key, g in (("cond.1min", ("condition", "1 min")), ("cond.1d", ("condition", "1 day")), ("cond.7d", ("condition", "7 days")), ("list.1d", ("list", "1 day"))): out[f"{k}.{key}"] = pc(bad[g], n[g])
        m, f_ = (lambda w: pc(say[w][1], say[w][0])), (lambda w: pc(say[w][3], say[w][2]))
        out.update({f"{k}.rerun_unseen": pc(unseen, writes), f"{k}.versions.missed": m("versions of listed rows"), f"{k}.predicate.missed": m("change under the condition"), f"{k}.predicate.false": f_("change under the condition"), f"{k}.anywrite.false": f_("any write to the table"), f"{k}.hourly.missed": m("run again every hour")})
        d = ("condition", "1 day"); out.update({f"{k}.writes": len(kinds["condition"]) + len(kinds["list"]), f"{k}.persons": len(persons), f"{k}.cond": len(kinds["condition"]), f"{k}.list": len(kinds["list"]), f"{k}.1d.n": n[d], f"{k}.1d.outdated": bad[d], f"{k}.1d.valid": n[d] - bad[d], f"{k}.1d.persons": len(day)})
        for (tag, side), p in who.items():
            a, b = sum(x for x, _ in p.values()), sum(y for _, y in p.values())
            if 0 < a < b: lo, hi = interval(p); out.update({f"{k}.sig.{tag}.{side}": 100 * a / b, f"{k}.sig.{tag}.{side}.lo": lo, f"{k}.sig.{tag}.{side}.hi": hi})
        for w, v in say.items(): out[f"{k}.table.{w}.missed"], out[f"{k}.table.{w}.false"] = m(w), f_(w)
    return out


def voted(folder):
    f = glob.glob(os.path.join(folder, "**", "proposals.csv"), recursive=True)
    if not f: return {}
    dec = over = quarter = other = fail = found = appl = marked = after = q_other = own = q_own = last = 0
    for r in csv.DictReader(open(f[0])):
        r = {k: int(v) for k, v in r.items()}; c = r["count"]; s = r["status"]
        if s in (4, 6): fail += c; found += c * r["at_decision"]
        if s == 2: appl += c; marked += c * r["at_decision"]
        if s in (2, 3, 4, 6):                                     # applied, voted down, failed because of another change
            dec += c; other += c * r["by_other"]
            if r["overtaken"]:
                over += c; quarter += c * (r["left20"] >= 5); after += c * (r["votes_after"] > 0)
                if r["by_other"]: q_other += c * (r["left20"] >= 5)
                else: own += c; q_own += c * (r["left20"] >= 5); last += c * (r["left20"] == 0)
    v = res(folder)["meta"].get("votes_complete", True); d = {"mb.decided": dec, "mb.overtaken": over, "mb.overtaken_pct": 100 * over / dec, "mb.quarter_pct": 100 * quarter / over, "mb.by_other_pct": 100 * other / dec, "mb.failed": fail, "mb.applied": appl, "mb.found_pct": 100 * found / fail, "mb.marked_pct": 100 * marked / appl, "mb.other_share": 100 * other / over, "mb.quarter_other": 100 * q_other / other, "mb.quarter_own": 100 * q_own / own, "mb.last_own": 100 * last / own}
    return dict(d, **({"mb.voteafter_pct": 100 * after / over} if v else {}))


def cost(folder):
    d = res(folder); out = {}; c = d["cost"]
    for e in ("sqlite", "duckdb"):
        med = lambda m, n, b=1, k="watch_us": st.median(x[k] for x in c["runs"] if (x["engine"], x["mode"], x["previews"], x["batch"]) == (e, m, n, b))
        w = med("one query for all", 100); one = min(c[f"{e} rerun ms per preview, no index"], c[f"{e} rerun ms per preview, indexes"]); wr = med("writes only", 0, 1, "write_us")
        out.update({f"cost.{e}.watch100": w, f"cost.{e}.watch1": med("one query for all", 1), f"cost.{e}.watch1000": med("one query for all", 1000), f"cost.{e}.batch100": med("one query for all", 100, 10), f"cost.{e}.rerun100": min(med("run again", 100), med("run again, indexes", 100)), f"cost.{e}.breakeven": 100 * one * 1e3 / 10 / w, f"cost.{e}.write": wr, f"cost.{e}.log": med("log only", 0, 1, "write_us") - wr})
        out.update({f"cost.{e}.step1_ms": w / 1e3, f"cost.{e}.step10_ms": 10 * out[f"cost.{e}.batch100"] / 1e3, f"cost.{e}.step_ratio": 10 * out[f"cost.{e}.batch100"] / w, f"cost.{e}.rerun100_s": out[f"cost.{e}.rerun100"] / 1e6, f"cost.{e}.times": out[f"cost.{e}.rerun100"] / w, f"cost.{e}.watch100_ms": w / 1e3, f"cost.{e}.breakeven_sig2": 100 * one * 1e3 / 10 / w, f"cost.{e}.finger100_ms": med("fingerprint", 100) / 1e3, f"cost.{e}.all100_s": min(med(m, 100, 1, "watch_mean_us") for m in ("run again", "run again, indexes")) / 1e6})
    q = [x for x in d["service"]["runs"] if x["open"] == 100]; out["service.median_ms"], out["service.p95_ms"] = st.median(x["delay_median_ms"] for x in q), st.median(x["delay_p95_ms"] for x in q); return out


def again(folder):
    d = res(folder); q = d["reach"]; ud, n = q["update_delete"], q["update_delete_read"]; T = q["tests"]; yes = ("row", "first", "extreme", "lookup", "chain"); ex = [T[c] for c in yes if c in T]; own = sum(ud.get(c, 0) for c in yes[:4])
    out = {"reach.all": sum(ud.values()), "reach.statements": n, "reach.share": 100 * own / n, "reach.share_inner": 100 * (n - ud.get("reads", 0)) / n, "reach.inner": n - own - ud.get("reads", 0), "reach.row": ud["row"], "reach.ordered": own - ud["row"] - ud.get("lookup", 0), "reach.last": ud.get("reads", 0),
           "reach.tested": sum(x["with_pairs"] for x in ex), "reach.counter": sum(x["with_counterexample"] for x in ex), "reach.inner_tested": T["chain"]["with_pairs"], "reach.others_tested": T["reads"]["with_pairs"], "reach.others_counter": T["reads"]["with_counterexample"]}
    for key, end in (("exact.compared", " exact compared"), ("exact.reads", " reads compared"), ("exact.reads_careful", " reads too careful"), ("held", " reads holds")): out[key] = sum(v for e in d["exact"].values() for k, v in e.items() if k.endswith(end))
    out["exact.reads_careful_pct"] = 100 * out["exact.reads_careful"] / out.pop("held"); v = d["rival"]; out["rival.rows"] = v["rows"]; G = collections.defaultdict(list)
    for x in v["runs"]: G[x["engine"], x["previews"], x["way"]].append(x)
    for e in ("sqlite", "duckdb"):
        for m in (100, 1000):
            t = {w: st.median(x["watch_mean_us"] for x in G[e, m, w]) for w in ("watcher", "rival", "rival, indexes")}; w = t.pop("watcher"); best = min(t, key=t.get); x = G[e, m, best][0]; k = f"rival.{e}.{m}."
            out.update({k + "watch_us": w, k + "watch_ms": w / 1e3, k + "rerun_us": t[best], k + "rerun_ms": t[best] / 1e3, k + "factor": t[best] / w, k + "reruns": x["reruns"], k + "changes": x["transactions"], k + "notices": x["notices"], k + "changes_per_rerun": x["transactions"] / max(1, x["reruns"])})
    return out


def combined(folder):
    """the rival in SQLite with four choices of indexes, the fastest counts"""
    d, out, G = res(folder), {}, collections.defaultdict(list)
    for x in d["runs"]:
        if x["engine"] == "sqlite": G[x["previews"], x["way"]].append(x)
    for m in (100, 1000):
        mid = lambda way, key: st.median(x[key] for x in G[m, way]); ways = {w: mid(w, "watch_mean_us") for n, w in G if n == m}; w = ways.pop("watcher"); best = min(ways, key=ways.get); x = G[m, best][0]; k = f"rival.sqlite.{m}."
        out.update({k + "watch_us": w, k + "watch_ms": w / 1e3, k + "rerun_us": ways[best], k + "rerun_ms": ways[best] / 1e3, k + "factor": ways[best] / w, k + "reruns": x["reruns"], k + "changes": x["transactions"], k + "notices": x["notices"], k + "changes_per_rerun": x["transactions"] / max(1, x["reruns"]),
                    k + "indexes": x["indexes"], k + "types": d["types"][str(m)], k + "index_write_us": mid(best, "write_mean_us") - mid("watcher", "write_mean_us")})
    return out


def moments(folder):
    out = {}; T = res(folder)
    for k, name in (("ecl", "eclipse"), ("moz", "mozilla")):
        f = glob.glob(os.path.join(folder, "**", f"moments_{name}.csv.gz"), recursive=True)
        if not f: continue
        S, P, near = {"1 day": {}, "7 days": {}}, {}, {}
        for r in csv.DictReader(gzip.open(f[0], "rt")):
            if r["reading"] == "near" and r["window"] == "1 day": near.setdefault(r["write"], []).append(r["outdated"] == "1")
            if r["reading"] == "any time" and r["window"] in S: S[r["window"]].setdefault(r["write"], []).append(r["outdated"] == "1"); P[r["write"]] = r["person"]
        out[f"{k}.random.statements"] = len(P); out[f"{k}.near.1d"] = 100 * sum(sum(v) / len(v) for v in near.values()) / len(near)
        for w, key in (("1 day", "1d"), ("7 days", "7d")):
            who = {}
            for j, v in S[w].items(): q = who.setdefault(P[j], [0, 0]); q[0] += sum(v) / len(v); q[1] += 1
            lo, hi = interval(who); out.update({f"{k}.random.{key}": 100 * sum(x for x, _ in who.values()) / len(P), f"{k}.random.{key}.lo": lo, f"{k}.random.{key}.hi": hi})
        for w, key in (("agent plan", "plan"), ("agent pull request", "pr")):      # 99 waits for every moment: only the sums are stored
            x = T[name]["tables"]["any time|" + w]; out.update({f"{k}.random.{key}{b}": 100 * x[a] for a, b in (("outdated", ""), ("lo", ".lo"), ("hi", ".hi"))})
    return out


def stored(folder):
    """Numbers that need the public files: from the results of the runs."""
    has = lambda n: os.path.isdir(os.path.join(folder, n)); out = {}; month = lambda x: time.strftime("%B %Y", time.strptime(x[:10], "%Y-%m-%d"))
    if has("CP5-S1"):
        d = res(os.path.join(folder, "CP5-S1")); a, t = d["windows"].get("aidev"), d["windows"]["tracelab"]["tools"]["ExitPlanMode"]; out.update({"trace.n": t["n"], "trace.median": t["p50"], "trace.p95min": t["p95"] / 60})
        if a: q = a["merge"]; out.update({"aidev.n": q["n"], "aidev.median_min": q["p50"] / 60, "aidev.p90_h": q["p90"] / 3600, "aidev.p99_d": q["p99"] / 86400})
        for k, name in (("ecl", "eclipse"), ("moz", "mozilla")):
            if name in d: m, i = d[name]["tables"]["main"], d[name]["input"]; out[f"{k}.cond_terms"] = d[name]["writes"]["condition"]["conditions_median"]; out[f"{k}.changes_per_day"] = 86400 * i["transactions"] / (i["last"] - i["first"]); out.update({f"{k}.cond.{s}": 100 * m["condition|" + w]["outdated"] for s, w in (("plan", "agent plan"), ("pr", "agent pull request")) if "condition|" + w in m})
    if has("CP5-S2"): m = res(os.path.join(folder, "CP5-S2"))["meta"]; out.update({"mb.from": month(m["opened_from"]), "mb.until": month(m["decided_before"])}) if "opened_from" in m else None
    if has("CP5-S3"):
        d = res(os.path.join(folder, "CP5-S3")); h = {k: v for k, v in d["held"].items() if isinstance(v, dict)}; c = [v for k, v in h.items() if "|check|" in k]; out.update({"engine.sqlite": d["cost"]["sqlite"], "engine.duckdb": d["cost"]["duckdb"]})
        out.update({"held.cases": len(h), "held.check_cases": len(c), "held.check_right": sum((v["yes"] == "commits") == v["preview_still_right"] for v in c), "held.sqlite_blocked": sum(v["other"].startswith("refused") for k, v in h.items() if k.startswith("sqlite|write|"))})
        m = json.load(open(os.path.join(folder, "CP5-S3", "result.json"))).get("machine") or (json.load(open(os.path.join(folder, "CP5-S3", "machine.json"))) if os.path.exists(os.path.join(folder, "CP5-S3", "machine.json")) else {}); out.update({"machine." + k: m[j] for k, j in (("cpu", "cpu"), ("threads", "threads"), ("ram", "ram_GB")) if j in m})
    return out


def tables(folder):
    """The cells of Tables III and V as printed, without the intervals (their ends are numbers of their own): key -> text"""
    out = {}; t = trackers(os.path.join(folder, "CP5-S1")); q = res(os.path.join(folder, "CP5-R1"))["reach"]
    for i, w in enumerate(("ours", "any write to the table", "change under the condition", "versions of listed rows", "run again every 10 minutes", "run again every hour", None), 1):
        for k in ("ecl", "moz"):
            for side in ("missed", "false"): out[f"results/signals.csv#row {i}, {k}_{side}"] = f"{(100 if side == 'missed' else 0) if w is None else t[f'{k}.table.{w}.{side}']:.0f}"
    for i, c in enumerate((("row",), ("first",), ("extreme",), ("lookup", "chain"), ("reads",)), 1): n = sum(q["update_delete"].get(x, 0) for x in c); out[f"results/reach.csv#row {i}, number"] = str(n); out[f"results/reach.csv#row {i}, share"] = f"{100 * n / q['update_delete_read']:.1f}"
    return out


def main(folder):
    out = stored(folder)
    for name, f in (("CP5-S1", trackers), ("CP5-S2", voted), ("CP5-S3", cost), ("CP5-R1", again), ("CP5-R4", combined), ("CP5-R3", moments)):
        if os.path.isdir(os.path.join(folder, name)): out.update(f(os.path.join(folder, name)))
    return out


if __name__ == "__main__":
    o = main(sys.argv[1]); json.dump(o, open(sys.argv[2], "w"), indent=1) if len(sys.argv) > 2 else print(json.dumps(o, indent=1))
