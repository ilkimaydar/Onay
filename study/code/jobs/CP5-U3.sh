#!/bin/sh
# The random comparisons of exp/run_exact.py with the arguments of run CP5-R1 (eight seeds of 80 seconds of processor time each), on the code in code/current.
# A cleaned copy of the script of run CP5-U3: folders of one machine are replaced by folders of this repository. Usage, from anywhere: sh CP5-U3.sh [OUTPUT_FOLDER]
set -e
out=${1:-$(pwd)/out_CP5-U3}
mkdir -p "$out"; out=$(cd "$out" && pwd)
cd "$(dirname "$0")/../current"
for f in exp/run_exact.py watch/plan.py watch/hosts.py watch/watcher.py; do sha256sum "$f"; done > "$out/code.sha256"
date -u +%Y-%m-%dT%H:%M:%SZ
for i in 1 2 3 4 5 6 7 8; do python3 -B exp/run_exact.py "$out/exact_$i.json" 80 $i > "$out/exact_$i.log" 2>&1; tail -n 1 "$out/exact_$i.log"; done
date -u +%Y-%m-%dT%H:%M:%SZ
