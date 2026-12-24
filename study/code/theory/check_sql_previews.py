"""check_sql_previews.py: which previews of SQL writes can be watched from the log alone?

Every preview is a real SQL query that SQLite runs on every state of a small database (all contents, with NULLs).
From the answers alone the program decides, by first principles (check_criteria.exact_after / exact_both):
  watch_after   an exact watcher exists that sees the shown preview and the new rows of the log
  watch_both    ... that also sees the old rows
  keep_after    the new preview itself can be computed from the shown one and the new rows (classic self-maintenance)
  keep_both     ... from the shown one and old and new rows
States with the same preview are compared, so the result does not rest on the theorems.

Usage: python3 -B check_sql_previews.py OUT.json
"""
import itertools, json, sqlite3, sys, time
from check_criteria import classes, exact_after, exact_both, mixable, rectangular, put, subsets

T = [None] + [(a, b) for a in (None, 0, 1) for b in (0, 1)]                 # absent or (a, b)
U = [None, 0, 1]                                                            # absent or c
SQLITE = sqlite3.sqlite_version

# name, tables, SQL of the preview, what is shown, plain words
ONE = [
 ("row condition", "SELECT id,a,b,1 FROM t WHERE a=0", "UPDATE t SET b=1 WHERE a=0"),
 ("row condition, NULL", "SELECT id,a,b FROM t WHERE a IS NULL", "DELETE FROM t WHERE a IS NULL"),
 ("row condition, NOT over NULL", "SELECT id,a,b FROM t WHERE NOT (a=1)", "DELETE FROM t WHERE NOT (a=1)"),
 ("row condition, OR and arithmetic", "SELECT id,a,b,1-b FROM t WHERE a=0 OR b%2=1", "UPDATE t SET b=1-b WHERE a=0 OR b%2=1"),
 ("two columns compared", "SELECT id,a,b,a FROM t WHERE a<>b", "UPDATE t SET b=a WHERE a<>b"),
 ("row condition, only keys shown", "SELECT id FROM t WHERE a=0", "DELETE FROM t WHERE a=0 (keys shown)"),
 ("two statements in a row", "SELECT id,a,b,CASE WHEN a=0 THEN 1 ELSE b END FROM t WHERE a=0 OR b=1",
  "UPDATE t SET b=1 WHERE a=0; DELETE FROM t WHERE b=1"),
 ("first n in order, order shown", "SELECT id,a,b FROM t ORDER BY b,id LIMIT 1", "DELETE FROM t ORDER BY b,id LIMIT 1"),
 ("first n in order, order shown (n=2)", "SELECT id,a,b FROM t WHERE a=0 ORDER BY b,id LIMIT 2", "DELETE ... WHERE a=0 ORDER BY b,id LIMIT 2"),
 ("first n in order, order not shown", "SELECT id FROM t ORDER BY b,id LIMIT 1", "the same, keys shown only"),
 ("rows at the maximum, value shown", "SELECT id,b FROM t WHERE b=(SELECT MAX(b) FROM t)", "DELETE FROM t WHERE b=(SELECT MAX(b) FROM t)"),
 ("rows at the maximum, value not shown", "SELECT id FROM t WHERE b=(SELECT MAX(b) FROM t)", "the same, keys shown only"),
 ("compared with the average", "SELECT id,a,b FROM t WHERE b>(SELECT AVG(b) FROM t)", "DELETE FROM t WHERE b>(SELECT AVG(b) FROM t)"),
 ("condition on the number of rows", "SELECT id,a,b,1 FROM t WHERE (SELECT COUNT(*) FROM t)>1", "UPDATE t SET b=1 WHERE (SELECT COUNT(*) FROM t)>1"),
 ("duplicates but the first", "SELECT id,a,b FROM t WHERE id NOT IN (SELECT MIN(id) FROM t GROUP BY a)",
  "DELETE FROM t WHERE id NOT IN (SELECT MIN(id) FROM t GROUP BY a)"),
 ("value of one row of the same table", "SELECT id,a,b FROM t WHERE a=(SELECT a FROM t WHERE id=1)", "DELETE FROM t WHERE a=(SELECT a FROM t WHERE id=1)"),
 ("insert of a given key", "SELECT 1,0,0 WHERE NOT EXISTS (SELECT 1 FROM t WHERE id=1)", "INSERT INTO t VALUES (1,0,0) if the key is free"),
 ("number of rows", "SELECT COUNT(*) FROM t WHERE a=0", "count of the rows of DELETE ... WHERE a=0"),
 ("number and sum", "SELECT COUNT(*),COALESCE(SUM(b),0) FROM t WHERE a=0", "count and sum"),
 ("sum only", "SELECT COALESCE(SUM(b),0) FROM t WHERE a=0", "sum"),
 ("first rows and their number", "SELECT (SELECT COUNT(*) FROM t WHERE a=0), id, b FROM t WHERE a=0 ORDER BY id LIMIT 1", "'1 of n rows' and the first one"),
 ("average", "SELECT AVG(b) FROM t WHERE a=0", "average"),
 ("average and number of values", "SELECT AVG(b),COUNT(b) FROM t WHERE a=0", "average and the number of its values"),
 ("largest value", "SELECT MAX(b) FROM t WHERE a=0", "largest value"),
 ("number of different values", "SELECT COUNT(DISTINCT b) FROM t WHERE a=0", "number of different values"),
 ("is there a row", "SELECT EXISTS (SELECT 1 FROM t WHERE a=0)", "yes or no"),
]
TWO = [
 ("row found in another table", "SELECT id,a,b FROM t WHERE a IN (SELECT id FROM u WHERE c=1)", "DELETE FROM t WHERE a IN (SELECT id FROM u WHERE c=1)"),
 ("row missing in another table", "SELECT id,a,b FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.id=t.a)", "DELETE FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.id=t.a)"),
 ("row found in another table, inner rows recorded", "SELECT 't',id,a,b FROM t WHERE a IN (SELECT id FROM u WHERE c=1) UNION ALL SELECT 'u',id,0,0 FROM u WHERE c=1", "the same with the keys of the inner rows"),
 ("row missing in another table, inner rows recorded", "SELECT 't',id,a,b FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.id=t.a) UNION ALL SELECT 'u',id,0,0 FROM u", "the same with the keys of the inner rows"),
 ("value looked up in another table", "SELECT id,a,b FROM t WHERE a=(SELECT c FROM u WHERE id=0)", "DELETE FROM t WHERE a=(SELECT c FROM u WHERE id=0)"),
 ("the same, looked-up value shown", "SELECT 't',id,a,b FROM t WHERE a=(SELECT c FROM u WHERE id=0) UNION ALL SELECT 'u',0,c,0 FROM u WHERE id=0", "the same and the value itself"),
 ("row found, all rows read shown", "SELECT 't',id,a FROM t WHERE a IS NOT NULL UNION ALL SELECT 'u',id,c FROM u WHERE c=1", "every row that the statement reads"),
 ("two row conditions, two tables", "SELECT 't',id,a,b FROM t WHERE a=0 UNION ALL SELECT 'u',id,c,0 FROM u WHERE c=0", "one statement on each table"),
]


