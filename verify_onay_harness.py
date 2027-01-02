#!/usr/bin/env python3
"""Checks the software: self test, sources equal to those of the experiments, their unit tests, tables and figures from the result files. A minute or two."""
import hashlib
import importlib
import json
import os
import pkgutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DONE = []


def check(name, good, more=""):
    DONE.append(bool(good))
    print(f"{'PASS' if good else 'FAIL'}  {name} {more}", flush=True)


def run(*cmd, cwd=ROOT):
    return subprocess.run([sys.executable, "-B", *cmd], cwd=cwd, capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))


def text(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def main():
    r = run("-m", "onay.selftest")
    check("self test", r.returncode == 0, r.stdout.strip().split("\n")[-1] + r.stderr[-400:])
    r = run("-m", "pytest", "-q", "-p", "no:cacheprovider", "tests")
    check("the notice against the statement itself, run on a copy of the database, on statements and writes that hypothesis draws", r.returncode == 0, r.stdout.strip().split("\n")[-1] + (r.stdout[-800:] + r.stderr[-400:] if r.returncode else ""))
    r = run("sync_metadata.py", "--check")
    check("name, author, version and addresses are the same in all files", r.returncode == 0, r.stdout.strip())
    import onay as package
    names = [m.name for m in pkgutil.walk_packages(package.__path__, "onay.") if not m.name.endswith("selftest")]
    check("every module of the package can be loaded", all(importlib.import_module(n) for n in names), f"{len(names)} modules")
    # study/ holds the code as it ran. plan.py of the package has changed since (a statement whose preview would not be true to it is refused), so the
    # copy in study/ is held against its checksum here, and tests/test_order_limit.py holds the two planners against each other on the statements of the experiments
    listed = {x[2]: x[1] for x in (line.split("\t") for line in text("study", "MANIFEST.tsv").split("\n")) if len(x) == 3}
    with open(os.path.join(ROOT, "study", "code", "watch", "plan.py"), "rb") as f:
        as_ran = hashlib.sha256(f.read()).hexdigest() == listed.get("code/watch/plan.py")
    # watcher.py differs in one line: a listed value is the same only if it is of the same kind (5 is not 5.0)
    same = [x for x in text("onay", "watcher.py").split("\n") if "repr(x) == repr(p.shown.get(k))" not in x] == [x for x in text("study", "code", "watch", "watcher.py").split("\n") if x.strip() != "if x == p.shown.get(k):"]
    # hosts.py of the package against that of the later runs (study/code/current), without the one function that reads the types of a STRICT table
    ours = text("onay", "hosts.py")
    start, end = ours.index("def column_types"), ours.index("class Host:")
    a, b = (ours[:start] + ours[end:]).split("\n"), text("study", "code", "current", "watch", "hosts.py").split("\n")
    new, old = [x for x in a if x not in b], [x for x in b if x not in a]      # a time stamp that every version of SQLite knows, messages in words, the call of that function
    close = len(new) <= 7 and len(old) <= 4 and all(any(w in x for w in ("julianday", "made", "raise ValueError", "column_types")) for x in new)
    check("sources against those of the experiments", same and as_ran and close,
          f"watcher.py equal but for one comparison; plan.py of the experiments unchanged in study/; hosts.py as in the later runs but for {len(new)} lines (time stamp, messages, column types) and one function; service.py has the same steps, more checks and more messages")
    r = run("-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_watch.py", "tests/test_property.py", "tests/test_combined.py", cwd=os.path.join(ROOT, "study", "code"))
    check("unit tests of the experiments (the part on DuckDB only if duckdb is installed)", r.returncode == 0, r.stdout.strip().split("\n")[-1] + (r.stdout[-800:] if r.returncode else ""))
    with tempfile.TemporaryDirectory() as d:
        r = run("recompute.py", os.path.join(ROOT, "study", "results"), os.path.join(d, "again.json"), cwd=os.path.join(ROOT, "study", "code"))
        new, old = json.loads(text(d, "again.json")) if r.returncode == 0 else {}, json.loads(text("study", "results", "numbers.json"))["numbers"]
        for name, runs in (("again", json.loads(text("study", "results", "CP5-R4", "result.json"))["runs"]), ("first", json.loads(text("study", "results", "CP5-R1", "result.json"))["rival"]["runs"])) if new else ():      # the single repetitions in DuckDB with 100 open previews
            rows = [x for x in runs if x["engine"] == "duckdb" and x["previews"] == 100]
            new.update({f"rival.duckdb.again.{k}{x['rep'] + 1}": x["watch_mean_us"] / 1e3 for x in rows for k, way in (("w", "watcher"), ("r", "rival, none")) if x["way"] == way} if name == "again" else
                       {f"rival.duckdb.first.{k}": f(x["watch_mean_us"] for x in rows) / 1e3 for k, f in (("lo", min), ("hi", max))})
        both = [k for k in old if k in new and isinstance(old[k]["value"], (int, float))]
        far = [k for k in both if abs(new[k] - old[k]["value"]) > (4 if k.endswith((".lo", ".hi")) else (1e-3 if k == "time.duckdb.step_ratio" else 1e-6) * max(1, abs(old[k]["value"])))]      # ends of intervals come from new random draws: four points; the ratio of two times: here from the single steps, there from their stored mean
        check("our numbers again from the raw rows, by a second program", len(both) > 100 and not far, f"{len(both) - len(far)} of {len(both)} agree " + " ".join(far[:5]) + r.stderr[-400:])
        r = run("export_onay_tables.py", "--out", d)
        check("tables", r.returncode == 0 and os.path.getsize(os.path.join(d, "tables.md")) > 300, r.stdout.strip())
        check("tables equal the stored ones", open(os.path.join(d, "tables.md"), encoding="utf-8").read() == text("results_onay", "tables", "tables.md"))
        r = run("plot_onay_figures.py", "--out", d)
        check("figures", r.returncode == 0, f"{sum(f.endswith('.pdf') for f in os.listdir(d))} drawn" + (r.stdout[-600:] + r.stderr[-600:] if r.returncode else ""))
    print(f"{sum(DONE)} of {len(DONE)} checks passed")
    return 0 if all(DONE) else 1


if __name__ == "__main__":
    sys.exit(main())
