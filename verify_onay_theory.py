#!/usr/bin/env python3
"""Checks the theorems behind the method by numbers (study/code/verify_theory.py): random previews on small sets of states are decided from first principles and compared with the criteria,
and 31 kinds of previews run in SQLite on every small database. Ten seconds; --full: 90,000 random previews, about a minute."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "study", "code", "verify_theory.py"), *sys.argv[1:]], capture_output=True, text=True)
    print(r.stdout + r.stderr, end="")
    print("the statements hold" if r.returncode == 0 else "a statement failed")
    sys.exit(r.returncode)
