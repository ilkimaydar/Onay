"""delay.py: how long after the commit the notice comes (PLAN.md, part 3), and previews that are taken while others write at full speed (part 1c)."""
import collections
import random
import time

from common import attempt, literal
from cost import dml, fresh
from pgoutput import Reader
from pgwatch import Follower, PgPlan


def program(W, n, rate, seconds, seed):
    """what the two writers send: at random moments with this rate in total; nine of ten are the next changes of the tracker, one of ten changes a listed bug of a preview or changes it back.
    The changes of one bug stay with one writer, so their order stays, too"""
    r = random.Random(seed); at = 0.0; out = ([], []); k = 0; turn = {}; P = W["previews"][:n]; busy = {t[0] for t in W["tx"][:int(rate * seconds * 2) + 100]}; pick = [i for i, p in enumerate(P) if any(b not in busy for b in p.parts[0].shown)]
    while True:
        at += r.expovariate(rate)
        if at > seconds: return out
        if r.random() < 0.1:
            i = r.choice(pick); p = P[i].parts[0]; b = next(b for b in p.shown if b not in busy); c = "status" if "status" in p.names else p.names[0]; turn[b, c] = not turn.get((b, c), False); was = p.shown[b][p.names.index(c)]; sql = f"UPDATE bug SET {c} = {literal('AWAY' if turn[b, c] else was)} WHERE id = {b}"
        else: t = W["tx"][k]; k += 1; b, sql = t[0], dml(t, W["cols"], literal)
        out[b % 2].append((at, sql))


def delays(cl, W, workers, oncpu, n, rate, seconds, rep, check=False):
    """one repetition with n open previews; check: in the end the answers are compared with the tables"""
    fresh(cl, "base_none").close(); f = Follower(W["schema"], W["types"]); stream = cl.stream("w", Reader(W["schema"]), ["bug"]); send = program(W, n, rate, seconds, 1000 * n + 10 * rep + (rate > 100))
    for i, p in enumerate(W["previews"][:n]): f.add(i, None, p.parts, ready=p.ready)
    f.step(); start = time.time() + 0.3; [workers.call(i, "write", "w", x, start) for i, x in enumerate(send)]; seen = {}; now = time.time_ns
    for _ in range(sum(map(len, send))):
        tx = stream.next(20)
        if tx is None: raise TimeoutError("the log was silent for 20 s")
        a = now(); f.take(tx); said = f.step(); seen[tx.xid] = (tx.time * 1000, a, now(), len(said))
    ack = {x: (a, b) for i in range(len(send)) for x, a, b in workers.result(i)}; stream.close(); cl.unslot("w")
    if ack.keys() != seen.keys(): raise RuntimeError("the numbers of the transactions differ between the writers and the log")
    con = cl.connect("w"); wrong = sum(f.holds(i) != p.holds(con) for i, p in enumerate(W["previews"][:min(n, 100)])) if check else None; con.close(); q = lambda xs, z: sorted(xs)[min(len(xs) - 1, int(z * len(xs)))] / 1e6
    said = [x for x, v in seen.items() if v[3]]; part = lambda xs, g: {"median": q([g(x) for x in xs], 0.5), "p95": q([g(x) for x in xs], 0.95), "highest": q([g(x) for x in xs], 1)}
    return {"previews": n, "rate": rate, "rep": rep, "changes": len(seen), "notices": len(said), "wrong": wrong, "notice_after_commit_ms": part(said, lambda x: seen[x][2] - seen[x][0]), "notice_after_answer_ms": part(said, lambda x: seen[x][2] - ack[x][1]), "every_change_after_commit_ms": part(seen, lambda x: seen[x][2] - seen[x][0]),
            "judging_ms": part(seen, lambda x: seen[x][2] - seen[x][1]), "commit_takes_ms": part(seen, lambda x: ack[x][1] - ack[x][0])}


