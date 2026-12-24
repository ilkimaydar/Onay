"""held.py: what happens if the transaction of the preview simply stays open until the person has answered?

Two connections in one process. The first shows the preview and waits; the second writes one of six things; then the
person says yes. Ways to wait: (write) the statement has run and the transaction is open; (snapshot) only the preview has
been read, the statement runs at the yes in the same transaction; (check) nothing is open, the preview is computed again
and compared inside the commit. Usage: python3 -B held.py OUT.json
"""
import json, os, sqlite3, sys, tempfile
ROWS = [(1, "ann", "open", 1), (2, "ann", "open", 2), (3, "ann", "done", 1), (4, "ben", "open", 3), (5, "ben", "open", 1), (6, "ann", "open", 3)]
P = "owner = 'ann' AND status = 'open'"; SHOW = f"SELECT id, owner, status FROM bug WHERE {P} ORDER BY id"; DO = f"UPDATE bug SET owner = 'cy' WHERE {P}"
EVENTS = {"another row is written": ["UPDATE bug SET prio = 9 WHERE id = 5"], "a listed row, column not shown": ["UPDATE bug SET prio = 9 WHERE id = 2"], "a listed row is closed": ["UPDATE bug SET status = 'done' WHERE id = 2"],
          "a listed row is deleted": ["DELETE FROM bug WHERE id = 2"], "a new row matches": ["INSERT INTO bug VALUES (7, 'ann', 'open', 1)"], "a change is undone": ["UPDATE bug SET status = 'done' WHERE id = 2", "UPDATE bug SET status = 'open' WHERE id = 2"]}


def engine(name, d):
    if name == "sqlite":
        f = os.path.join(d, f"h{len(os.listdir(d))}.db"); a = sqlite3.connect(f, isolation_level=None, timeout=0); a.execute("PRAGMA journal_mode=WAL"); b = sqlite3.connect(f, isolation_level=None, timeout=0); return a, b, sqlite3.Error, sqlite3.sqlite_version
    import duckdb
    a = duckdb.connect(os.path.join(d, f"h{len(os.listdir(d))}.duck")); return a, a.cursor(), duckdb.Error, duckdb.__version__


def one(name, way, stmts, d):
    a, b, Err, ver = engine(name, d); q = lambda c, s: c.execute(s).fetchall()
    a.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner VARCHAR, status VARCHAR, prio INTEGER)"); a.executemany("INSERT INTO bug VALUES (?,?,?,?)", ROWS)
    if way != "check": a.execute("BEGIN IMMEDIATE" if name == "sqlite" and way == "write" else "BEGIN")
    shown = q(a, SHOW)
    if way == "write": a.execute(DO)
    other = "goes on"
    for s in stmts:
        try: b.execute(s)
        except Err as e: other = "refused: " + str(e).split("\n")[0][:60]; break
    before = q(b, SHOW)                                      # what the statement would change now (committed state)
    try:
        if way == "check":
            a.execute("BEGIN IMMEDIATE" if name == "sqlite" else "BEGIN")
            if q(a, SHOW) != shown: a.execute("ROLLBACK"); yes = "refused: preview differs"
            else: a.execute(DO); a.execute("COMMIT"); yes = "commits"
        else:
            if way == "snapshot": a.execute(DO)
            a.execute("COMMIT"); yes = "commits"
    except Err as e:
        yes = "refused: " + str(e).split("\n")[0][:60]
        try: a.execute("ROLLBACK")
        except Err: pass
    moved = [r[0] for r in q(b, "SELECT id FROM bug WHERE owner = 'cy' ORDER BY id")]; left = q(b, SHOW)
    r = {"other": other, "yes": yes, "shown": [x[0] for x in shown], "moved": moved, "still_matching": [x[0] for x in left], "preview_still_right": before == shown,
         "commits_as_shown": yes != "commits" or moved == [x[0] for x in shown], "left_behind": yes == "commits" and bool(left)}
    a.close(); b.close(); return r, ver


def main(out):
    res = {}
    with tempfile.TemporaryDirectory() as d:
        for n in ("sqlite", "duckdb"):
            for way in ("write", "snapshot", "check"):
                for ev, s in EVENTS.items():
                    r, res[n + " version"] = one(n, way, s, d); res[f"{n}|{way}|{ev}"] = r
                    print(f"{n:7s}{way:9s}{ev:32s} other: {r['other'][:52]:52s} yes: {r['yes'][:44]:44s} right {r['preview_still_right']!s:5} moved {r['moved']} left {r['still_matching']}")
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
