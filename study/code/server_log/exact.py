"""exact.py: does the watcher that reads the server's own log always give the answer of a new run? (PLAN.md, part 1)

1a random()   small tables, random statements of every class of the manuscript, random histories with NULL, deletions, re-insertions, changed keys, several rows in one transaction, changes that undo each other,
              emptied tables and long values. After every transaction the answers of the watchers are compared with the server's own answers to the queries of PgPlan.look().
1b tracker()  the same comparison on the bug trackers of Eclipse and Mozilla, with their real changes and with statements of every class whose constants come from bugs that change.
1c load()     previews are taken while others write at full speed; in the end every answer is compared.
Three ways of watching stand side by side on one stream: the watcher evaluates the conditions itself, the server evaluates them on the changed rows alone, and totals (count, sum, average with its number of
values, fingerprint, first rows with the number of all) come from old and new rows. The classes are the lines of Table II of the manuscript; "reads" stands for all statements that the log cannot decide.
"""
import collections
import random
import time
import traceback

from common import attempt, literal, ordered
from pgoutput import Reader
from pgwatch import Follower, PgPlan, number, total

SCHEMA = {"bug": ("id", ["id", "owner", "status", "prio", "n"]), "person": ("id", ["id", "name", "gone"]), "note": ("id", ["id", "owner", "n", "body"])}
TYPES = {"bug": {"id": "INTEGER", "owner": "VARCHAR", "status": "VARCHAR", "prio": "INTEGER", "n": "INTEGER"}, "person": {"id": "INTEGER", "name": "VARCHAR", "gone": "INTEGER"}, "note": {"id": "INTEGER", "owner": "VARCHAR", "n": "INTEGER", "body": "TEXT"}}
OWN, STA = ["ann", "ben", "cy", None], ["open", "done", None]
BODY = ["x", "y", "a" * 3000, "b" * 3000, None]               # the longer ones do not fit into a row: the server stores them out of line


def tables(con):
    for t, (k, cols) in SCHEMA.items(): con.do(f"CREATE TABLE {t}({k} INTEGER PRIMARY KEY, " + ", ".join(f"{c} {TYPES[t][c]}" for c in cols if c != k) + ")")
    con.do("ALTER TABLE note ALTER COLUMN body SET STORAGE EXTERNAL")