def determined(dom, states, v, both):
    """can the new preview be computed from the shown one and the log?"""
    n = len(dom)
    for q in subsets(n):
        seen = {}
        for d in states:
            w = tuple(d[k] for k in q) if both else None
            for u in itertools.product(*(dom[k] for k in q)):
                r = v[put(d, q, u)]
                if seen.setdefault((v[d], w, u), r) != r:
                    return False
    return True


def main(out):
    t0 = time.process_time()
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript("CREATE TABLE t(id INTEGER PRIMARY KEY, a INT, b INT); CREATE TABLE u(id INTEGER PRIMARY KEY, c INT);")
    rows = []
    for tables, dom, keys in ((ONE, [T, T, T], 3), (TWO, [T, T, U, U], 2)):
        states = list(itertools.product(*dom))
        vs = [dict() for _ in tables]
        for d in states:
            db.execute("DELETE FROM t"); db.execute("DELETE FROM u")
            db.executemany("INSERT INTO t VALUES (?,?,?)", [(k + 1, *d[k]) for k in range(keys) if d[k] is not None])
            db.executemany("INSERT INTO u VALUES (?,?)", [(k - keys, d[k]) for k in range(keys, len(d)) if d[k] is not None])
            for (_, sql, _), v in zip(tables, vs):
                v[d] = tuple(sorted(db.execute(sql).fetchall(), key=repr))
        for (name, sql, words), v in zip(tables, vs):
            cls = classes(states, v)
            r = {"preview": name, "statement": words, "sql": sql, "states": len(states), "classes": len(cls),
                 "watch_after": exact_after(dom, cls), "watch_both": exact_both(dom, cls)}
            assert r["watch_after"] == mixable(cls) and r["watch_both"] == rectangular(cls), name
            r["keep_after"], r["keep_both"] = determined(dom, states, v, False), determined(dom, states, v, True)
            rows.append(r)
            print(f"{name:40s} after {r['watch_after']!s:5} both {r['watch_both']!s:5} | new preview: after {r['keep_after']!s:5} both {r['keep_both']!s:5}", flush=True)
    res = {"sqlite": SQLITE, "cpu_seconds": round(time.process_time() - t0, 1), "previews": rows}
    json.dump(res, open(out, "w"), indent=1)
    print("written", out, res["cpu_seconds"], "s")


if __name__ == "__main__":
    main(sys.argv[1])
