"""cost.py: what the log costs a writer (PLAN.md, part 2) and what a notice costs after the commit (part 4).

Table, previews and transactions are those of the manuscript: the Mozilla tracker before its last 20,000 transactions, which are then written one by one, and open previews whose conditions come from real bulk writes.
Every repetition holds every way once, in an order that a seed has drawn. Every way starts from a fresh copy of the database, made between two checkpoints, and writes the same changes.
"""
import gc
import random
import statistics as st
import time

from common import attempt
from pgoutput import Reader
from pgwatch import Follower, OnServer, RivalHost

clock, cpu = time.perf_counter_ns, time.process_time_ns
WARM = 5                                                      # the first changes fill the caches and are not counted, as in the manuscript


def dml(t, cols, literal):
    """the statement of one transaction of the tracker"""
    i, before, after, ch = t
    if before is None: return f"INSERT INTO bug VALUES ({', '.join(map(literal, (i,) + after))})"
    return "UPDATE bug SET " + ", ".join(f"{cols[c]} = {literal(after[c])}" for c in ch) + f" WHERE id = {i}"


def trigger(cols, old):
    """the triggers of the manuscript in the language of PostgreSQL: each change adds one row to a log table, in the same transaction"""
    c = ["id"] + cols; new, was = (", ".join(f"{v}.{x}" for x in c) for v in ("NEW", "OLD")); nul = ", ".join("NULL" for _ in c); names = ", ".join(c); names_old = ", ".join("old_" + x for x in c)
    add = lambda key, n, nv, o, ov: f"INSERT INTO _log_bug(_key, _new, {names}" + (f", _old, {names_old}" if old else "") + f") VALUES ({key}, {n}, {nv}" + (f", {o}, {ov}" if old else "") + ");"
    return ["CREATE TABLE _log_bug(seq BIGSERIAL PRIMARY KEY, _key INTEGER, _new BOOLEAN, " + ", ".join(f"{x} {'INTEGER' if x == 'id' else 'VARCHAR'}" for x in c) + (", _old BOOLEAN, " + ", ".join(f"old_{x} {'INTEGER' if x == 'id' else 'VARCHAR'}" for x in c) if old else "") + ")",
            f"""CREATE FUNCTION _f_bug() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
IF TG_OP = 'INSERT' THEN {add('NEW.id', 'true', new, 'false', nul)}
ELSIF TG_OP = 'DELETE' THEN {add('OLD.id', 'false', nul, 'true', was)}
ELSIF OLD.id IS NOT DISTINCT FROM NEW.id THEN {add('NEW.id', 'true', new, 'true', was)}
ELSE {add('OLD.id', 'false', nul, 'true', was)} {add('NEW.id', 'true', new, 'false', nul)}
END IF; RETURN NULL; END $$""", "CREATE TRIGGER _t_bug AFTER INSERT OR UPDATE OR DELETE ON bug FOR EACH ROW EXECUTE FUNCTION _f_bug()"]


def fresh(cl, base, full=False):
    """a copy of the database with everything in memory"""
    cl.copy(base, "w"); con = cl.connect("w"); con.do("SELECT pg_prewarm(c.oid::regclass) FROM pg_class AS c WHERE c.relname = 'bug' OR c.oid IN (SELECT i.indexrelid FROM pg_index AS i WHERE i.indrelid = 'bug'::regclass)")
    if full: con.do("ALTER TABLE bug REPLICA IDENTITY FULL")
    return con



# ---- part 2: the writer
# name: (cluster, database, triggers, old rows in the log, reader attached)
WRITER = {"plain log": ("plain", "base_none", None, False, False), "plain log, a second server": ("twin", "base_none", None, False, False), "log for logical decoding": ("logical", "base_none", None, False, False), "with a reader": ("logical", "base_none", None, False, True), "with old rows": ("logical", "base_none", None, True, False),
          "with old rows and a reader": ("logical", "base_none", None, True, True), "triggers": ("plain", "base_none", False, False, False), "triggers, old rows": ("plain", "base_none", True, False, False),
          "one combined index": ("logical", "base_one", None, False, False), "one for each type": ("logical", "base_types100", None, False, False), "one on each column": ("logical", "base_column", None, False, False)}


