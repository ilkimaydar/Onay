#!/bin/bash
# CP5-R3: the recovered conditions at random moments, PLAN_ADDENDUM_R3.md; windows.json: the measured waits, taken from the result of CP5-S1
export PYTHONDONTWRITEBYTECODE=1
python3 -c "import numpy; print('numpy', numpy.__version__)"; python3 -c "import pytest" 2>/dev/null || pip install -q pytest
python3 -B -m pytest -q -p no:cacheprovider tests || exit 1
if [ -n "$CP5_DRY" ]; then python3 -B exp/toy.py data 4000 9000; T="toy"; else python3 -B -c "import sys; sys.path.insert(0, 'exp'); import bugs; print(len(bugs.fetch('data')), 'files')" || exit 2; T="eclipse mozilla"; fi
r=0; for t in $T; do timeout 700 python3 -B exp/run_moments.py $t out --data data --windows windows.json > out/moments_$t.log 2>&1 & done; for j in $(jobs -p); do wait $j || r=1; done; tail -n 22 out/moments_*.log
python3 -B - <<'P'
import glob, json, os
r = {os.path.basename(f)[8:-5]: json.load(open(f)) for f in sorted(glob.glob("out/moments_*.json"))}; json.dump(r, open("out/result.json", "w")); print("joined", list(r))
P
echo "return code $r"; exit $r
