import collections, glob, json, re, sys
d = sys.argv[1]; r = {"reach": json.load(open(d + "/reach.json")), "sql_previews": json.load(open(d + "/sql_previews.json"))}
for e in ("sqlite", "duckdb"):
    t = collections.Counter(); v = None
    for f in glob.glob(d + "/exact_*.json"):
        x = json.load(open(f))[e]; v = x.pop("version"); t.update(x)
    r["exact_" + e] = dict(sorted(t.items()), version=v, wrong=t.get("WRONG", 0))
t = collections.Counter(); ok = 0
for f in glob.glob(d + "/criteria_*.log"):
    s = open(f).read(); ok += s.strip().endswith("RESULT PASS"); t.update(eval(re.search(r"with random part (\{.*?\})", s).group(1)))
r["criteria"] = dict(t, runs=len(glob.glob(d + "/criteria_*.log")), passed=ok)
json.dump(r, open(d + "/result.json", "w")); print({k: r[k].get("compared", r[k].get("previews")) for k in ("exact_sqlite", "exact_duckdb", "criteria")}, "wrong", r["exact_sqlite"]["wrong"], r["exact_duckdb"]["wrong"], r["criteria"]["disagree"])
