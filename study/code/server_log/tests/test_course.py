"""the whole course on the stand-in: a bug that is born among the last changes, and errors that must cost only what they touch"""
import json, os, subprocess, sys
import pytest
pytest.importorskip("sqlglot")
H = os.path.dirname(os.path.abspath(__file__)); C = os.path.join(H, ".."); sys.path[:0] = [C, os.path.join(C, "exp")]

PLANT = '''
import sys; sys.path[:0] = [%r, %r]
if __name__ == "__main__":
    import cost, delay, exact, run
    H, WR, AF, DE, CASE = exact.history, cost.writer, cost.after, delay.delays, exact.Case.__init__; n = {"history": 0, "delay": 0}; left = []
    def history(r, con, w, stream, *a, **k):
        n["history"] += 1
        if n["history"] == 9: w.write([("bug", 1, exact.bug(r, 1), None)]); raise ValueError("planted: one history, the log out of step")
        return H(r, con, w, stream, *a, **k)
    def writer(cl, way, W, workers, *a, **k):
        if way == "with a reader": cost.fresh(cl["logical"], "base_none"); workers.call(0, "follow", "w", W["file"], W["schema"], W["types"], False, "end"); raise ValueError("planted: always, slot and reader left behind")
        return WR(cl, way, W, workers, *a, **k)
    def after(cl, way, k, W, *a, **q):
        if way == "watcher, totals": left.append((cost.fresh(cl, "base_none"), cl.stream("w", cost.Reader(W["schema"]), ["bug"]))); raise ValueError("planted: always, the log still being read")
        return AF(cl, way, k, W, *a, **q)
    def delays(*a, **k):
        n["delay"] += 1
        if n["delay"] == 2: raise TimeoutError("planted: once")
        return DE(*a, **k)
    def case(self, con, sql, cls, *a, **k):
        if k.get("prepare") == "q3": con.query("SELECT nothing FROM bug")
        return CASE(self, con, sql, cls, *a, **k)
    exact.history, cost.writer, cost.after, delay.delays, exact.Case.__init__ = history, writer, after, delays, case
    sys.argv = ["run.py", "out", "--rehearsal", "--data", "data", "--minutes", "9"]; run.main()
''' % (C, os.path.join(C, "exp"))


def test_a_bug_that_is_born_among_the_last_changes(tmp_path):
    """the error of the first run on a server (KeyError 808964: a transaction names a bug that the table of the start does not hold)"""
    import pickle, bugs, run, run_cost, standin, toy
    toy.make(str(tmp_path), 1200, 5000); H = bugs.load(str(tmp_path), "toy"); rows, tx = run_cost.prepare(H, 2000); assert all(t[0] in rows for t in tx if t[1] is not None)      # so the rehearsals before could not show it
    standin.late(str(tmp_path)); H = bugs.load(str(tmp_path), "toy"); assert H.stat["before_opening"] == 0; rows, tx = run_cost.prepare(H, 2000); named = {t[0] for t in tx if t[1] is not None}; lack = named - rows.keys(); assert len(lack) > 20
    with pytest.raises(KeyError): {i: rows[i] for i in named}
    near = run.listed(rows, tx); assert near.keys() == named - lack and all(near[i] == rows[i] for i in near); have = dict(rows)
    for i, b, a, _ in tx: assert have.get(i) == b; have[i] = a          # every change starts from the row that the table holds then
    run.prepare(str(tmp_path), "toy", str(tmp_path / "x"), True); D = pickle.load(open(tmp_path / "x", "rb")); assert len(D["sql"]) == 60 and len(D["near"]) > 20 and D["rows"] == rows


def test_new_helpers_after_an_error(tmp_path):
    """the real processes of workers.py: without a server each order fails and says so; after renew() there are new ones, and no old answer is left in a pipe"""
    pytest.importorskip("psycopg2"); (tmp_path / "w.py").write_text(f"""
import sys; sys.path[:0] = [{C!r}, {os.path.join(C, "exp")!r}]
if __name__ == "__main__":
    import workers
    w = workers.Workers(type("C", (), {{"info": lambda s: ({str(tmp_path)!r}, "none", "logical")}})(), 2); old = [p.pid for _, p in w.all]; w.call(0, "hammer", "busy", 5, 1, 1)
    try: w.result(0, 20)
    except RuntimeError as e: assert "process 0: failed OperationalError" in str(e), e
    w.call(1, "hammer", "busy", 5, 1, 1); w.renew(); new = [p.pid for _, p in w.all]; assert not set(old) & set(new) and not w.all[1][0].poll(0.5); w.close(); assert not any(p.is_alive() for _, p in w.all); print("fine")
"""); x = subprocess.run([sys.executable, "-B", "w.py"], cwd=tmp_path, capture_output=True, text=True, timeout=120); assert x.stdout.strip() == "fine", x.stdout + x.stderr


def test_an_error_costs_only_what_it_touches(tmp_path):
    (tmp_path / "plant.py").write_text(PLANT); (tmp_path / "out").mkdir(); x = subprocess.run([sys.executable, "-B", "plant.py"], cwd=tmp_path, capture_output=True, text=True, timeout=300); assert x.returncode == 1, x.stdout[-3000:] + x.stderr[-3000:]
    r = json.load(open(tmp_path / "out" / "result.json")); P, E = r["parts"], r["errors"]; assert set(E) == {"exact: history 2", "trackers: toy statement 3", "trackers: toy 2 statement 3", "writer: with a reader", "after: watcher, totals, 100 previews", next(k for k in E if k.startswith("delay: "))} and all("planted" in v or "nothing" in v for v in E.values())
    assert list(P) == ["exact", "trackers", "writer", "after", "delay", "load"] and P["exact"]["tally"]["histories"] == 4 and P["exact"]["tally"]["histories, old rows"] == 3 and len(P["writer"]["runs"]) == 20 and len(P["after"]["runs"]) == 38 and len(P["delay"]["runs"]) == 5 and all(t["changes"] == 300 for t in P["trackers"].values())
    assert not any("WRONG" in y["tally"] for y in (P["exact"], *P["trackers"].values())) and not P["after"]["different_notices"] and len(json.load(open(tmp_path / "out" / "lines.json"))["checks"]) > 30 and "ANSWERS: PASS" in x.stdout