def statement(r, cls):
    """one random statement of a class, as somebody would write it for PostgreSQL"""
    o = lambda: "'" + r.choice(OWN[:3]) + "'"; s = lambda: "'" + r.choice(STA[:2]) + "'"; i = lambda: str(r.randrange(4))
    atom = lambda: r.choice([f"owner = {o()}", f"status = {s()}", f"prio >= {i()}", f"n < {i()}", "owner IS NULL", "prio IS NOT NULL", f"n % 2 = {r.randrange(2)}", f"prio IN ({i()}, {i()})", f"NOT (n = {i()})", "prio = n", "owner LIKE '%n%'",
                             f"prio BETWEEN {i()} AND {i()}", f"COALESCE(n, 9) > {i()}", f"NOT (owner = {o()} OR status <> {s()})", f"owner > {o()}"])
    cond = lambda: r.choice([atom, lambda: f"{atom()} AND {atom()}", lambda: f"({atom()} OR {atom()})", lambda: f"{atom()} AND ({atom()} OR {atom()})"])()
    sets = lambda: r.choice(["owner = " + o(), "n = n + 1", "status = 'done', prio = 0", "prio = CASE WHEN n > 1 THEN 1 ELSE prio END", "n = prio"]); g = f"gone = {r.randrange(2)}"
    if cls == "first and count": cls = "first"
    if cls in ("row", *SUMS): return f"UPDATE bug SET {sets()} WHERE {cond()}" if r.random() < 0.6 else f"DELETE FROM bug WHERE {cond()}"
    if cls == "insert": return f"INSERT INTO bug(id, owner, status, prio, n) VALUES ({r.randrange(1, 13)}, {o()}, 'open', 1, 0)" + (f", ({r.randrange(13, 16)}, {o()}, 'open', 1, 0)" if r.random() < 0.3 else "")
    if cls == "first":
        q = f"id IN (SELECT id FROM bug WHERE {cond()} ORDER BY {r.choice(['n', 'prio DESC', 'owner, n DESC', 'n NULLS FIRST', 'prio DESC NULLS LAST', 'n % 2, id DESC'])} LIMIT {r.randrange(1, 4)})"; return r.choice([f"DELETE FROM bug WHERE {q}", f"UPDATE bug SET {sets()} WHERE {q}"])
    if cls == "extreme":
        c = r.choice([None, atom(), f"{atom()} AND {atom()}", f"{atom()} AND ({atom()} OR {atom()})"]); f, x = r.choice(["MAX", "MIN"]), r.choice(["n", "prio", "owner"]); return f"UPDATE bug SET status = 'done' WHERE {x} = (SELECT {f}({x}) FROM bug" + (f" WHERE {c}) AND {c}" if c else ")")
    if cls == "lookup": return r.choice([f"UPDATE bug SET owner = (SELECT name FROM person WHERE id = {r.randrange(1, 4)}) WHERE {cond()}", f"DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = {r.randrange(1, 4)}) AND {atom()}"])
    if cls == "chain":                                        # rows found by inner selections, one or two steps deep
        return r.choice([f"DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE {g}) AND {atom()}", f"UPDATE bug SET n = 0 WHERE owner NOT IN (SELECT name FROM person WHERE {g}) OR {atom()}", f"DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner AND person.{g})",
                         f"DELETE FROM bug WHERE EXISTS (SELECT 1 FROM person p WHERE p.name = bug.owner AND p.{g}) AND {atom()}", f"UPDATE bug SET {sets()} WHERE id IN (SELECT b.id FROM bug b JOIN person p ON b.owner = p.name WHERE p.{g} AND b.n < {i()})",
                         f"DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id IN (SELECT n FROM bug WHERE {atom()}))"])
    if cls == "long": return r.choice([f"UPDATE note SET body = 'x' WHERE owner = {o()}", f"DELETE FROM note WHERE body LIKE '{r.choice('abx')}%'", f"UPDATE note SET n = n + 1 WHERE body IS NOT NULL AND n < {i()}", f"DELETE FROM note WHERE id IN (SELECT id FROM note WHERE owner = {o()} ORDER BY body DESC LIMIT 2)"])
    return r.choice([f"UPDATE bug SET n = 0 WHERE {atom()} AND n > (SELECT AVG(n) FROM bug)", f"DELETE FROM bug WHERE owner IN (SELECT owner FROM bug GROUP BY owner HAVING COUNT(*) > {r.randrange(1, 3)}) AND {atom()}"])


ROWS = ("row", "row", "insert", "first", "extreme", "lookup", "chain", "long", "reads"); SUMS = ("count", "sum", "average", "fingerprint"); BOTH = ("first and count",)

class Case:
    """one open preview: the plan, what was shown, and the server's own answers at the start"""

    def __init__(self, con, sql, cls, schema, tally, prepare=None):
        self.cls, self.plan, self.con = cls, PgPlan(sql, schema), con; want = ("row", "first") if cls == "long" else ("row",) if cls in SUMS + ("insert",) else ("first",) if cls in BOTH else (cls,); self.more = None
        if self.plan.cls not in want: raise ValueError(f"{sql} is of the class {self.plan.cls}, not {want}")
        self.rows, self.parts = self.plan.preview(con.query); p = self.parts[-1]; j = p.names.index("n") if cls in ("sum", "average") and "n" in p.names else None; look = self.plan.look(self.parts)
        self.h = {"count": number, "sum": total(j) if j is not None else number, "average": total(j) if j is not None else number}.get(cls)
        if cls in ("count", "sum", "average") and j is None: look = [f"SELECT COUNT(*) FROM ({look[-1]}) AS x"]
        elif j is not None: look = [f"SELECT {'COALESCE(SUM(x.v), 0)' if cls == 'sum' else 'AVG(x.v)'}, COUNT(x.v) FROM ({look[-1].replace('SELECT ', 'SELECT bug.n AS v, ', 1)}) AS x"]
        if cls in BOTH: m = self.plan._row_part(self.plan.where, self.plan.sets); q = m.select(self.plan.table); m.shown = {r[0]: tuple(r[1:]) for r in con.query(q)}; self.more = [m]; look.append(f"SELECT COUNT(*) FROM ({q}) AS x")      # the number of all selected rows, beside the first ones
        if prepare:
            for i, q in enumerate(look): con.do(f"PREPARE {prepare}_{i} AS {q}")
            look = [f"EXECUTE {prepare}_{i}" for i in range(len(look))]
        self.look = look; self.start = self.now(); keys = [r[0] for r in self.start[-1]] if cls in ROWS else []
        if cls in ROWS and cls != "reads" and ordered(keys) != ordered(p.shown): tally["other listing than the server's"] += 1; print("LISTING", sql, keys, list(p.shown), flush=True)

    def now(self): return [ordered(self.con.query(q)) for q in self.look]
    def holds(self): return self.now() == self.start

    def enter(self, F, i):
        """opens the preview at every watcher that can judge it"""
        for f in ("totals",) if self.cls in SUMS else ("watcher", "server"): F[f].add(i, self.plan, self.parts, self.h)
        if self.more: F["totals"].add(i, self.plan, self.more, number)

    def answers(self, F, i):
        """what they say: {who: holds}"""
        return {f: F[f].holds(i) and (not self.more or F["totals"].holds(i)) for f in (("totals",) if self.cls in SUMS else ("watcher", "server"))}


