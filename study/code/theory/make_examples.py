"""make_examples.py: the smallest pair of databases that defeats every watcher, for each preview that the log cannot decide.

Two starts have the same preview, one transaction writes the same rows (old and new rows equal in both logs), and
afterwards the preview still holds in one case and is outdated in the other. For previews that need the old rows the
example is one in which only the new rows are equal. Everything is run by SQLite; nothing rests on the theorems.
Usage: python3 -B make_examples.py OUT.csv
"""
import csv, itertools, sqlite3, sys
from check_sql_previews import ONE, TWO, T, U
from check_criteria import classes, exact_after, exact_both, put, subsets


def show(d, keys, two):
    t = [f"{k + 1}({'NULL' if d[k][0] is None else d[k][0]},{d[k][1]})" for k in range(keys) if d[k] is not None]
    s = "t: " + (" ".join(t) or "empty")
    if two:
        s += "; u: " + (" ".join(f"{k - keys}({d[k]})" for k in range(keys, len(d)) if d[k] is not None) or "empty")
    return s


def change(q, u, keys):
    out = []
    for k, x in zip(q, u):
        n = f"t{k + 1}" if k < keys else f"u{k - keys}"
        out.append(f"delete {n}" if x is None else f"{n} := " + (f"({'NULL' if x[0] is None else x[0]},{x[1]})" if k < keys else f"({x})"))
    return ", ".join(out)


def smallest(dom, cls, both):
    best = None; n = len(dom)
    size = lambda d: sum(x is not None for x in d)
    for c in cls.values():
        c = sorted(c, key=lambda d: (size(d), repr(d)))
        for q in subsets(n):
            if len(q) > 1:
                continue
            for d, e in itertools.combinations(c, 2):
                if both and any(d[k] != e[k] for k in q):
                    continue
                if best and size(d) + size(e) >= best[0]:
                    continue
                for u in itertools.product(*(dom[k] for k in q)):
                    if any(d[k] == x or e[k] == x or (d[k] is None) != (e[k] is None) for k, x in zip(q, u)):
                        continue                               # a real write of the same kind in both starts: an insertion, an update, or a deletion that changes something
                    if (put(d, q, u) in c) != (put(e, q, u) in c):
                        x, y = (d, e) if put(d, q, u) in c else (e, d)
                        best = (size(d) + size(e), x, y, q, u); break
    return best


def main(out):
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript("CREATE TABLE t(id INTEGER PRIMARY KEY, a INT, b INT); CREATE TABLE u(id INTEGER PRIMARY KEY, c INT);")
    rows = []
    for tables, dom, keys, two in ((ONE, [T, T, T], 3, False), (TWO, [T, T, U, U], 2, True)):
        states = list(itertools.product(*dom)); vs = [dict() for _ in tables]
        for d in states:
            db.execute("DELETE FROM t"); db.execute("DELETE FROM u")
            db.executemany("INSERT INTO t VALUES (?,?,?)", [(k + 1, *d[k]) for k in range(keys) if d[k] is not None])
            db.executemany("INSERT INTO u VALUES (?,?)", [(k - keys, d[k]) for k in range(keys, len(d)) if d[k] is not None])
            for (_, sql, _), v in zip(tables, vs):
                v[d] = tuple(sorted(db.execute(sql).fetchall(), key=repr))
        for (name, sql, words), v in zip(tables, vs):
            cls = classes(states, v); a, b = exact_after(dom, cls), exact_both(dom, cls)
            if a:
                continue
            f = smallest(dom, {k: set(c) for k, c in cls.items()}, not b)
            assert f, name                                     # one written key is always enough here
            _, d, e, q, u = f; shown = v[d]; assert v[e] == shown and v[put(d, q, u)] == shown and v[put(e, q, u)] != shown
            rows.append([name, sql, "new rows" if b else "old and new rows", show(d, keys, two), show(e, keys, two), change(q, u, keys), str(list(shown)), str(list(v[put(e, q, u)]))])
            print(rows[-1])
    with open(out, "w", newline="") as g:
        w = csv.writer(g); w.writerow(["preview", "sql", "log", "start_still_valid", "start_outdated", "write", "shown", "shown_after_in_second"]); w.writerows(rows)
    print(len(rows), "examples written")


if __name__ == "__main__":
    main(sys.argv[1])
