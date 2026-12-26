"""workers.py: the other processes of the experiments: writers, and a watcher that follows the log while somebody else writes. They live as long as the run and get their orders through a pipe."""
import gc
import pickle
import random
import time

import server
from pgoutput import Reader
from pgwatch import Follower


def write(cluster, db, texts, start):
    """writes at given moments, one transaction each: (seconds after the start, statement); returns for each (number of the transaction, sent, answered), in nanoseconds of the clock"""
    con = cluster.connect(db); con.do("SET synchronous_commit = on"); out = []; now = time.time_ns
    for at, sql in texts:
        wait = start + at - time.time()
        if wait > 0: time.sleep(wait)
        a = now(); xid = con.query(sql + "; SELECT pg_current_xact_id()::text")[0][0]; out.append((int(xid) & 0xFFFFFFFF, a, now()))
    con.close(); return out


def hammer(cluster, db, rows, seconds, seed):
    """writes as fast as the server allows, each time one row more by one"""
    con = cluster.connect(db); con.do("SET synchronous_commit = on"); r = random.Random(seed); end = time.time() + seconds; n = 0
    while time.time() < end and n < 200000: con.do(f"UPDATE job SET n = n + 1 WHERE id = {r.randrange(1, rows + 1)}"); n += 1
    con.close(); return n


def follow(cluster, db, previews, schema, types, old, mark, say=None):
    """a watcher in its own process: opens its previews, says that it is ready, and judges whatever has arrived at each look, until our mark comes; previews: file with (parts, parts for the evaluation here)"""
    P = pickle.load(open(previews, "rb")); f = Follower(schema, types, old=old)
    for i, (parts, ready) in enumerate(P): f.add(i, None, parts, ready=ready)
    st = cluster.stream(db, Reader(schema), ["bug"]); f.step()
    if say: say(("ready", st.pid))
    gc.collect(); gc.freeze(); c0, s0 = time.process_time_ns(), server.oncpu(st.pid) if st.pid else 0; n = looks = 0; stop = False
    while not stop:
        tx = st.next(30)
        if tx is None: raise TimeoutError("the log was silent for 30 s")
        for _ in range(1000):                                 # at most this many at one look
            f.take(tx); n += 1; stop = ("watch", mark) in tx.marks; tx = None if stop else st.next(0)
            if tx is None: break
        else: f.take(tx); n += 1; stop = ("watch", mark) in tx.marks
        f.step(); looks += 1
    out = {"transactions": n, "looks": looks, "watcher_cpu_ns": time.process_time_ns() - c0, "sender_cpu_ns": (server.oncpu(st.pid) if st.pid else 0) - s0, "holds": [f.holds(i) for i in range(len(P))]}
    st.close(); return out


def child(pipe, info):
    cluster = server.Cluster(*info)
    while (order := pipe.recv()) is not None:
        try: pipe.send(("done", globals()[order[0]](cluster, *order[1:], **({"say": pipe.send} if order[0] == "follow" else {}))))
        except BaseException as e: pipe.send(("failed", f"{type(e).__name__}: {e}"))


class Workers:
    """processes of their own"""

    def __init__(self, cluster, n):
        import multiprocessing as mp
        c = mp.get_context("spawn"); self.all = []; self.args = cluster, n
        for _ in range(n): a, b = c.Pipe(); p = c.Process(target=child, args=(b, cluster.info()), daemon=True); p.start(); self.all.append((a, p))

    def call(self, i, *order): self.all[i][0].send(order)

    def result(self, i, wait=300, word="done"):
        a, p = self.all[i]
        if not a.poll(wait): raise TimeoutError(f"process {i} does not answer")
        k, x = a.recv()
        if k != word: raise RuntimeError(f"process {i}: {k} {x}")
        return x

    def renew(self): self.close(); self.__init__(*self.args)  # after an error: other processes, because the pipes of the old ones may still hold an answer

    def close(self):
        for a, p in self.all:
            try: a.send(None)
            except OSError: pass
            p.join(5)
            if p.is_alive(): p.terminate()                    # our own child


class Inline:
    """rehearsals: the same orders, carried out in this process at the moment when their result is asked for (a watcher) or at once (writers)"""

    def __init__(self, cluster, n): self.cluster, self.box = cluster, {}
    def close(self): pass
    def renew(self): self.box = {}

    def call(self, i, name, *args):
        if name == "follow":                                  # opens its previews now, reads later
            st = self.cluster.stream(args[0], Reader(args[2]), ["bug"]); fixed = type("Fixed", (), {"stream": lambda *a, **k: st})(); self.box[i] = lambda: follow(fixed, *args)
        else: x = globals()[name](self.cluster, *args); self.box[i] = lambda: x

    def result(self, i, wait=0, word="done"): return self.box[i]() if word == "done" else 0
