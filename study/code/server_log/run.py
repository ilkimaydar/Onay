"""run.py: the whole measurement in one call (PLAN.md). In our Colab machine it starts two PostgreSQL clusters, on every other machine only the rehearsal with the stand-in is possible.

Usage: python3 -B run.py OUTDIR [--rehearsal [--real-data]] [--minutes 41] [--parts exact,trackers,writer,after,delay,load] [--data data]
Everything is written into OUTDIR/result.json after every repetition, so that a stop costs only the repetition that was running. A way that stops with an error is named, the server is cleaned up, and everything else goes on.
--real-data: the rehearsal without a server takes the real trackers from DATA/v02 in the place of the invented one.
"""
import argparse
import hashlib
import json
import multiprocessing as mp
import os
import pickle
import signal
import sqlite3
import statistics as st
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "exp")]
import cost
import delay
import exact
import server
import standin
import workers
from common import attempt, literal
from pgoutput import NOT_LOGGED, UNCHANGED, Reader
from pgwatch import PgPlan, here

T0 = time.time()
say = lambda *a: print(f"{time.time() - T0:7.1f} s", *a, flush=True)


class Preview:
    """an open preview of the tracker: what was shown, the query, and the parts for the evaluation in the watcher"""

    def __init__(self, parts): self.parts, self.ready, self.sql = parts, here(parts), parts[0].select("bug")
    def holds(self, con): return {r[0]: tuple(r[1:]) for r in con.query(self.sql)} == self.parts[0].shown


# ---- the data of the manuscript
def prepare(folder, tracker, out, toy):
    """table, last changes and statements of one tracker; the first thousand statements are those of the manuscript (same program, same seed)"""
    import bugs
    import run_cost
    H = bugs.load(folder, tracker); rows, tx = run_cost.prepare(H, 2000 if toy else 20000); bulk = bugs.statements(H, bugs.mine(H)); bugs.mine, bugs.statements = (lambda H: None), (lambda H, W: bulk)      # the bulk writes are looked for only once
    sql = run_cost.statements(H, rows, 60 if toy else 1000, 1); near = listed(rows, tx[:2000]); close = run_cost.statements(H, near, 150 if toy else 400, 2)
    with open(out, "wb") as f: pickle.dump({"rows": rows, "tx": tx, "sql": sql, "near": close, "values": [len({r[i] for r in rows.values()}) for i in range(len(bugs.COLS))]}, f)


def listed(rows, tx):
    """the rows of the table as it stands that these transactions change. A bug that is born among them has no row there yet, so no statement can take its constants from it: about every third changed bug of Mozilla and nearly every second one of Eclipse"""
    return {i: rows[i] for i in sorted({t[0] for t in tx if t[1] is not None}) if i in rows}


def base(cl, rows, cols, indexes, prefix="base"):
    """the databases that every repetition copies: base_none and one more for each choice of indexes"""
    esc = lambda x: x.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r"); seconds = {}; t = time.time()
    first = prefix + "_none"; cl.create(first); con = cl.connect(first); con.do("CREATE EXTENSION pg_prewarm"); con.do("CREATE TABLE bug(id INTEGER PRIMARY KEY, " + ", ".join(f"{c} VARCHAR" for c in cols) + ")")
    con.load("bug", [f"{i}\t" + "\t".join(map(esc, r)) + "\n" for i, r in rows.items()]); con.do("VACUUM (FREEZE, ANALYZE) bug"); con.close(); seconds["none"] = round(time.time() - t, 1)
    for name, idx in indexes.items():
        t = time.time(); cl.copy(first, f"{prefix}_{name}"); con = cl.connect(f"{prefix}_{name}")
        for i, cs in enumerate(idx): con.do(f"CREATE INDEX c_{i} ON bug({', '.join(cs)})")
        con.do("VACUUM (FREEZE, ANALYZE) bug"); con.close(); seconds[name] = round(time.time() - t, 1)
    return seconds


