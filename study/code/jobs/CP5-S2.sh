#!/bin/bash
# CP5-S2: as CP-505 (voted edits of MusicBrainz that other changes overtook), but the download ends after a fixed time (PLAN.md, Section 1, addendum S)
export PYTHONDONTWRITEBYTECODE=1
if [ -n "$CP5_DRY" ]; then python3 -B exp/dry.py; exit $?; fi
apt-get install -y -q lbzip2 >/dev/null 2>&1 || echo "no lbzip2"
nproc; free -g | sed -n 2p; df -h . | tail -1; uptime
python3 -c "import pytest" 2>/dev/null || pip install -q pytest
python3 -B -m pytest -q -p no:cacheprovider tests/test_mb.py || exit 1
MB_THREADS=${MB_THREADS:-6} python3 -B exp/run_mb.py out --minutes ${MINUTES:-18}
