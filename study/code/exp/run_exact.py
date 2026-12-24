"""run_exact.py: the watchers against a full re-run of the preview after every transaction, in SQLite and DuckDB.

Random statements of all classes, random histories with NULLs, deletions, re-insertions, changed keys, several rows per
transaction and changes that undo each other. Usage: python3 -B run_exact.py OUT.json SECONDS [SEED] [ENGINE]
"""
import collections, json, os, random, sqlite3, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from watch.plan import Plan
from watch.hosts import DuckHost, SQLiteHost, Watch

SCHEMA = {"bug": ("id", ["id", "owner", "status", "prio", "n"]), "person": ("id", ["id", "name", "gone"])}
TYPES = {"bug": {"id": "INTEGER", "owner": "VARCHAR", "status": "VARCHAR", "prio": "INTEGER", "n": "INTEGER"}, "person": {"id": "INTEGER", "name": "VARCHAR", "gone": "INTEGER"}}
OWN, STA = ["ann", "ben", "cy", None], ["open", "done", None]


def statement(r):
    o = lambda: "'" + r.choice(OWN[:3]) + "'"; s = lambda: "'" + r.choice(STA[:2]) + "'"; i = lambda: str(r.randrange(4))
    atom = lambda: r.choice([f"owner = {o()}", f"status = {s()}", f"prio >= {i()}", f"n < {i()}", "owner IS NULL", "prio IS NOT NULL", f"n % 2 = {r.randrange(2)}", f"prio IN ({i()}, {i()})",
                             f"NOT (n = {i()})", "prio = n", f"owner LIKE '%n%'", f"prio BETWEEN {i()} AND {i()}", f"COALESCE(n, 9) > {i()}", f"NOT (owner = {o()} OR status <> {s()})"])
    cond = lambda: r.choice([atom, lambda: f"{atom()} AND {atom()}", lambda: f"({atom()} OR {atom()})", lambda: f"{atom()} AND ({atom()} OR {atom()})"])()
    sets = lambda: r.choice(["owner = " + o(), "n = n + 1", "status = 'done', prio = 0", "prio = CASE WHEN n > 1 THEN 1 ELSE prio END", "n = prio"])
    k = r.randrange(13)
    if k < 5: return f"UPDATE bug SET {sets()} WHERE {cond()}" if r.random() < 0.6 else f"DELETE FROM bug WHERE {cond()}"
    if k < 7: return f"DELETE FROM bug WHERE {cond()} ORDER BY {r.choice(['n', 'prio DESC', 'owner, n DESC'])} LIMIT {r.randrange(1, 4)}"
    if k == 7:
        c = r.choice([None, cond()]); f, x = r.choice(["MAX", "MIN"]), r.choice(["n", "prio"])
        return f"UPDATE bug SET status = 'done' WHERE {x} = (SELECT {f}({x}) FROM bug" + (f" WHERE {c}) AND {c}" if c else ")")
    if k == 8: return f"UPDATE bug SET owner = (SELECT name FROM person WHERE id = {r.randrange(1, 4)}) WHERE {cond()}"
    if k == 9: return f"INSERT INTO bug(id, owner, status, prio, n) VALUES ({r.randrange(1, 13)}, {o()}, 'open', 1, 0)"
    g = f"gone = {r.randrange(2)}"
    if k in (10, 11):                                            # rows found by inner selections, one or two steps deep
        return r.choice([f"DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE {g}) AND {atom()}", f"UPDATE bug SET n = 0 WHERE owner NOT IN (SELECT name FROM person WHERE {g}) OR {atom()}",
                         f"DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner AND person.{g})", f"DELETE FROM bug WHERE EXISTS (SELECT 1 FROM person p WHERE p.name = bug.owner AND p.{g}) AND {atom()}",
                         f"UPDATE bug SET {sets()} WHERE id IN (SELECT b.id FROM bug b JOIN person p ON b.owner = p.name WHERE p.{g} AND b.n < {i()})", f"DELETE FROM bug WHERE prio = (SELECT id FROM person WHERE name = {o()} AND {g} AND id < 3)",
                         f"DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id IN (SELECT n FROM bug WHERE {atom()}))"])
    return r.choice([f"UPDATE bug SET n = 0 WHERE {atom()} AND n > (SELECT AVG(n) FROM bug)", f"DELETE FROM bug WHERE owner IN (SELECT owner FROM bug GROUP BY owner HAVING COUNT(*) > {r.randrange(1, 3)}) AND {atom()}"])


