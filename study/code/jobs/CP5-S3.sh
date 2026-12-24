#!/bin/bash
# CP5-S3: as CP-503c (what watching costs, held transactions, the service through its protocol) with fewer and shorter repetitions (PLAN.md, Section 4, addendum S)
export PYTHONDONTWRITEBYTECODE=1
python3 -c "import sqlglot" 2>/dev/null || pip install -q sqlglot==30.41.0
pip install -q duckdb==2.0.1
python3 -c "import mcp.server.mcpserver" 2>/dev/null || pip install -q mcp==2.3.0
python3 -c "import duckdb, sqlglot, sqlite3, importlib.metadata as m; print('duckdb', duckdb.__version__, 'sqlglot', sqlglot.__version__, 'sqlite', sqlite3.sqlite_version, 'mcp', m.version('mcp'))" || exit 1
uptime
python3 -B exp/held.py out/held.json | tail -3
if [ -n "$CP5_DRY" ]; then
  python3 -B exp/toy.py toy 4000 9000
  python3 -B exp/run_cost.py out --tracker toy --toy --data toy --seconds 0.2 --reps 2 --tail 2000 --sizes 1,10 --minutes 1; k=$?
  python3 -B exp/run_service.py out/service.json --seconds 3 --reps 1 --rows 20000 --open 1,5; v=$?
else
  timeout 960 python3 -B exp/run_cost.py out --tracker mozilla --data data --seconds 2 --reps 3 --minutes 11.5; k=$?
  uptime
  timeout 300 python3 -B exp/run_service.py out/service.json --seconds 25 --reps 2; v=$?
fi
uptime
python3 -B - <<'P'
import json, os
r = {k: json.load(open(f"out/{k}.json")) for k in ("cost", "held", "service") if os.path.exists(f"out/{k}.json")}
json.dump(r, open("out/result.json", "w")); print("joined", list(r), len(json.dumps(r)))
P
echo "return codes: cost $k, service $v"; [ $k -eq 0 ] && [ $v -eq 0 ]
