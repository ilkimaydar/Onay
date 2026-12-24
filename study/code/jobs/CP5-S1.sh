#!/bin/bash
# CP5-S1: as CP-502 (bulk writes of two bug trackers, how long people take), with the readings side by side and a limit of its own (PLAN.md, Sections 2 and 3, addendum S)
export PYTHONDONTWRITEBYTECODE=1
if [ -n "$CP5_DRY" ]; then python3 -B exp/dry.py; exit $?; fi
python3 -c "import numpy, pandas, pyarrow, huggingface_hub as h; print('numpy', numpy.__version__, 'pandas', pandas.__version__, 'pyarrow', pyarrow.__version__, 'hub', h.__version__)"
python3 -c "import pytest" 2>/dev/null || pip install -q pytest
python3 -B -m pytest -q -p no:cacheprovider tests/test_bugs.py || exit 1
python3 -B -c "import sys; sys.path.insert(0, 'exp'); import bugs; print(len(bugs.fetch('data')), 'files')" & F=$!
timeout 420 python3 -B exp/windows.py out/windows.json || echo "windows failed"
wait $F || exit 2
timeout 1380 python3 -B exp/run_bugs.py mozilla out --data data --windows out/windows.json > out/mozilla.log 2>&1 & M=$!
timeout 1380 python3 -B exp/run_bugs.py eclipse out --data data --windows out/windows.json > out/eclipse.log 2>&1 & C=$!
wait $C; c=$?; tail -n 9 out/eclipse.log; wait $M; m=$?; tail -n 12 out/mozilla.log
python3 -B exp/join.py out; echo "return codes: eclipse $c, mozilla $m"; [ $m -eq 0 ] && [ $c -eq 0 ]