class Db:
    """one engine with both tables; write() is one transaction"""
    def __init__(self, engine, old):
        self.engine = engine
        if engine == "sqlite":
            self.db = sqlite3.connect(":memory:", isolation_level=None); self.version = sqlite3.sqlite_version
        else:
            import duckdb
            self.db = duckdb.connect(":memory:"); self.db.execute("SET threads=1"); self.version = duckdb.__version__
        for t, (k, cols) in SCHEMA.items():
            self.db.execute(f"CREATE TABLE {t}(" + ", ".join(f"{c} {TYPES[t][c]}" + (" PRIMARY KEY" if c == k and engine == "sqlite" else "") for c in cols) + ")")
        self.host = SQLiteHost(self.db, SCHEMA, old) if engine == "sqlite" else DuckHost(self.db, SCHEMA, TYPES, old)
        for t in SCHEMA: self.host.govern(t)
        self.rows = {t: {} for t in SCHEMA}

    def write(self, ops):
        """ops: (table, key, new row or None, changed key or None)"""
        self.db.execute("BEGIN")
        for t, k, new, nk in ops:
            have = self.rows[t].get(k); ent = []
            if nk is not None:                                   # the key itself changes
                if have is None or nk in self.rows[t]: continue
                self.db.execute(f"UPDATE {t} SET id = {nk} WHERE id = {k}"); row = (nk,) + have[1:]
                del self.rows[t][k]; self.rows[t][nk] = row; ent = [(k, None, have), (nk, row, None)]
            elif new is None:
                if have is None: continue
                self.db.execute(f"DELETE FROM {t} WHERE id = {k}"); del self.rows[t][k]; ent = [(k, None, have)]
            elif have is None:
                self.db.execute(f"INSERT INTO {t} VALUES (" + ",".join("?" * len(new)) + ")", new); self.rows[t][k] = new; ent = [(k, new, None)]
            else:
                c = SCHEMA[t][1][1:]
                self.db.execute(f"UPDATE {t} SET " + ", ".join(f"{x} = ?" for x in c) + f" WHERE id = {k}", new[1:]); self.rows[t][k] = new; ent = [(k, new, have)]
            if self.engine == "duckdb": self.host.record(t, ent)
        self.db.execute("COMMIT")


def bug(r, k): return (k, r.choice(OWN), r.choice(STA), r.choice([None, 0, 1, 2, 3]), r.choice([None, 0, 1, 2, 3]))


def history(engine, r, tally):
    old = r.random() < 0.4; together = not old and r.random() < 0.5; d = Db(engine, old)
    d.write([("bug", k, bug(r, k), None) for k in r.sample(range(1, 13), r.randrange(3, 10))] + [("person", k, (k, r.choice(OWN), r.randrange(2)), None) for k in r.sample((1, 2, 3), 2)])
    w = Watch(d.host, sums=old, together=together); plans = {}
    for t in SCHEMA: d.host.pos[t] = d.host.position(t)
    for pid in range(6):
        p = Plan(statement(r), SCHEMA, engine); rows, parts = p.preview(d.host.run); w.add(pid, p, parts)
        plans[pid] = (p, sorted(rows, key=repr)); tally["class " + p.cls] += 1
    done = []
    for _ in range(12):
        ops = []
        for _ in range(r.choice((1, 1, 1, 2, 3))):
            x = r.random()
            if x < 0.15 and done:                                 # undo an earlier change
                t, k, was = r.choice(done); ops.append((t, k, was, None))
            elif x < 0.25: ops.append(("bug", r.randrange(1, 13), None, None))
            elif x < 0.32: ops.append(("bug", r.randrange(1, 13), None, r.randrange(1, 13)))
            elif x < 0.42: k = r.randrange(1, 4); ops.append(("person", k, None if r.random() < 0.3 else (k, r.choice(OWN), r.randrange(2)), None))
            else:
                k = r.randrange(1, 13); b = d.rows["bug"].get(k)
                if b is not None and r.random() < 0.6:            # one column
                    i = r.randrange(1, 5); n = list(b); n[i] = bug(r, k)[i]; ops.append(("bug", k, tuple(n), None))
                else: ops.append(("bug", k, bug(r, k), None))
        done += [(t, k, d.rows[t].get(k)) for t, k, n, nk in ops if nk is None]
        d.write(ops); w.step()
        for pid, (p, shown) in plans.items():
            now = sorted(p.preview(d.host.run)[0], key=repr); true = now == shown; said = w.open[pid][2].holds
            m = "sum " if old else "one query " if together else "row "
            tally[m + ("exact " if p.exact else "reads ") + "compared"] += 1
            tally[m + ("exact " if p.exact else "reads ") + ("outdated" if not true else "holds")] += 1
            if p.exact and said != true or (not p.exact and said and not true):
                tally["WRONG"] += 1; print("WRONG", engine, m, p.cls, p.sql, "true", true, "said", said, flush=True)
            if not p.exact and true and not said: tally[m + "reads too careful"] += 1


def main(out, seconds, seed=1, engine="both"):
    t0 = time.process_time(); res = {}
    for e in (("sqlite", "duckdb") if engine == "both" else (engine,)):
        tally = collections.Counter(); r = random.Random(seed); t1 = time.process_time(); n = 0
        while time.process_time() - t1 < seconds / (2 if engine == "both" else 1): history(e, r, tally); n += 1
        tally["histories"] = n; tally["compared"] = sum(v for k, v in tally.items() if k.endswith("compared")); res[e] = dict(tally, version=Db(e, False).version)
        print(e, dict(sorted(tally.items())), flush=True)
    res["seed"], res["cpu_seconds"] = seed, round(time.process_time() - t0, 1)
    json.dump(res, open(out, "w"), indent=1); print("RESULT", "PASS" if not any(res[e].get("WRONG") for e in ("sqlite", "duckdb") if e in res) else "FAIL")


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 1, sys.argv[4] if len(sys.argv) > 4 else "both")
