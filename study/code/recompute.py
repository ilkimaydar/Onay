"""recompute.py: the printed numbers of our experiments once more, from the raw rows of the runs, by a way of its own (nothing of the program that filled the
paper is used). Usage: python3 -B recompute.py RESULTS [OUT.json]    RESULTS holds CP5-S1 to CP5-S4, CP5-R1 and CP5-R3 to CP5-R5, as in the archive.

  CP5-S1  pairs_eclipse.csv.gz, pairs_mozilla.csv.gz   one row per bulk write, window and reading
  CP5-S2  proposals.csv                                counts of voted edits, grouped
  CP5-S3  result.json                                  every single replay of the cost experiment and of the service
  CP5-R1  result.json                                  every single replay with the strongest rival; counts per class, tests, comparisons
  CP5-R4  result.json                                  SQLite once more, every single replay, the rival also with combined indexes (takes the place of SQLite in CP5-R1)
  CP5-R5  result.json                                  all times of the section on cost in one run, every single repetition (takes the place of the times of CP5-S3, CP5-R1 and CP5-R4)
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
        n, bad = collections.Counter(), collections.Counter(); say = collections.defaultdict(lambda: [0, 0, 0, 0]); unseen = writes = early = back = 0; ones, left = {}, []; kinds, persons, day, who = collections.defaultdict(set), set(), set(), {}
        for r in csv.DictReader(gzip.open(f[0], "rt")):
            if r["variant"] != "main": continue
            g = (r["kind"], r["window"]); o = r["outdated"] == "1"; n[g] += 1; bad[g] += o; kinds[r["kind"]].add(r["write"]); persons.add(r["person"])
            if g == ("condition", "1 day"):
                writes += 1; unseen += int(r["unseen"]) > 0; day.add(r["person"])
                notice = r["when:ours"]; early += o and int(r["seconds"]) - int(notice) >= int(r["seconds"]) / 4; back += bool(notice) and not o; left += [1 - int(notice) / int(r["seconds"])] if o else []      # counted afterwards: a quarter of the wait was left at the first notice; a notice came and was withdrawn
                q = ones.setdefault(r["person"], [0, 0]); q[0] += o; q[1] += 1
                for c in r:
                    if c.startswith("said:"): v = say[c[5:]]; s = r[c] == "1"; v[0] += o; v[1] += o and not s; v[2] += not o; v[3] += (not o) and s
                for tag, (way, sides) in SIGNALS.items():
                    s = r["said:" + way] == "1"
                    for side in sides: q = who.setdefault((tag, side), {}).setdefault(r["person"], [0, 0]); q[0] += (o and not s) if side == "missed" else ((not o) and s); q[1] += o if side == "missed" else (not o)
        pc = lambda a, b: 100 * a / b if b else None
        for key, g in (("cond.1min", ("condition", "1 min")), ("cond.1d", ("condition", "1 day")), ("cond.7d", ("condition", "7 days")), ("list.1d", ("list", "1 day"))): out[f"{k}.{key}"] = pc(bad[g], n[g])
        m, f_ = (lambda w: pc(say[w][1], say[w][0])), (lambda w: pc(say[w][3], say[w][2]))
        out.update({f"{k}.rerun_unseen": pc(unseen, writes), f"{k}.versions.missed": m("versions of listed rows"), f"{k}.predicate.missed": m("change under the condition"), f"{k}.predicate.false": f_("change under the condition"), f"{k}.anywrite.false": f_("any write to the table"), f"{k}.hourly.missed": m("run again every hour")})
        d = ("condition", "1 day"); out.update({f"{k}.writes": len(kinds["condition"]) + len(kinds["list"]), f"{k}.persons": len(persons), f"{k}.cond": len(kinds["condition"]), f"{k}.list": len(kinds["list"]), f"{k}.1d.n": n[d], f"{k}.1d.outdated": bad[d], f"{k}.1d.valid": n[d] - bad[d], f"{k}.1d.zero_bound": 100 * (1 - 0.05 ** (1 / bad[d])) if bad[d] else None, f"{k}.1d.persons": len(day), f"{k}.1d.quarter_left": early, f"{k}.1d.withdrawn": back, f"{k}.1d.list_n": n["list", "1 day"], f"{k}.1d.left_pct": 100 * st.median(left) if left else None}); out[f"{k}.cond.1d.lo"], out[f"{k}.cond.1d.hi"] = interval(ones)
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
    v = res(folder)["meta"].get("votes_complete", True); d = {"mb.decided": dec, "mb.overtaken": over, "mb.overtaken_pct": 100 * over / dec, "mb.quarter_pct": 100 * quarter / over, "mb.by_other_pct": 100 * other / dec, "mb.failed": fail, "mb.applied": appl, "mb.found_pct": 100 * found / fail, "mb.overtaken_other": over - own, "mb.overtaken_own": own, "mb.marked_pct": 100 * marked / appl, "mb.other_share": 100 * other / over, "mb.quarter_other": 100 * q_other / other, "mb.quarter_own": 100 * q_own / own, "mb.last_own": 100 * last / own}
    return dict(d, **({"mb.voteafter_pct": 100 * after / over} if v else {}))


def cost(folder):
    d = res(folder); out = {}; c = d["cost"]
    for e in ("sqlite", "duckdb"):
        med = lambda m, n, b=1, k="watch_us": st.median(x[k] for x in c["runs"] if (x["engine"], x["mode"], x["previews"], x["batch"]) == (e, m, n, b))
        w = med("one query for all", 100); one = min(c[f"{e} rerun ms per preview, no index"], c[f"{e} rerun ms per preview, indexes"]); wr = med("writes only", 0, 1, "write_us")
        out.update({f"cost.{e}.watch100": w, f"cost.{e}.watch1": med("one query for all", 1), f"cost.{e}.watch1000": med("one query for all", 1000), f"cost.{e}.batch100": med("one query for all", 100, 10), f"cost.{e}.rerun100": min(med("run again", 100), med("run again, indexes", 100)), f"cost.{e}.breakeven": 100 * one * 1e3 / 10 / w, f"cost.{e}.write": wr, f"cost.{e}.log": med("log only", 0, 1, "write_us") - wr})
        out.update({f"cost.{e}.step1_ms": w / 1e3, f"cost.{e}.step10_ms": 10 * out[f"cost.{e}.batch100"] / 1e3, f"cost.{e}.step_ratio": 10 * out[f"cost.{e}.batch100"] / w, f"cost.{e}.rerun100_s": out[f"cost.{e}.rerun100"] / 1e6, f"cost.{e}.times": out[f"cost.{e}.rerun100"] / w, f"cost.{e}.watch100_ms": w / 1e3, f"cost.{e}.breakeven_sig2": 100 * one * 1e3 / 10 / w, f"cost.{e}.finger100_ms": med("fingerprint", 100) / 1e3, f"cost.{e}.all100_s": min(med(m, 100, 1, "watch_mean_us") for m in ("run again", "run again, indexes")) / 1e6})
    out["cost.sqlite.finger100_mean_ms"] = st.median(x["watch_mean_us"] for x in c["runs"] if (x["engine"], x["mode"], x["previews"]) == ("sqlite", "fingerprint", 100)) / 1e3; out["cost.sqlite.write_mean"] = st.median(x["write_mean_us"] for x in c["runs"] if (x["engine"], x["mode"]) == ("sqlite", "writes only"))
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
    q = [x["watch_mean_us"] / 1e3 for x in v["runs"] if (x["engine"], x["previews"]) == ("duckdb", 100) and x["way"] in ("watcher", "rival")]; out.update({"rival.duckdb.first.lo": min(q), "rival.duckdb.first.hi": max(q), "rival.duckdb.first.one_ms": st.median(x["watch_mean_us"] for x in G["duckdb", 1, "watcher"]) / 1e3, "rival.duckdb.first.ten_ms": st.median(x["watch_mean_us"] for x in G["duckdb", 10, "watcher"]) / 1e3})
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
    D = {(x["way"], x["rep"]): x for x in d["runs"] if x["engine"] == "duckdb"}                       # DuckDB with one hundred previews, repetition by repetition
    for i in (0, 1, 2):
        w, v = D["watcher", i], D["rival, none", i]; j = i + 1; out.update({f"rival.duckdb.again.w{j}": w["watch_mean_us"] / 1e3, f"rival.duckdb.again.r{j}": v["watch_mean_us"] / 1e3, f"rival.duckdb.again.write{j}": w["write_us"] / 1e3})
        if i: out[f"rival.duckdb.again.factor{j}"] = w["watch_mean_us"] / v["watch_mean_us"]
        if i < 2: out[f"rival.duckdb.again.r{j}_p95"] = v["watch_p95_us"] / 1e3
    return out


def repeat(folder):
    """all times of the section on cost: the mean of each repetition, the middle one of the repetitions, the fastest kind of index for each way"""
    d, out, G = res(folder), {}, collections.defaultdict(list)
    for x in d["runs"]: G[x["engine"], x["block"], x["previews"], x["way"]].append(x)
    mid = lambda e, b, n, w, key="mean_us": st.median(x[key] for x in G[e, b, n, w]); write = lambda e, k: mid(e, "writes", 0, "nothing, " + k, "write_mean_us")
    for e in ("sqlite", "duckdb"):
        for m in (100, 1000):
            k = f"time.{e}.{m}."; w = mid(e, "size", m, "watcher"); out.update({k + "watch_us": w, k + "watch_ms": w / 1e3})
            for name, how in (("rival", "touched"), ("all", "all")):
                ways = {way: mid(e, "size", m, way) for (e_, b, n, way) in G if (e_, b, n) == (e, "size", m) and way.startswith(how + ",")}; best = min(ways, key=ways.get); t = ways[best]; x = G[e, "size", m, best][0]; out.update({k + name + "_us": t, k + name + "_ms": t / 1e3})
                if how == "touched": out.update({k + "factor": t / w, k + "indexes": x["indexes"], k + "reruns": x["reruns"], k + "changes": x["changes"], k + "changes_per_rerun": x["changes"] / max(1, x["reruns"])})
                else: out.update({k + "all_s": t / 1e6, k + "all_indexes": x["indexes"], k + "breakeven": t / (10 * w), k + "breakeven_sig2": t / (10 * w)})
        none = mid(e, "size", 100, "all, none"); out[f"time.{e}.100.all_none_s"] = none / 1e6; out[f"time.{e}.100.breakeven_none_sig2"] = none / (10 * out[f"time.{e}.100.watch_us"]); log = write(e, "none") - write(e, "no log"); out.update({f"time.{e}.write_us": write(e, "no log"), f"time.{e}.write_log_us": write(e, "none"), f"time.{e}.log_us": log, f"time.{e}.log_ms": log / 1e3})
    for k, n in (("one 100", "one"), ("types 100", "types100"), ("types 1000", "types1000"), ("column", "column")): out[f"time.sqlite.index.{n}_us"] = write("sqlite", k) - write("sqlite", "none")
    for m in (100, 1000): out[f"time.sqlite.{m}.types"] = d["types"][str(m)]; out[f"time.sqlite.{m}.none_factor"] = mid("sqlite", "size", m, "touched, none") / mid("sqlite", "size", m, "watcher")
    W, V = ([sum(x["each"]["step_us"][d["warm"]:]) / len(x["each"]["step_us"][d["warm"]:]) for x in G["duckdb", "size", 100, way]] for way in ("watcher", "touched, none"))      # from the times of the single changes, which are stored for this setting
    ten = st.median(sum(x["each"]["step_us"]) / (len(x["each"]["step_us"]) // 10) for x in G["duckdb", "size", 100, "watcher, ten"]); out["time.duckdb.step_ratio"] = ten / st.median(W); out["time.sqlite.finger100_ms"] = mid("sqlite", "fingerprint", 100, "fingerprint") / 1e3; out["time.rounds"] = len({x["round"] for x in d["runs"]})
    for name, v in (("watch", W), ("rival", V)): out.update({f"time.duckdb.pairs.{name}": st.median(v) / 1e3, f"time.duckdb.pairs.{name}.lo": min(v) / 1e3, f"time.duckdb.pairs.{name}.hi": max(v) / 1e3})
    out.update({"time.duckdb.pairs.n": len(W), "time.duckdb.pairs.ratio": st.median(W) / st.median(V)})
    for m, n in ((1, "one"), (10, "ten")): out[f"time.duckdb.{n}_ms"] = mid("duckdb", "size", m, "watcher") / 1e3
    alone = {("column", 100): "column", ("column", 1000): "column", ("one", 100): "one 100", ("one", 1000): "one 100", ("types", 100): "types 100", ("types", 1000): "types 1000"}      # the single index is the same one for 100 and 1,000 previews
    beside = lambda k, m: mid("sqlite", "size", m, "touched, " + k, "write_mean_us") - mid("sqlite", "size", m, "touched, none", "write_mean_us")
    upkeep = lambda k, m: 0.0 if k == "none" else write("sqlite", alone[k, m]) - write("sqlite", "none") if (k, m) in alone else beside(k, m)
    for m in (1, 10, 100, 1000):                                                                                           # the rival with the choice of indexes that costs least together with its upkeep
        s = min(mid("sqlite", "size", m, "touched, " + k) + upkeep(k, m) for k in ("none", "column", "one", "types")); out.update({f"time.sqlite.{m}.rival_sum_us": s, f"time.sqlite.{m}.sum_factor": s / mid("sqlite", "size", m, "watcher")})
    out["time.sqlite.sum_factor"] = min(out["time.sqlite.100.sum_factor"], out["time.sqlite.1000.sum_factor"]); own = out["time.sqlite.100.watch_us"] + out["time.sqlite.log_us"]
    dear = lambda r: min(mid("sqlite", "size", 100, "all, " + k) / 10 + r * upkeep(k, 100) for k in ("none", "one", "types")) > r * own; lo, hi = 1.0, 1e5      # r changes per second: the run of all previews every ten seconds still costs more; the limit is found by halving
    for _ in range(60): x = (lo + hi) / 2; lo, hi = (x, hi) if dear(x) else (lo, x)
    out["time.sqlite.100.breakeven_sum_sig2"] = hi; out["time.sqlite.100.all_one_ms"] = mid("sqlite", "size", 100, "all, one") / 1e3; n = [x["counted"] for x in d["runs"] if x["way"].startswith("all, ")]; out.update({"time.all.counted.lo": min(n), "time.all.counted.hi": max(n)}); return out


TIMES = ("write without the log", "write with the log", "watcher", "all previews again, no index", "watcher, log read after ten changes", "watcher with fingerprints", "touched previews again, no index", "touched previews again, one on each column", "touched previews again, one combined",
         "touched previews again, one combined for each type", "upkeep of the indexes, one on each column", "upkeep of the indexes, one combined", "upkeep of the indexes, one combined for each type")


def earlier(folder):
    """every time that an earlier run and CP5-R5 both hold, in the order of the table of the supplement: [engine, time, previews, run, earlier, here]"""
    has = {"CP5-S3": {"writes only": 0, "log only": 1, "one query for all": 2, "run again": 3, "fingerprint": 5}, "CP5-R1": {"watcher": 2, "rival": 6, "rival, indexes": 7}, "CP5-R4": {"watcher": 2, "rival, none": 6, "rival, column": 7, "rival, one": 8, "rival, types": 9},
           "CP5-R5": {"nothing, no log": 0, "nothing, none": 1, "watcher": 2, "all, none": 3, "watcher, ten": 4, "fingerprint": 5, "touched, none": 6, "touched, column": 7, "touched, one": 8, "touched, types": 9, "nothing, column": 10, "nothing, one 100": 11, "nothing, types 100": 12, "nothing, types 1000": 12}}
    V = collections.defaultdict(lambda: collections.defaultdict(list)); W = collections.defaultdict(list)
    for run, names in has.items():
        d = res(os.path.join(folder, run)); d = d["cost"] if run == "CP5-S3" else d["rival"] if run == "CP5-R1" else d
        for x in d["runs"]:
            way = x.get("way", x.get("mode")); t = names.get(way)
            if t is None: continue
            if x.get("batch", 1) == 10: t = 4
            if t < 2: V[run][x["engine"], t, 0].append(x["write_mean_us"])
            elif t >= 10: V[run][x["engine"], t, 1000 if way.endswith("1000") else 100].append(x["write_mean_us"])
            else: V[run][x["engine"], t, x["previews"]].append(x.get("mean_us", x.get("watch_mean_us")))
            if run == "CP5-R4": W[x["engine"], t, x["previews"]].append(x["write_mean_us"])
    M = {run: {k: st.median(v) for k, v in q.items()} for run, q in V.items()}; new = M["CP5-R5"]
    for k in [k for k in new if k[1] >= 10]: new[k] -= new["sqlite", 1, 0]
    for t, m in ((10, 100), (11, 100), (12, 100), (12, 1000)): M["CP5-R4"]["sqlite", t, m] = st.median(W["sqlite", t - 3, m]) - st.median(W["sqlite", 2, m])
    rows = [(e, t >= 10, m, r, t, name, M[run][e, t, m], new[e, t, m]) for r, (run, name) in enumerate((("CP5-S3", "of the plan"), ("CP5-R1", "first comparison"), ("CP5-R4", "second comparison"))) for e, t, m in M[run] if (e, t, m) in new]
    return [[{"sqlite": "SQLite", "duckdb": "DuckDB"}[e], TIMES[t], m, name, a, b] for e, _, m, _, t, name, a, b in sorted(rows, key=lambda x: (x[0] != "sqlite",) + x[1:5])]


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
    for i, c in enumerate((("row",), ("first",), ("extreme",), ("lookup", "chain"), ("reads",)), 1): n = sum(q["update_delete"].get(x, 0) for x in c); out[f"results/reach.csv#row {i}, number"] = str(n); v = 100 * n / q["update_delete_read"]; out[f"results/reach.csv#row {i}, share"] = "<0.1" if 0 < v < 0.05 else f"{v:.1f}"
    if os.path.isdir(os.path.join(folder, "CP5-R5")):                                                    # the two tables of the supplement on time
        G = collections.defaultdict(list); big = lambda x: f"{x:,.0f}"
        for x in res(os.path.join(folder, "CP5-R5"))["runs"]: G[x["engine"], x["block"], x["previews"], x["way"]].append(x)
        mid = lambda k, key="mean_us": st.median(x[key] for x in G[k]); ways = lambda e, m, how: [k for k in G if k[:3] == (e, "size", m) and k[3].startswith(how + ",")]; i = 0
        for e in ("sqlite", "duckdb"):
            for m in (1, 10, 100, 1000):
                i += 1; w, g = (e, "size", m, "watcher"), min(ways(e, m, "touched"), key=mid); cells = [big(mid(k, key)) for k in (w, g) for key in ("mean_us", "median_us", "p99_us")] + [big(G[g][0]["changes"]), str(G[g][0]["changes_with_rerun"])]
                out.update({f"results/rival.csv#row {i}, {c}": v for c, v in zip(("w_mean", "w_median", "w_p99", "r_mean", "r_median", "r_p99", "changes", "touched"), cells)})
        rows = [("watcher", "none")] + [("touched, " + k, k) for k in ("none", "column", "one", "types")] + [("all, " + k, k) for k in ("none", "one", "types")]
        for i, (way, k) in enumerate(rows, 1):
            for m in (1, 10, 100, 1000): out[f"results/indexes.csv#row {i}, n{m}"] = big(mid(("sqlite", "size", m, way))) if ("sqlite", "size", m, way) in G else "not run"
            for m, end in ((100, ""), (1000, "1000")):
                out[f"results/indexes.csv#row {i}, indexes{end}"] = str(G["sqlite", "size", m, "touched, " + k][0]["indexes"]); kind = {"none": "none", "column": "column", "one": "one 100", "types": f"types {m}"}[k]                  # the single combined index is the same for 100 and 1,000 previews
                out[f"results/indexes.csv#row {i}, write{end}"] = big(mid(("sqlite", "writes", 0, "nothing, " + kind), "write_mean_us"))
        for i, (e, t, m, run, a, b) in enumerate([x for x in earlier(folder) if not 0.8 <= x[4] / x[5] <= 1.25], 1): out.update({f"results/earlier.csv#row {i}, {c}": v for c, v in zip(("engine", "time", "previews", "run", "earlier", "here", "ratio"), (e, t, big(m) if m else "", run, big(a), big(b), f"{a / b:.2f}"))})
    return out


def main(folder):
    out = stored(folder)
    for name, f in (("CP5-S1", trackers), ("CP5-S2", voted), ("CP5-S3", cost), ("CP5-R1", again), ("CP5-R4", combined), ("CP5-R5", repeat), ("CP5-R3", moments)):
        if os.path.isdir(os.path.join(folder, name)): out.update(f(os.path.join(folder, name)))
    if all(os.path.isdir(os.path.join(folder, n)) for n in ("CP5-S3", "CP5-R1", "CP5-R4", "CP5-R5")): q = earlier(folder); out.update({"time.earlier.pairs": len(q), "time.earlier.far": sum(not 0.8 <= x[4] / x[5] <= 1.25 for x in q)})
    return out


if __name__ == "__main__":
    o = main(sys.argv[1]); json.dump(o, open(sys.argv[2], "w"), indent=1) if len(sys.argv) > 2 else print(json.dumps(o, indent=1))