SLOW = ("plain log", "log for logical decoding", "with a reader", "with old rows", "triggers")      # these are also measured while every commit waits for the disk


def writer(cl, way, W, workers, fast, slow, oncpu, count, check):
    """one replay: first without waiting for the disk (synchronous_commit = off, as SQLite in the manuscript), then a part with the default, which waits for it"""
    name, base, trig, full, reader = WRITER[way]; c = cl[name]; con = fresh(c, base, full); T = W["texts"]
    for s in trigger(W["cols"], trig) if trig is not None else (): con.do(s)
    if reader: workers.call(0, "follow", "w", W["file"], W["schema"], W["types"], full, "end"); workers.result(0, word="ready")
    out = {"way": way}; k = 0
    for part, sync, n in (("off", "off", fast), ("on", "on", slow if way in SLOW else 0)):
        if not n: continue
        con.do("SELECT pg_logical_emit_message(true, 'watch', 'flush')"); con.do(f"SET synchronous_commit = {sync}"); [con.do(s) for s in T[k:k + WARM]]; k += WARM; a = c.position() if count and part == "off" else None; ts = []; add = ts.append; do = con.do; p0 = oncpu(con.pid)
        for s in T[k:k + n]: x = clock(); do(s); add(clock() - x)
        p1 = oncpu(con.pid); k += n; out[part] = {"changes": n, "mean_us": st.mean(ts) / 1e3, "median_us": st.median(ts) / 1e3, "cpu_us": (p1 - p0) / 1e3 / n}
        if a is not None: con.do("SET synchronous_commit = on"); con.do("SELECT pg_logical_emit_message(true, 'watch', 'flush')"); x = c.written(a, c.position()); out["log"] = {key: v / n if isinstance(v, (int, float)) else v for key, v in x.items()}
    if reader:
        con.do("SELECT pg_logical_emit_message(true, 'watch', 'end')"); x = workers.result(0); holds = x.pop("holds"); x["outdated"] = holds.count(False); out["reader"] = x
        if check: x["compared"], x["wrong"] = len(holds), sum(a != p.holds(con) for a, p in zip(holds, W["previews"]))      # in the end the answers are compared with the tables
    con.close()
    if reader: c.unslot("w")
    return out


def writers(cl, W, workers, oncpu, reps=10, fast=8000, slow=300, seconds=540, seed=5, store=None, clean=None):
    """store: gets the results after every repetition; clean: cleans up after a way that has stopped with an error, then the other ways go on"""
    ways = list(WRITER); r = random.Random(seed); runs = []; t0 = time.time(); long = 0.0; bad = {}; done = lambda: {"runs": list(runs), "repetitions": len({x["rep"] for x in runs}), "fast": fast, "slow": slow, "failed": dict(bad), "seconds": round(time.time() - t0, 1)}
    for rep in range(reps):
        t = time.time(); r.shuffle(ways)
        if rep and seconds - (t - t0) < 1.1 * long: print("no time for another repetition after", rep, flush=True); break
        for i, w in enumerate(ways):
            x = attempt(lambda: writer(cl, w, W, workers, fast, slow, oncpu, count=rep < 3, check=rep == 0 or w in bad), w, bad, clean)
            if x is not None: x.update(rep=rep, place=i); runs.append(x)
        long = max(long, time.time() - t); print("writer, repetition", rep, "|", ", ".join(f"{x['way']} {x['off']['mean_us']:.1f}" for x in sorted(runs, key=lambda x: x["way"]) if x["rep"] == rep), "us", round(time.time() - t0, 1), "s", flush=True); store(done()) if store else None
    return done()


