#!/bin/bash
# CP5-R4: the strongest rival with combined indexes, PLAN_R4.md
export PYTHONDONTWRITEBYTECODE=1
if [ -z "$CP5_DRY" ]; then pip install -q --target "$PWD/site" sqlglot==30.41.0 duckdb==2.0.1 || exit 1; export PYTHONPATH="$PWD/site:$PYTHONPATH"; fi
python3 -c "import sqlglot, sqlite3, duckdb; print('sqlglot', sqlglot.__version__, 'sqlite', sqlite3.sqlite_version, 'duckdb', duckdb.__version__); assert sqlglot.__version__ == '30.41.0' and duckdb.__version__ == '2.0.1'" || exit 1
python3 -B -c "
import sys; sys.path.insert(0, 'tests'); import test_combined as t; t.test_chains(); t.test_design(); print('2 tests passed')" || exit 1
uptime; df -h . | tail -1
if [ -n "$CP5_DRY" ]; then
  python3 -B exp/toy.py toy 4000 9000; python3 -B exp/run_combined.py out --tracker toy --toy --data toy --reps 2 --tail 2000 --minutes 3 --scale 0.05; k=$?
else
  timeout 1080 python3 -B exp/run_combined.py out --tracker mozilla --data data --reps 3 --minutes 15; k=$?
  uptime
fi
rm -rf dbs_*; cp out/combined.json out/result.json; echo "return code: $k"; [ $k -eq 0 ]
