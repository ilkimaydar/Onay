"""verify_theory.py: the theorems of our experiments, checked by numbers. About ten seconds, needs only Python with its SQLite.
    python3 verify_theory.py [--full]      --full: 90,000 random previews instead of 3,000 (the count of the archive), about a minute
1. Theorems 1 and 2: for every preview on small sets of states the program decides from first principles, without the theorems, whether an exact
   watcher exists, and compares the answer with the criteria (mixable, exchangeable).
2. Table II, Propositions 1 to 3: 31 previews as SQL statements, run by SQLite on every database of a small complete set.
Prints PASS or FAIL; exit code 1 if something disagrees."""
import json, os, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); T = os.path.join(HERE, "theory"); bad = 0
def say(ok, text): global bad; bad += not ok; print("PASS" if ok else "FAIL", text)
with tempfile.TemporaryDirectory() as d:
    p = subprocess.run([sys.executable, "-B", "check_criteria.py", "90000" if "--full" in sys.argv else "3000", "20261224", os.path.join(d, "c.json")], cwd=T, capture_output=True, text=True)
    m = re.findall(r"'previews': (\d+).*?'after_exact': (\d+).*?'both_exact': (\d+).*?'disagree': (\d+)", p.stdout); n, a, b, x = map(int, m[-1]) if m else (0, 0, 0, 1)
    say(p.returncode == 0 and n > 0 and x == 0, f"Theorems 1 and 2: {n:,} previews, {a:,} can be watched from the new rows, {b:,} from old and new rows; the criteria disagree in {x} cases")
    q = subprocess.run([sys.executable, "-B", "check_sql_previews.py", os.path.join(d, "s.json")], cwd=T, capture_output=True, text=True); now = json.load(open(os.path.join(d, "s.json"))) if q.returncode == 0 else {}
    want = next((json.load(open(f)) for f in (os.path.join(HERE, "..", "theory", "sql_previews.json"), os.path.join(T, "sql_previews.json")) if os.path.exists(f)), None)
    flat = lambda j: {r.get("name", str(i)): [r.get(k) for k in ("watch_after", "watch_both", "keep_after", "keep_both")] for i, r in enumerate(j.get("previews", j) if isinstance(j, dict) else j)} if j else {}
    A, B = flat(now), flat(want); say(q.returncode == 0 and len(A) > 0 and (want is None or A == B), f"Table II, Propositions 1 to 3: {len(A)} kinds of previews run by SQLite on every small database" + ("" if want is None else ", the same answers as in the archive"))
print("ALL PASS" if not bad else "NOT PASSED"); sys.exit(bool(bad))
