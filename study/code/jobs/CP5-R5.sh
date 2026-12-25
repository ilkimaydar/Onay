#!/bin/bash
# CP5-R5: all times of the section on cost in one run, DuckDB with one hundred previews up to twenty times, PLAN_R5.md
export PYTHONDONTWRITEBYTECODE=1
if [ -z "$CP5_DRY" ]; then pip install -q --target "$PWD/site" sqlglot==30.41.0 duckdb==2.0.1 || exit 1; export PYTHONPATH="$PWD/site:$PYTHONPATH"; fi
python3 -c "import sqlglot, sqlite3, duckdb; print('sqlglot', sqlglot.__version__, 'sqlite', sqlite3.sqlite_version, 'duckdb', duckdb.__version__); assert sqlglot.__version__ == '30.41.0' and duckdb.__version__ == '2.0.1'" || exit 1
python3 -B -c "
import sys; sys.path.insert(0, 'tests'); import test_repeat as t, test_combined as c; t.test_schedule(); t.test_compare(); c.test_chains(); c.test_design(); print('4 tests passed')" || exit 1
date -u; uptime; df -h . | tail -1; grep -m1 'model name' /proc/cpuinfo
if [ -n "$CP5_DRY" ]; then
  python3 -B exp/toy.py toy 4000 9000; python3 -B exp/run_repeat.py out --tracker toy --toy --data toy --rounds 1 --tail 2000 --minutes 3 --scale 0.02; k=$?
else
  timeout 1470 python3 -B exp/run_repeat.py out --tracker mozilla --data data --rounds 5 --minutes 22; k=$?
  date -u; uptime
fi
rm -rf dbs_*; cp out/repeat.json out/result.json; echo "return code: $k"; [ $k -eq 0 ]
