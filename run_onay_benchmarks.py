#!/usr/bin/env python3
"""Our runs: lists them with their measured minutes, and starts one of them.

Usage: python3 run_onay_benchmarks.py --list
       python3 run_onay_benchmarks.py --run NAME [--dry]        --dry prints the command only
Every command runs inside study/, the complete archive of the experiments (programs, plans, results); study/README.md explains each. The programs fetch public data from
their official addresses, compare checksums and stop if a file is missing or differs. They never switch to made-up data by themselves; the switches that their tests use for
that must not be set here."""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--list", action="store_true")
    a.add_argument("--run", default="")
    a.add_argument("--dry", action="store_true")
    a = a.parse_args()
    with open(os.path.join(ROOT, "results_onay", "runs.json"), encoding="utf-8") as f:
        R = json.load(f)
    if not a.run:
        print(f"Our machine: {R['machine']}\n")
        for r in R["runs"]:
            print(f"{r['name']:10s} {str(r['minutes']) + ' min':>10s}  {r['what']}\n{'':23s}{'not started alone: ' * (r.get('alone') is False)}{r['command']}")
        return 0
    r = [r for r in R["runs"] if r["name"] == a.run]
    if not r:
        raise SystemExit(f"unknown run {a.run!r}; choose one of: {', '.join(r['name'] for r in R['runs'])}")
    if r[0].get("alone") is False:                                       # a part of another run, or an earlier form of a program
        raise SystemExit(f"{a.run} cannot be started alone: {r[0]['command']}")
    on = [v for v in R.get("made-up data if set", []) if os.environ.get(v)]
    if on:
        raise SystemExit(f"{', '.join(on)} is set: the run would use made-up data instead of the real ones. Unset it first.")
    print(f"{r[0]['what']}; {r[0]['minutes']} minutes on our machine\n$ {r[0]['command']}", flush=True)
    return 0 if a.dry else subprocess.run(r[0]["command"], shell=True, cwd=os.path.join(ROOT, "study"), executable="/bin/bash").returncode


if __name__ == "__main__":
    sys.exit(main())