# ---- part 4: after the commit
# name: (database, what, changes between two looks)
AFTER = {"watcher": ("base_none", "watch", 1), "watcher, the server evaluates": ("base_none", "ask", 1), "watcher, every 10": ("base_none", "watch", 10), "watcher, every 100": ("base_none", "watch", 100), "watcher, every 1000": ("base_none", "watch", 1000), "watcher, totals": ("base_none", "totals", 1),
         "touched, none": ("base_none", "touched", 1), "touched, one": ("base_one", "touched", 1), "touched, column": ("base_column", "touched", 1), "touched, types": ("base_types", "touched", 1),
         "all, none": ("base_none", "all", 1), "all, one": ("base_one", "all", 1), "all, types": ("base_types", "all", 1), "all in one statement, one": ("base_one", "union", 1), "all in one statement, types": ("base_types", "union", 1)}
STEPS = {100: {"watcher": 8000, "watcher, the server evaluates": 2000, "watcher, every 10": 8000, "watcher, every 100": 8000, "watcher, every 1000": 8000, "watcher, totals": 1000, "touched, none": 8000, "touched, one": 8000, "touched, column": 8000, "touched, types": 8000,
               "all, none": 1, "all, one": 10, "all, types": 40, "all in one statement, one": 10, "all in one statement, types": 40},
         1000: {"watcher": 600, "touched, one": 600, "touched, types": 600, "all, types": 5, "all in one statement, types": 5}}       # counted changes; those of the manuscript where the manuscript has them


def warm_up(way):
    """changes that are written and judged first and not counted: the first look, or five looks after every change; one run of all previews without an index takes seconds, there nothing goes before"""
    return 0 if way == "all, none" else 1 if way.startswith("all") else max(WARM, AFTER[way][2])


def after(cl, way, n, W, Rival, oncpu, scale=1.0):
    """one replay. A way that reads the log waits for the transaction that was just committed, judges it, and only then the next one is written.
    Counted: the time from the answer of the server to the writer until the answer for all previews is known, and the processor time of everyone who works for it: this process, the sender of the log, and the server process that answers queries"""
    base, what, every = AFTER[way]; base = base + str(n) if base == "base_types" else base; full = what == "totals"; con = fresh(cl, base, full); con.do("SET synchronous_commit = on"); P = W["previews"][:n]; T = W["texts"]; steps = max(1, int(scale * STEPS[n][way])); warm = warm_up(way)
    ask = cl.connect("w"); f = stream = None; told = []; took, own = [], 0; looks = 0
    if what in ("all", "union", "touched"):
        for i, p in enumerate(P if what != "union" else ()): ask.do(f"PREPARE q{i} AS {p.sql}"); ask.do(f"EXPLAIN EXECUTE q{i}")      # the plans are made before anything is counted
    if what == "union":
        ask.do("PREPARE u AS " + " UNION ALL ".join(f"SELECT {i} AS p, bug.id, ROW({', '.join(p.parts[0].exprs)})::text AS x FROM bug AS bug WHERE {p.parts[0].where}" for i, p in enumerate(P)))
        def group(rows):
            g = [{} for _ in P]
            for i, k, x in rows: g[i][k] = x
            return g
        shown = group(ask.query("EXECUTE u")); now = [True] * n
    if what == "all": now = [True] * n
    if what in ("watch", "ask", "totals", "touched"):
        f = Follower(W["schema"], W["types"], old=full, ask=ask.query if what == "ask" else None, prepare=ask.do if what == "ask" else None, watch=Rival(RivalHost(W["schema"], W["types"], ask.query)) if what == "touched" else None)
        for i, p in enumerate(P):
            f.add(i, None, p.parts, ready=p.ready)
            if what == "touched": f.watch.full[i] = (OnServer(f"EXECUTE q{i}"), p.parts[0].shown)
        stream = cl.stream("w", Reader(W["schema"]), ["bug"]); f.step()
    gc.collect(); gc.freeze(); marks = None; k = done = 0; pid = [x.pid for x in (stream, ask) if x is not None]
    while done < steps:
        batch = min(every, warm - k if k < warm else steps - done)
        if k >= warm and marks is None: marks = [oncpu(p) for p in pid]
        for t in T[k:k + batch]: con.do(t)
        x, c = clock(), cpu(); said = {}
        if what in ("watch", "ask", "totals", "touched"):
            for _ in range(batch):
                tx = stream.next(20)
                if tx is None: raise TimeoutError("the log was silent for 20 s after a commit")
                f.take(tx)
            said = f.step()
        elif what == "all":
            for i, p in enumerate(P):
                v = {r[0]: tuple(r[1:]) for r in ask.query(f"EXECUTE q{i}")} == p.parts[0].shown
                if v != now[i]: now[i] = said[i] = v
        else:
            for i, g in enumerate(group(ask.query("EXECUTE u"))):
                v = g == shown[i]
                if v != now[i]: now[i] = said[i] = v
        c, x = cpu() - c, clock() - x; first = k < warm; k += batch; told += [(k - 1, i, bool(v)) for i, v in sorted(said.items())]
        if not first: took.append(x); own += c; done += batch; looks += 1
    used = dict(zip([w for w, y in (("sender", stream), ("server", ask)) if y is not None], [oncpu(p) - m for p, m in zip(pid, marks)])); s = sorted(took); per = lambda ns: ns / 1e3 / done
    out = {"way": way, "previews": n, "changes": done, "looks": looks, "reruns": getattr(f.watch, "again", 0) if f else 0, "mean_us": per(sum(took)), "median_us": st.median(took) / 1e3 * looks / done, "p99_us": s[min(len(s) - 1, int(0.99 * len(s)))] / 1e3, "look_us": sum(took) / 1e3 / looks,
           "cpu_here_us": per(own), "cpu_sender_us": per(used.get("sender", 0)), "cpu_server_us": per(used.get("server", 0)), "told": told}
    out["cpu_us"] = out["cpu_here_us"] + out["cpu_sender_us"] + out["cpu_server_us"]
    if stream is not None: stream.close()
    ask.close(); con.close()
    if stream is not None: cl.unslot("w")
    return out