def judge(tally, who, case, said, true, before, seen):
    """one comparison"""
    k = f"{who}|{case.cls}|"; tally[k + "compared"] += 1; tally[k + ("holds" if true else "outdated")] += 1; tally[k + "changes of the answer"] += true != before
    if said == true: return
    if case.cls == "reads" and true: tally[k + "asks for a run"] += 1; return             # a row that the statement reads has changed: one run of the query decides, as in the manuscript
    tally["WRONG"] += 1; seen.append((who, case.cls, case.plan.given, "true: holds" if true else "true: outdated"))
    if len(seen) <= 20: print("WRONG", *seen[-1], flush=True)


def bug(r, k): return (k, r.choice(OWN), r.choice(STA), r.choice([None, 0, 1, 2, 3]), r.choice([None, 0, 1, 2, 3]))
def note(r, k): return (k, r.choice(OWN), r.choice([None, 0, 1, 2, 3]), r.choice(BODY))


class Writer:
    """one writer on the small tables; keeps a copy of the rows, so that every change is a real one"""

    def __init__(self, con): self.con, self.rows, self.n = con, {t: {} for t in SCHEMA}, 0

    def write(self, ops):
        """ops: (table, key, new row or None, changed key or None) or (table, None, None, None) to empty a table. One transaction, one round trip; its mark makes sure that it appears in the log"""
        out = []
        for t, k, new, nk in ops:
            rows = self.rows[t]; have = rows.get(k); cols = SCHEMA[t][1]
            if k is None: out.append(f"TRUNCATE {t}"); rows.clear()
            elif nk is not None:
                if have is None or nk in rows: continue
                out.append(f"UPDATE {t} SET id = {nk} WHERE id = {k}"); rows[nk] = (nk,) + have[1:]; del rows[k]
            elif new is None:
                if have is None: continue
                out.append(f"DELETE FROM {t} WHERE id = {k}"); del rows[k]
            elif have is None: out.append(f"INSERT INTO {t} VALUES ({', '.join(map(literal, new))})"); rows[k] = new
            else:
                ch = [f"{c} = {literal(v)}" for c, v, w in zip(cols, new, have) if v != w] or [f"{cols[1]} = {cols[1]}"]; out.append(f"UPDATE {t} SET {', '.join(ch)} WHERE id = {k}"); rows[k] = new
        self.n += 1; mark = f"step {self.n}"; self.con.do("BEGIN; " + "; ".join(out + [f"SELECT pg_logical_emit_message(true, 'watch', '{mark}')", "COMMIT"])); return mark