def preflight(cl, oncpu, real):
    """every call that only a server can answer, once, with the expected result, before anything is measured"""
    schema = {"probe": ("id", ["id", "a", "body"])}; ok = []; cl.create("probe"); con = cl.connect("probe"); con.do("CREATE TABLE probe(id INTEGER PRIMARY KEY, a VARCHAR, body TEXT)"); con.do("ALTER TABLE probe ALTER COLUMN body SET STORAGE EXTERNAL"); long = "z" * 3000
    con.load("probe", ["1\tone\t\\N\n", "2\ttwo\tshort\n"]); s = cl.stream("probe", Reader(schema), ["probe"]); s.keep = []

    def check(name, got, want):
        ok.append([name, got == want]); say("check", name, "ok" if got == want else f"NOT OK: {got!r} instead of {want!r}")
        if got != want: raise RuntimeError(f"check failed: {name}")

    def changes(*sql):
        con.do("BEGIN; " + "; ".join(sql) + "; COMMIT"); x = s.next(20)
        if x is None: raise TimeoutError("the first transaction did not arrive")
        return [tuple(c) for c in x.changes]
    a = cl.position(); c0 = oncpu(s.pid) if real else 0
    check("insert, with a quote, a backslash and letters outside ASCII", changes(f"INSERT INTO probe VALUES (3, {literal(chr(39) + chr(92) + 'ü数')}, {literal(long)})"), [("probe", 3, (3, chr(39) + chr(92) + "ü数", long), None)])
    check("update without old row, long value left out", changes("UPDATE probe SET a = 'x' WHERE id = 3"), [("probe", 3, (3, "x", UNCHANGED), NOT_LOGGED)])
    check("changed key", changes("UPDATE probe SET id = 4 WHERE id = 1"), [("probe", 1, None, NOT_LOGGED), ("probe", 4, (4, "one", None), None)])
    check("deletion", changes("DELETE FROM probe WHERE id = 4"), [("probe", 4, None, NOT_LOGGED)]); con.do("ALTER TABLE probe REPLICA IDENTITY FULL")
    check("update with old row, long value known", changes("UPDATE probe SET a = 'y' WHERE id = 3"), [("probe", 3, (3, "y", long), (3, "x", long))])
    check("deletion with old row", changes("DELETE FROM probe WHERE id = 2"), [("probe", 2, None, (2, "two", "short"))])
    check("emptied table", changes("TRUNCATE probe"), [("probe", None, None, NOT_LOGGED)])
    con.do("SELECT pg_logical_emit_message(true, 'watch', 'here')"); x = s.next(20); check("mark in the log", x and (x.marks, x.changes), ([("watch", "here")], []))
    con.do("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"); snap = con.query("SELECT pg_current_snapshot()::text")[0][0]; con.do("COMMIT"); from pgoutput import Snapshot; check("a snapshot sees the transaction that was answered before", Snapshot(snap).sees(x.xid), True)
    check("no transaction arrives when nobody writes", s.next(0.3), None); xid = con.query("INSERT INTO probe VALUES (9, 'n', NULL); SELECT pg_current_xact_id()::text")[0][0]; x = s.next(20); check("number of the transaction at the writer and in the log", int(xid) & 0xFFFFFFFF, x.xid)
    late = time.time() - x.time / 1e6; check("clock of the commit", 0 <= late < 5, True); con.do("PREPARE q(integer[], varchar[]) AS SELECT u.id, (u.a = 'k') FROM unnest($1, $2) AS u(id, a)"); check("rows sent as arrays", con.query("EXECUTE q(%s::integer[], %s::varchar[])", [[5, 6], ["k", None]]), [(5, True), (6, None)])
    if real:
        con.do("SELECT pg_logical_emit_message(true, 'watch', 'flush')"); w = cl.written(a, cl.position()); check("bytes of the log, records and page images", all(w.get(k, -1) >= 0 for k in ("bytes", "records", "record_bytes", "page_bytes")) and w["bytes"] > 0, True); say("log of the checks", w)
        check("processor time of the sender", oncpu(s.pid) >= c0 + server.FINE, True); say("processor times are counted in", "nanoseconds" if server.FINE else "clock ticks of 10 milliseconds")
        cl.flush(False); cl.flush(True); check("fsync off and on again", cl.admin.query("SHOW fsync")[0][0], "on"); s.done()
        t = []
        for i in range(200): x = time.perf_counter(); con.do(f"UPDATE probe SET a = 'f{i}' WHERE id = 9"); t.append((time.perf_counter() - x) * 1e3)
        say("commit that waits for the disk, median of 200:", round(st.median(t), 2), "ms"); ok.append(["commit_ms", st.median(t)]); [s.next(20) for _ in range(200)]
    s.close(); con.close(); cl.unslot("probe"); cl.copy("probe", "w"); c = cl.connect("w"); check("copy of a database", len(c.query("SELECT id FROM probe")), 1); c.close()
    left = cl.stream("probe", Reader(schema), ["probe"]), cl.connect("probe"); cl.clean(); n = cl.stream("probe", Reader(schema), ["probe"]); c = cl.connect("probe"); c.do("INSERT INTO probe VALUES (77, 'after', NULL)"); x = n.next(20); check("a new start after an error, with an old reader and an old connection still there", x and [y.key for y in x.changes], [77]); n.close(); c.close(); cl.unslot("probe"); del left
    return ok, s.keep[:60]