def all_delays(cl, W, workers, oncpu, reps=10, seconds=200, length=6.0, settings=((100, 50), (100, 200), (1000, 50)), seed=7, store=None, clean=None):
    r = random.Random(seed); runs = []; t0 = time.time(); long = 0.0; bad = {}; done = lambda: {"runs": list(runs), "repetitions": len({x["rep"] for x in runs}), "failed": dict(bad), "seconds": round(time.time() - t0, 1)}
    for rep in range(reps):
        t = time.time(); order = list(settings); r.shuffle(order)
        if rep and seconds - (t - t0) < 1.1 * long: print("no time for another repetition after", rep, flush=True); break
        for n, rate in order:
            k = f"{n} previews, {rate} changes per second"; x = attempt(lambda: delays(cl, W, workers, oncpu, n, rate, length, rep, check=rep == 0 or k in bad), k, bad, clean)
            if x is not None: runs.append(x)
        long = max(long, time.time() - t); print("delay, repetition", rep, "|", ", ".join(f"{x['previews']} previews, {x['rate']}/s: {x['notice_after_commit_ms']['median']:.2f}/{x['notice_after_commit_ms']['p95']:.2f}" for x in sorted(runs, key=lambda x: (x["previews"], x["rate"])) if x["rep"] == rep), "ms, median/95th percentile", round(time.time() - t0, 1), "s", flush=True); store(done()) if store else None
    return done()


# ---- part 1c
JOB = {"job": ("id", ["id", "owner", "n"])}; JOBT = {"job": {"id": "INTEGER", "owner": "VARCHAR", "n": "INTEGER"}}


def load(cl, workers, count, seconds=30, rows=2000, owners=100, seed=1):
    """Several writers raise the number n of random rows without a pause. Each open preview lists the rows of one owner with n, so a change of a listed row makes it outdated for good. Then two things happen at once:
    the preview query runs again on the table, as the strongest rival would do it, and the preview is taken anew, while the writers go on. Counted are
    - previews for which a transaction stood in the log before their snapshot saw it: without the rule on the numbers of transactions the watcher would have lost it;
    - new runs of the query that did not see the change yet that caused them"""
    cl.create("busy"); con = cl.connect("busy"); con.do("CREATE TABLE job(id INTEGER PRIMARY KEY, owner VARCHAR, n INTEGER)"); con.load("job", [f"{i}\to{i % owners}\t0\n" for i in range(1, rows + 1)]); con.do("CREATE INDEX o ON job(owner)"); con.do("ANALYZE job"); con.do("SET synchronous_commit = on")
    stream = cl.stream("busy", Reader(JOB), ["job"]); f = Follower(JOB, JOBT, keep=2000); P = [PgPlan(f"UPDATE job SET n = n + 1 WHERE owner = 'o{i}'", JOB) for i in range(owners)]; shown = {}; c = collections.Counter()
    for i, p in enumerate(P): shown[i], _ = f.open(i, p, con, stream)
    q = [f.server[i][0].select("job") for i in range(owners)]; first = f.hidden; [workers.call(w, "hammer", "busy", rows, seconds, seed * 100 + w) for w in range(count)]; todo = collections.OrderedDict(); t0 = time.time(); stop = t0 + seconds
    while time.time() < stop:
        tx = stream.next(0.2); n = 0
        while tx is not None: f.take(tx); n += 1; tx = stream.next(0) if n < 100 else None
        c["transactions judged in groups"] += n; todo.update((i, 1) for i, v in f.step().items() if not v)
        while todo and time.time() < stop:
            i, _ = todo.popitem(last=False)
            if f.holds(i): raise RuntimeError("a preview that was outdated for good holds again")
            again = con.query(q[i]); c["runs again"] += 1; c["runs again that did not see the change"] += sorted(again) == sorted(shown[i]); f.drop(i); shown[i], said = f.open(i, P[i], con, stream); c["previews taken"] += 1
            todo.update((j, 1) for j, v in said.items() if not v)
            if not f.holds(i): todo[i] = 1
    wrote = sum(workers.result(w) for w in range(count)); con.do("SELECT pg_logical_emit_message(true, 'watch', 'end')"); f.until(stream, "end"); needed = f.hidden - first; wrong = other = 0
    for i in [i for i in range(owners) if not f.holds(i)][::2]: f.drop(i); shown[i], _ = f.open(i, P[i], con, stream)      # half of the outdated ones once more, so that both answers occur in the comparison
    for i in range(owners):
        now = {r[0]: tuple(r[1:]) for r in con.query(q[i])}; was = {r[0]: tuple(r[1:]) for r in shown[i]}; diff = {k: now.get(k) for k in now.keys() | was.keys() if now.get(k) != was.get(k)}
        wrong += f.holds(i) != (not diff); other += {k: v for (_, k), v in f.watch.open[i][2].diff.items()} != diff
    stream.close(); con.close(); cl.unslot("busy")
    return {**c, "writers": count, "written": wrote, "previews that needed the numbers of transactions": needed, "compared in the end": owners, "wrong answers in the end": wrong, "wrong lists of changed rows in the end": other, "outdated in the end": sum(not f.holds(i) for i in range(owners)), "seconds": round(time.time() - t0, 1)}