def history(r, con, w, stream, full, tally, seen, steps=12):
    """one random history with twelve transactions; full: the log holds old rows"""
    fill = [(t, k, None, None) for t in SCHEMA for k in list(w.rows[t])] + [("bug", k, bug(r, k), None) for k in r.sample(range(1, 13), r.randrange(3, 10))] + [("person", k, (k, r.choice(OWN), r.randrange(2)), None) for k in r.sample((1, 2, 3), 2)] + [("note", k, note(r, k), None) for k in range(1, 7)]
    w.write(fill); tx = stream.next(20); F = {"watcher": Follower(SCHEMA, TYPES, look=con.query), "server": Follower(SCHEMA, TYPES, ask=con.query, look=con.query)}; cases = {i: Case(con, statement(r, c), c, SCHEMA, tally) for i, c in enumerate(ROWS + (SUMS + BOTH if full else ()))}
    if tx is None or tx.marks != [("watch", f"step {w.n}")]: raise RuntimeError(f"the log is out of step: {tx and tx.marks}")
    if full: F["totals"] = Follower(SCHEMA, TYPES, old=True)
    for i, c in cases.items(): c.enter(F, i)
    before = dict.fromkeys(cases, True); done = []
    for _ in range(steps):
        ops = []
        for _ in range(r.choice((1, 1, 1, 2, 3))):
            x = r.random()
            if x < 0.15 and done: ops.append((*r.choice(done), None))                      # undo an earlier change
            elif x < 0.23: ops.append(("bug", r.randrange(1, 13), None, None))
            elif x < 0.30: ops.append(("bug", r.randrange(1, 13), None, r.randrange(1, 13)))
            elif x < 0.40: k = r.randrange(1, 4); ops.append(("person", k, None if r.random() < 0.3 else (k, r.choice(OWN), r.randrange(2)), None))
            elif x < 0.55:
                k = r.randrange(1, 7); have = w.rows["note"].get(k)
                ops.append(("note", k, note(r, k) if have is None or r.random() < 0.3 else None if r.random() < 0.1 else (k, r.choice(OWN), r.choice([0, 1, 2, 3]), have[3]), None))      # mostly: the long value stays
            elif x < 0.58: ops.append((r.choice(("bug", "person", "note")), None, None, None))
            else:
                k = r.randrange(1, 13); have = w.rows["bug"].get(k)
                if have is not None and r.random() < 0.6: j = r.randrange(1, 5); n = list(have); n[j] = bug(r, k)[j]; ops.append(("bug", k, tuple(n), None))
                else: ops.append(("bug", k, bug(r, k), None))
        done += [(t, k, w.rows[t].get(k)) for t, k, _, nk in ops if k is not None and nk is None]; mark = w.write(ops); tx = stream.next(20)
        if tx is None or ("watch", mark) not in tx.marks: raise RuntimeError(f"the log is out of step at {mark}: {tx and tx.marks}")
        for f in F.values(): f.take(tx); f.step()
        for i, c in cases.items():
            true = c.holds()
            for who, said in c.answers(F, i).items(): judge(tally, who, c, said, true, before[i], seen)
            before[i] = true
    tally["histories, old rows" if full else "histories"] += 1; tally["transactions"] += steps; tally["runs for long values, " + ("old rows" if full else "new rows")] += F["watcher"].settled


def random_histories(cluster, number_of, seconds, seed=1, block=25, store=None, clean=None):
    """part 1a; the replica identity changes after every block of histories. store: gets the state of the count now and then; clean: cleans up after a history that stops with an error, then the next one starts with empty tables"""
    keep = []; r = random.Random(seed); tally, seen, bad = collections.Counter(), [], {}; t0 = time.time(); n = 0; stream = None; done = lambda: {"tally": dict(sorted(tally.items())), "wrong": seen[:50], "failed": dict(bad), "seconds": round(time.time() - t0, 1), "seed": seed}
    while n < number_of and time.time() - t0 < seconds:
        full = n // block % 2 == 1
        if stream is None: con = cluster.connect("small"); [con.do(f"TRUNCATE {t}") for t in SCHEMA]; w = Writer(con); stream = cluster.stream("small", Reader(SCHEMA), list(SCHEMA))
        if n % block == 0:
            for t in SCHEMA: con.do(f"ALTER TABLE {t} REPLICA IDENTITY {'FULL' if full else 'DEFAULT'}")
        stream.keep = keep if n in (0, block, block + 1) else None; name = f"history {n}"; attempt(lambda: history(r, con, w, stream, full, tally, seen), name, bad, clean); n += 1      # three histories are kept as recorded lines
        if name in bad:
            tally["messages read"] += stream.reader.messages; con = w = stream = None
            if len(bad) > 5: raise RuntimeError("six histories have stopped with an error")
        elif n % 50 == 0: stream.done()
        if store and (n % 50 == 0 or n == block + 2): store(done(), keep)
    if stream is not None: stream.close(); con.close(); cluster.unslot("small"); tally["messages read"] += stream.reader.messages
    return done(), keep