def slim(x):
    """the lists of notices are stored once for each setting and as a checksum in every run"""
    lists, runs = {}, []
    for y in x["runs"]: lists.setdefault(f"{y['way']}|{y['previews']}", y["told"]); runs.append({**y, "notices": len(y["told"]), "told": hashlib.sha256(repr(y["told"]).encode()).hexdigest()[:12]})
    return {**x, "runs": runs, "notices": lists}


class Stop(BaseException):
    """the clock of the run has ended"""


def main():
    p = argparse.ArgumentParser(); p.add_argument("out"); p.add_argument("--rehearsal", action="store_true"); p.add_argument("--real-data", action="store_true"); p.add_argument("--minutes", type=float, default=41); p.add_argument("--parts", default="exact,trackers,writer,after,delay,load"); p.add_argument("--data", default="data"); p.add_argument("--root", default="/content/pg_CP5-60_server_log_" + time.strftime("%H%M%S", time.gmtime()))
    a = p.parse_args(); os.makedirs(a.out, exist_ok=True); real = not a.rehearsal; toy = a.rehearsal and not a.real_data; small = a.rehearsal; left = lambda: 60 * a.minutes - (time.time() - T0)
    if real and server.locks(): sys.exit("HELD: no server is started. " + "; ".join(server.locks()))
    kind = server if real else standin; oncpu = kind.oncpu; import sqlglot; import bugs; from run_combined import design, shape; from run_rival import Touched
    try: import psycopg2; client = psycopg2.__version__
    except ImportError: client = None
    res = {"job": "CP5-60c_server_log", "rehearsal": small, "go": os.environ.get("PGLOG_GO"), "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "code_sha256": code_hash(), "plan_sha256": sha(os.path.join(HERE, "PLAN.md")) or sha(os.path.join(HERE, "..", "PLAN.md")), "cpu": next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), ""), "threads": os.cpu_count(), "processor_clock": "nanoseconds" if server.FINE else "ticks",
           "ram_GB": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30, 1), "versions": {"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "sqlglot": sqlglot.__version__, "psycopg2": client}, "conf": server.CONF, "clusters": {}, "parts": {}, "errors": {}}

    def save(): res["seconds"] = round(time.time() - T0, 1); json.dump(res, open(os.path.join(a.out, "result.json.new"), "w"), separators=(",", ":"), default=str); os.replace(os.path.join(a.out, "result.json.new"), os.path.join(a.out, "result.json"))

    def part(name, need, f):
        """one part; an error or a lack of time costs only this part"""
        if name not in a.parts.split(","): return
        if left() < need * (0 if small else 1): res["errors"][name] = f"not started: {left():.0f} s left, {need} s needed"; say("PART", name, res["errors"][name]); save(); return
        say("PART", name, "begins, load", os.getloadavg()); t = time.time(); e = None
        try: keep(name, f())
        except Exception: e = traceback.format_exc()[-3000:]      # what the part had finished before is kept
        if e: res["errors"][name] = e; say("PART", name, "FAILED:", e.strip().splitlines()[-1]); print(e, *[c.tail(1500) for c in cl.values()], flush=True); clean()
        say("PART", name, "ends after", round(time.time() - t, 1), "s, load", os.getloadavg()); save()

    def keep(name, x):
        """stores what a part has finished so far, and names what has stopped with an error"""
        res["parts"][name] = x
        for k, v in [*x.get("failed", {}).items()] if "failed" in x else [(f"{t} {k}", v) for t, y in x.items() if isinstance(y, dict) for k, v in y.get("failed", {}).items()]: res["errors"][f"{name}: {k}"] = v[-1]
        save()

    def clean():
        """after an error: no old connection, no old slot, new helpers"""
        try: [c.clean() for c in cl.values()]; crew.renew() if crew else None
        except Exception: res["errors"]["cleaning up"] = traceback.format_exc()[-2000:]; print(res["errors"]["cleaning up"], flush=True)

    def ring(*_): raise Stop
    signal.signal(signal.SIGALRM, ring); signal.signal(signal.SIGTERM, ring); signal.alarm(int(60 * a.minutes)); cl = {}; crew = None; trackers = ["toy", "toy"] if toy else ["mozilla", "eclipse"]
    try:
        s = standin.Cluster("", "self", "logical"); s.create("small"); c = s.connect("small"); exact.tables(c); x = exact.random_histories(s, 6, 60, seed=3, block=1)[0]["tally"]; res["self_check"] = {"wrong": x.get("WRONG", 0), "compared": sum(v for k, v in x.items() if k.endswith("compared"))}; say("self-check without a server", res["self_check"])
        if x.get("WRONG"): raise RuntimeError("the programs give wrong answers on this machine even without a server")
        # the data are prepared in two other processes while the first part, which measures no times, is running
        if toy: import toy as invented; invented.make(a.data, 3000, 8000); standin.late(a.data)
        else: res["data"] = {"commit": bugs.COMMIT, "sha256": bugs.fetch(a.data)}; say("data fetched")
        ctx = mp.get_context("spawn"); files = [os.path.join(a.data, f"{i}_{t}.pickle") for i, t in enumerate(trackers)]; ps = [ctx.Process(target=prepare, args=(a.data, t, f, toy)) for t, f in zip(trackers, files)]; [x.start() for x in ps]
        for level, name in (("replica", "plain"), ("replica", "twin"), ("logical", "logical")): cl[name] = kind.Cluster(a.root, name, level); res["clusters"][name] = cl[name].start(); say("cluster", name, res["clusters"][name])
        L = cl["logical"]; res["checks"], lines = preflight(L, oncpu, real); L.flush(False); L.create("small"); c = L.connect("small"); exact.tables(c); c.close()

        def random_part():
            def store(x, some): keep("exact", x); recorded(some)
            r, some = exact.random_histories(L, 8 if small else 2000, 60 if small else 200, block=2 if small else 25, store=store, clean=clean); recorded(some); return r

        def recorded(some=()): json.dump({"note": "messages of pgoutput as the server sent them, hexadecimal; schema of the tables: exact.SCHEMA, for the first ones run.preflight", "checks": [b.hex() for b in lines], "histories": [b.hex() for b in some[:900]]}, open(os.path.join(a.out, "lines.json"), "w"))
        recorded(); part("exact", 240, random_part); [x.join() for x in ps]
        if ps[0].exitcode: raise RuntimeError(f"the data of {trackers[0]} could not be prepared")
        if ps[1].exitcode: res["errors"]["data of " + trackers[1]] = "could not be prepared, see the output"
        D = pickle.load(open(files[0], "rb")); cols = bugs.COLS; schema = {"bug": ("id", ["id"] + cols)}; types = {"bug": dict({"id": "INTEGER"}, **{c: "VARCHAR" for c in cols})}; distinct = dict(zip(cols, D["values"])); say("tracker", trackers[0], len(D["rows"]), "rows", len(D["tx"]), "transactions", len(D["sql"]), "statements")
        idx = {"one": design("one", D["sql"][:100], distinct), "column": design("column", D["sql"], distinct), "types100": design("types", D["sql"][:100], distinct), "types1000": design("types", D["sql"], distinct)}; res["indexes"] = {k: v if k != "column" else len(v) for k, v in idx.items()}; res["types"] = {n: len({shape(x)[0] for x in D["sql"][:n]}) for n in (100, 1000)}
        res["base_seconds"] = {"plain": base(cl["plain"], D["rows"], cols, {}), "twin": base(cl["twin"], D["rows"], cols, {}), "logical": base(L, D["rows"], cols, idx)}; con = L.connect("base_types1000"); P = []
        for s in D["sql"]: _, parts = PgPlan(s, schema).preview(con.query); P.append(Preview(parts))
        con.close(); say("databases", res["base_seconds"], "previews", len(P), "rows listed, median", st.median(len(p.parts[0].shown) for p in P)); res["data"] = {**res.get("data", {}), "rows": len(D["rows"]), "transactions": len(D["tx"]), "previews": len(P), "rows_listed_median": [st.median(len(p.parts[0].shown) for p in P[:n]) for n in (100, 1000)]}
        if real: res["plans"] = {k: ways(L, "base_" + k, P[:1000 if k == "types1000" else 100]) for k in ("none", *idx)}; say("plans", res["plans"])
        W = {"tx": D["tx"], "texts": [cost.dml(t, cols, literal) for t in D["tx"]], "cols": cols, "schema": schema, "types": types, "previews": P, "file": os.path.abspath(os.path.join(a.data, "previews.pickle"))}; pickle.dump([(p.parts, p.ready) for p in P[:100]], open(W["file"], "wb")); del D["rows"]; crew = (workers.Workers if real else workers.Inline)(L, 4); save()
        k = dict(reps=2) if small else {}; cap = lambda most, rest: most if small else min(most, left() - rest); each = lambda name: dict(store=lambda x: keep(name, x), clean=clean)      # cap: seconds for a part, so that enough is left for the later ones

        def after_part(): return slim(cost.afters(L, W, Touched, oncpu, seconds=cap(900, 320), scale=0.01 if small else 1.0, store=lambda x: keep("after", slim(x)), clean=clean, **k))

        def tracker_part():
            out, bad = {}, {}; one = lambda name, *x, **y: exact.tracker(L, *x, lambda con, t: con.do(cost.dml(t, cols, literal)), schema, types, seconds=100, store=lambda z: keep("trackers", {**out, name: z}), clean=clean, **y, **(dict(changes=300, each=2) if small else {}))

            def second():
                E = pickle.load(open(files[1], "rb")); base(L, E["rows"], cols, {"types": design("types", E["sql"], dict(zip(cols, E["values"])))}, "second"); return one(trackers[1] + " 2" * toy, "second_types", E["near"], E["tx"], seed=2)
            for name, f in ((trackers[0], lambda: one(trackers[0], "base_types1000", D["near"], D["tx"])), (trackers[1] + " 2" * toy, second)):
                if name.startswith(trackers[1]) and ps[1].exitcode and not toy: continue
                x = attempt(f, name, bad, clean)
                if x is not None: out[name] = x; keep("trackers", dict(out)); say("tracker", name, x["tally"])
                else: res["errors"][f"trackers: {name}"] = bad[name][-1]; out.update({name: res["parts"].get("trackers", {}).get(name)} if name in res["parts"].get("trackers", {}) else {})
            return out
        part("trackers", 150, tracker_part); del D["near"]
        L.flush(True); os.sync(); part("writer", 300, lambda: cost.writers(cl, W, crew, oncpu, seconds=cap(540, 900), **each("writer"), **(dict(fast=100, slow=20, reps=2) if small else {})))
        L.flush(False); part("after", 500, after_part)
        L.flush(True); os.sync(); part("delay", 120, lambda: delay.all_delays(L, W, crew, oncpu, seconds=cap(260, 60), **each("delay"), **(dict(length=1.0, reps=2) if small else {})))
        part("load", 50, lambda: delay.load(L, crew, 3, seconds=1 if small else 30, **(dict(rows=200, owners=20) if small else {})))
    except Exception: res["errors"]["course"] = traceback.format_exc()[-3000:]; say("STOPPED outside the parts"); print(res["errors"]["course"], *[c.tail(1500) for c in cl.values()], flush=True)
    except Stop: res["errors"]["clock"] = "the clock ended the run"; say("the clock ended the run")
    finally:
        signal.alarm(0)
        if crew: crew.close()
        for c in cl.values():
            try: c.stop(); res.setdefault("server_log", {})[c.name] = c.tail(4000)
            except Exception as e: res["errors"]["stop " + c.name] = str(e)
        say("servers stopped"); save()
    import evaluate
    ok = evaluate.show(res); say("errors:", list(res["errors"]) or "none"); sys.exit(0 if ok and not res["errors"] else 1)


def ways(cl, db, P):
    """how the server runs the queries of the previews: with an index or over the whole table"""
    con = cl.connect(db); n = {"index": 0, "whole table": 0}
    for p in P: n["whole table" if "Seq Scan" in " ".join(r[0] for r in con.query("EXPLAIN " + p.sql)) else "index"] += 1
    con.close(); return n


def sha(path): return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else None


def code_hash():
    """one checksum over all programs of this folder"""
    h = hashlib.sha256()
    for d, ds, fs in sorted(os.walk(HERE)):
        ds[:] = sorted(x for x in ds if x in ("watch", "exp"))
        for f in sorted(fs):
            if f.endswith(".py"): h.update(f.encode() + open(os.path.join(d, f), "rb").read())
    return h.hexdigest()


if __name__ == "__main__":
    main()