def afters(cl, W, Rival, oncpu, reps=10, seconds=600, seed=6, scale=1.0, sizes=(100, 1000), store=None, clean=None):
    r = random.Random(seed); runs = []; t0 = time.time(); long = 0.0; bad = {}; done = lambda: {"runs": list(runs), "repetitions": len({x["rep"] for x in runs}), "different_notices": different(runs), "failed": dict(bad), "seconds": round(time.time() - t0, 1)}
    for rep in range(reps):
        t = time.time(); ways = [(n, w) for n in sizes for w in STEPS[n]]; r.shuffle(ways)
        if rep and seconds - (t - t0) < 1.1 * long: print("no time for another repetition after", rep, flush=True); break
        for i, (n, w) in enumerate(ways):
            x = attempt(lambda: after(cl, w, n, W, Rival, oncpu, scale), f"{w}, {n} previews", bad, clean)
            if x is not None: x.update(rep=rep, place=i); runs.append(x)
        long = max(long, time.time() - t); print("after the commit, repetition", rep, "|", ", ".join(f"{x['way']} [{x['previews']}] {x['look_us']:.0f}/{x['cpu_us'] * x['changes'] / x['looks']:.0f}" for x in sorted(runs, key=lambda x: (x["previews"], x["way"])) if x["rep"] == rep), "us for a look, time/processor", round(time.time() - t0, 1), "s", flush=True); store(done()) if store else None
    return done()


def different(runs):
    """settings in which two ways that look after every change sent different notices; short replays are compared as far as they go"""
    bad = []
    for n in {x["previews"] for x in runs}:
        v = [x for x in runs if x["previews"] == n and AFTER[x["way"]][2] == 1]; full = max(v, key=lambda x: x["changes"], default=None); end = lambda x: x["changes"] + warm_up(x["way"])
        bad += [(x["way"], n, x["rep"]) for x in v if x["told"] != [t for t in full["told"] if t[0] < end(x)]]
    return bad
