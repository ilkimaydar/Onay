#!/usr/bin/env python3
"""Draws every figure from the result files: PDF, SVG and PNG in results_onay/figures. The programs lie in figures/.
Usage: python3 plot_onay_figures.py [--out FOLDER] [--only name,name]      needs matplotlib"""
import argparse
import glob
import os
import runpy
import sys
import time
import warnings

warnings.filterwarnings("ignore")                                        # hints of figstyle.py for the makers of the figures
ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--out", default=os.path.join(ROOT, "results_onay", "figures"))
    a.add_argument("--only", default="")
    a = a.parse_args()
    os.environ["FIGURE_FOLDER"] = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    sys.path.insert(0, os.path.join(ROOT, "figures"))
    bad, names = 0, [x for x in a.only.split(",") if x]
    for p in sorted(glob.glob(os.path.join(ROOT, "figures", "fig_*.py")) + glob.glob(os.path.join(ROOT, "figures", "make_figures.py"))):
        name = os.path.basename(p)[:-3].removeprefix("fig_")
        if names and name not in names and name != "make_figures":       # make_figures.py draws several figures and takes their names
            continue
        t, sys.argv = time.time(), [p, *(names if name == "make_figures" else [])]
        try:
            runpy.run_path(p, run_name="__main__")
            print(f"{name}: drawn in {time.time() - t:.1f} s", flush=True)
        except Exception as e:                                           # noqa: BLE001  the others are drawn all the same
            bad += 1
            print(f"{name}: FAILED, {type(e).__name__}: {e}", flush=True)
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