# ---- the trackers
def variety(near, changed, r, each):
    """statements of every class on the table of a tracker, from the conditions of near: {class: [statement]}"""
    where = lambda s: s.split(" WHERE ", 1)[1]; pick = lambda: where(r.choice(near)); out = collections.defaultdict(list)
    for _ in range(each):
        c = pick(); out["row"].append(r.choice(near)); out["count"].append(r.choice(near)); out["fingerprint"].append(r.choice(near)); order = r.choice(["owner, id DESC", "version DESC", "id DESC", "severity, component"])
        for cls in ("first", "first and count"): out[cls].append(f"UPDATE bug SET priority = 'P1' WHERE id IN (SELECT id FROM bug WHERE {c} ORDER BY {order} LIMIT 10)")
        out["extreme"].append(f"UPDATE bug SET priority = 'P1' WHERE id = (SELECT MAX(id) FROM bug WHERE {c}) AND {c}")
        out["lookup"].append(f"UPDATE bug SET owner = (SELECT owner FROM bug WHERE id = {r.choice(changed)}) WHERE {c}"); out["chain"].append(f"UPDATE bug SET priority = 'P1' WHERE {c} AND owner IN (SELECT owner FROM bug WHERE {pick()})")
    return out


def tracker(cluster, template, near, tx, write, schema, types, each=8, changes=2000, seconds=120, seed=1, ms=1.5, most=500, store=None, clean=None):
    """part 1b: after every change of the tracker the answers are compared with the server's. A statement takes part if it lists 1 to 500 rows and if one look of the server takes less than 1.5 milliseconds"""
    r = random.Random(seed); tally, seen = collections.Counter(), []; cluster.copy(template, "w"); con = cluster.connect("w"); con.do("ALTER TABLE bug REPLICA IDENTITY FULL"); con.do("SET synchronous_commit = on"); t0 = time.time()
    changed = [t[0] for t in tx[:changes] if t[1] is not None]; cases = {}; tried = n = 0; bad = {}
    done = lambda: {"tally": dict(sorted(tally.items())), "wrong": seen[:50], "failed": dict(bad), "previews": dict(collections.Counter(c.cls for c in cases.values())), "rows_listed": sorted(len(c.parts[-1].shown) for c in cases.values()), "tried": tried, "changes": n, "seconds": round(time.time() - t0, 1), "seed": seed}
    for cls, sql in variety(near, changed, r, 12 * each).items():
        n = 0
        for s in sql:
            if n == each: break
            tried += 1
            try: c = Case(con, s, cls, schema, tally, prepare=f"q{tried}"); a = time.perf_counter(); c.now(); a = (time.perf_counter() - a) * 1e3
            except Exception:                                 # a statement that the server refuses is named, the others go on
                if clean is None or len(bad) > 4: raise
                bad[f"statement {tried}"] = [s + "\n" + traceback.format_exc()[-2000:]]; print("REFUSED:", bad[f"statement {tried}"][0], flush=True); continue
            if 1 <= len(c.parts[-1].shown) <= most and a < ms: cases[len(cases)] = c; n += 1
    stream = cluster.stream("w", Reader(schema), ["bug"]); F = {"watcher": Follower(schema, types), "server": Follower(schema, types, ask=con.query), "totals": Follower(schema, types, old=True)}
    for i, c in cases.items(): c.enter(F, i)
    before = dict.fromkeys(cases, True); n = 0
    for t in tx[:changes]:
        if time.time() - t0 > seconds: break
        write(con, t); x = stream.next(20); n += 1
        if x is None or [c.key for c in x.changes] != [t[0]]: raise RuntimeError(f"the log is out of step at bug {t[0]}: {x}")
        for f in F.values(): f.take(x); f.step()
        for i, c in cases.items():
            true = c.holds()
            for who, said in c.answers(F, i).items(): judge(tally, who, c, said, true, before[i], seen)
            before[i] = true
        if store and n % 200 == 0: store(done())
    stream.close(); con.close(); cluster.unslot("w"); return done()
