#!/bin/bash
# CP5-R: the strongest rival (R1) and selections through other tables (R4), PLAN_ADDENDUM_R.md
export PYTHONDONTWRITEBYTECODE=1
N=${JOBS:-8}; S=${SECONDS_EACH:-80}
if [ -z "$CP5_DRY" ]; then pip install -q --target "$PWD/site" sqlglot==30.41.0 duckdb==2.0.1 || exit 1; export PYTHONPATH="$PWD/site:$PYTHONPATH"; fi
python3 -c "import sqlglot; assert sqlglot.__version__ == '30.41.0', sqlglot.__version__" || exit 1
python3 -c "import sqlglot, sqlite3, duckdb; print('sqlglot', sqlglot.__version__, 'sqlite', sqlite3.sqlite_version, 'duckdb', duckdb.__version__)"
python3 -c "import pytest, hypothesis" 2>/dev/null || pip install -q pytest hypothesis
python3 -B -m pytest -q -p no:cacheprovider tests || exit 1
uptime
if [ -n "$CP5_DRY" ]; then
  python3 -B exp/toy.py toy 4000 9000; python3 -B exp/run_rival.py out --tracker toy --toy --data toy --reps 1 --tail 2000 --sizes 1,10,100 --minutes 0.5 --scale 0.05; k=$?
  python3 -B exp/reach.py out/reach.json --rows sample_rows.json --jobs 2 --states 20; r=$?; S=6; N=2
else
  timeout 720 python3 -B exp/run_rival.py out --tracker mozilla --data data --reps 3 --minutes 10.3; k=$?
  uptime
  timeout 240 python3 -B exp/reach.py out/reach.json --jobs $N --tests 700 --states 40; r=$?
fi
for i in $(seq 1 $N); do python3 -B exp/run_exact.py out/exact_$i.json $S $i > out/exact_$i.log 2>&1 & done; wait; tail -qn 1 out/exact_*.log
python3 -B theory/check_sql_previews.py out/sql_previews.json | tail -1
rm -rf dbs_*
python3 -B - <<'P'
import glob, json, os
r = {k: json.load(open(f"out/{k}.json")) for k in ("rival", "reach", "sql_previews") if os.path.exists(f"out/{k}.json")}
E = [json.load(open(f)) for f in sorted(glob.glob("out/exact_*.json"))]; t = {}
for e in ("sqlite", "duckdb"):
    for x in E:
        for k, v in x[e].items():
            if isinstance(v, (int, float)): t.setdefault(e, {}); t[e][k] = t[e].get(k, 0) + v
r["exact"] = t; r["wrong"] = sum(t[e].get("WRONG", 0) for e in t); r["exact_runs"] = len(E)
json.dump(r, open("out/result.json", "w")); print("joined", list(r), "wrong answers", r["wrong"], "files", len(E))
P
echo "return codes: rival $k, reach $r"; [ $k -eq 0 ] && [ $r -eq 0 ]
