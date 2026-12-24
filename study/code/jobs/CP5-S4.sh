#!/bin/bash
# CP5-S4: as CP-504c (statements written by a language model, test of the watchers, test of the theorems) with fewer tests (PLAN.md, Sections 5 and 6, addendum S)
export PYTHONDONTWRITEBYTECODE=1
N=${JOBS:-8}; S=${SECONDS_EACH:-80}; C=${CASES:-60000}; T=${TESTS:-700}; Q=${STATES:-40}
python3 -c "import sqlglot" 2>/dev/null || pip install -q sqlglot==30.41.0
pip install -q duckdb==2.0.1
python3 -c "import sqlglot, sqlite3; print('sqlglot', sqlglot.__version__, 'sqlite', sqlite3.sqlite_version)"; python3 -c "import duckdb; print('duckdb', duckdb.__version__)" || exit 1
python3 -c "import pytest, hypothesis" 2>/dev/null || pip install -q pytest hypothesis
python3 -B -m pytest -q -p no:cacheprovider tests/test_watch.py || exit 1
if [ -n "$CP5_DRY" ]; then python3 -B exp/reach.py out/reach.json --rows tests/sample_rows.json --jobs 2 --states 20; S=6; C=500; N=2
else timeout 420 python3 -B exp/reach.py out/reach.json --jobs $N --tests $T --states $Q; fi; r=$?
for i in $(seq 1 $N); do python3 -B exp/run_exact.py out/exact_$i.json $S $i > out/exact_$i.log 2>&1 & done; wait; tail -qn 1 out/exact_*.log
for i in $(seq 1 $N); do timeout 240 python3 -B theory/check_criteria.py $C $((100 + i)) out/criteria_$i.json > out/criteria_$i.log 2>&1 & done; wait; tail -qn 1 out/criteria_*.log
python3 -B theory/check_sql_previews.py out/sql_previews.json | tail -1
python3 -B exp/join504.py out; j=$?
echo "return codes: reach $r, join $j"; [ $r -eq 0 ] && [ $j -eq 0 ]
