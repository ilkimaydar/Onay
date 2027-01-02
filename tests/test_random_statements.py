"""Previews against real execution, on statements drawn at random.

python -m pytest tests                          a small fixed set of seeds
python tests/test_random_statements.py 2000     2,000 databases, with the counts printed (--first N: start at seed N)

For every statement that the service accepts, the statement also runs for real on a copy of the database, and what it did there is held against the preview: the same keys, the
same old values, the same new values. Then others write. After each of their transactions the answer of the service (true or not) is held against a preview taken anew, that
preview against a real run again, and every preview that is said to be true must still have the effect that it had when it was shown. At the end one preview is approved: the
database must be exactly the copy on which the statement ran, or untouched.

A statement with ORDER BY and LIMIT runs for real as the database orders a SELECT of the keys with the same words, ties broken by the key, as the preview does."""
import collections
import os
import random
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from onay import Approvals, Refused                                                        # noqa: E402

BUG = ["id", "owner", "status", "prio", "score", "due", "z", "tag"]
PERSON = ["id", "name", "gone", "n"]
SCHEMA = {"bug": ("id", BUG), "person": ("id", PERSON)}
VALUES = {"owner": ["Ann", "ann", "Ben", "Eda", "O'Neil", None], "status": ["open", "closed", "Open", None], "prio": [0, 1, 2, 3, 5, None, "3"], "score": [0.5, 1.0, 2.5, 3, None],
          "due": ["2026-01-01", "2027-06-30", "2030-12-31", "2027-06-30 12:00", "2461000", "x", None], "z": [5, 5.0, "5", "05", "a", None, b"5", 7], "tag": ["1", "2", "05", "10", "a", None],
          "name": ["Ann", "ann", "Ben", "Eda", None], "gone": [0, 1, None], "n": [1, 2, 3, None]}


def tables(strict):
    z = "z ANY" if strict else "z"
    return (f"CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT, score REAL, due TEXT, {z}, tag TEXT)" + (" STRICT" if strict else ""),
            "CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, gone INT, n INT)")


# ---------------------------------------------------------------- statements
def simple(g):
    k = g.randint(0, 5)
    return g.choice([
        "owner = 'Ann'", "owner <> 'Ben'", "owner IS NULL", "owner IS NOT 'Eda'", "owner = 'O''Neil'", 'status = "closed"', '"status" = \'open\'', "status LIKE 'o%'", "status GLOB 'o*'",
        "status = 'open' COLLATE NOCASE", "lower(owner) = 'ann'", "length(owner) > 3", "coalesce(prio, 9) > 2", f"prio > {k}", f"prio = '{k}'", f"prio BETWEEN {k} AND {k + 2}",
        f"prio IN ({k}, {k + 1}, NULL)", f"prio NOT IN ({k}, 3)", "id % 2 = 0", f"id IN ({k + 1}, {k + 3}, {k + 5})", "score > 1", "score * 2 = 5", "score = prio", "prio + 1 > score",
        "z = 5", "z = '5'", "z = 5.0", "z IS NULL", "z + 1 > 3", "z < 'b'", "typeof(z) = 'text'", "typeof(z) = 'integer'", "z = tag", "z = prio", "tag = 5", "tag < 10", "tag = '05'",
        "CASE WHEN prio > 2 THEN status ELSE owner END = 'open'", "date(due) < '2027-07-01'", "date(due, '+1 day') >= date('2027-07-01')", 'julianday(due) > julianday("2027-01-01")',
        "strftime('%Y', due) = '2027'", "unixepoch(due) IS NULL", "datetime(due) > '2027-06-30 00:00:00'", "timediff(due, '2027-01-01') > '+0'", "date(due) = date(2461000)",
        "time(due) = '12:00:00'", "due > \"2027\"", "date(due, '+' || prio || ' day') > '2027-07-01'",
        # the clock and what could stand for it: these must be refused
        "due < date()", "due < date('now')", 'due < date("now")', "due < date('no' || 'w')", "julianday() > 0", "due < datetime('subsec')", "unixepoch() > prio", "due < CURRENT_DATE"])


def condition(g, depth=2):
    if depth and g.random() < 0.35:
        return f"({condition(g, depth - 1)} {g.choice(['AND', 'OR'])} {condition(g, depth - 1)})"
    return f"NOT ({simple(g)})" if g.random() < 0.12 else simple(g)


def whole(g):
    """a condition that looks further than the row"""
    k, p = g.randint(1, 4), simple(g)
    return g.choice([
        "prio = (SELECT MAX(prio) FROM bug)", f"prio = (SELECT MIN(prio) FROM bug WHERE {p}) AND {p}", "due = (SELECT MAX(due) FROM bug)", "z = (SELECT MAX(z) FROM bug)",
        "score = (SELECT MIN(score) FROM bug)", f"prio = (SELECT MAX(prio) FROM bug) AND {p}",
        f"owner = (SELECT name FROM person WHERE id = {k})", f"prio > (SELECT n FROM person WHERE id = {k})", f"tag = (SELECT n FROM person WHERE id = {k})", f"z = (SELECT n FROM person WHERE id = {k})",
        "owner IN (SELECT name FROM person WHERE gone = 1)", "owner NOT IN (SELECT name FROM person WHERE gone = 1)", f"prio IN (SELECT n FROM person WHERE gone = 0) AND {p}",
        "EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner AND gone = 1)", "NOT EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner)",
        "owner IN (SELECT name FROM person WHERE n IN (SELECT prio FROM bug WHERE status = 'open'))", f"id IN (SELECT b.id FROM bug b JOIN person p ON b.owner = p.name WHERE b.prio > {k})",
        "prio > (SELECT AVG(prio) FROM bug)", f"(SELECT count(*) FROM bug b WHERE b.owner = bug.owner) > {k}", "owner IN (SELECT owner FROM bug GROUP BY owner HAVING count(*) > 2)",
        "id NOT IN (SELECT MIN(id) FROM bug GROUP BY owner, status)", "owner = (SELECT name FROM person WHERE id > 1 ORDER BY name)", "prio < (SELECT sum(n) FROM person WHERE gone = 0)",
        "owner IN (SELECT name FROM person ORDER BY n LIMIT 2)", "id IN (SELECT id FROM bug JOIN person USING (id) WHERE n > 1)"])


def assignment(g):
    return g.choice([
        "owner = 'Eda'", "owner = NULL", "status = 'closed'", "prio = prio + 1", "prio = 0, status = 'open'", "prio = '4'", "score = prio", "score = score * 2", "prio = score", "tag = prio",
        "z = 5", "z = z", "z = tag", "owner = lower(owner)", "prio = CASE WHEN status = 'open' THEN 9 ELSE prio END", "due = date(due, '+1 day')", "due = datetime(due)", 'status = "closed"',
        "owner = (SELECT name FROM person WHERE id = 1)", "prio = (SELECT MAX(prio) FROM bug)", "prio = (SELECT count(*) FROM person) + prio", "owner = owner || '!'", "due = date('2027-01-01', '+' || id || ' day')",
        "due = date()", "due = date('no' || 'w')"])


def statement(g, fresh_key):
    kind = g.random()
    if kind < 0.07:
        key = g.choice([fresh_key, g.randint(1, 12)])
        return g.choice([f"INSERT INTO bug (id, owner, status, prio) VALUES ({key}, 'Cy', 'open', 1)", f"INSERT INTO bug (id, owner, prio) VALUES ({key}, 'Cy', 1), ({fresh_key + 1}, 'Di', 2)",
                         f"INSERT INTO bug (id, owner, prio) SELECT id + {fresh_key}, name, n FROM person WHERE gone = 1", f"INSERT INTO bug (id, owner, due) VALUES ({key}, (SELECT name FROM person WHERE id = 1), '2027-01-01')",
                         f"INSERT INTO bug (id, owner, prio) SELECT id + {fresh_key}, owner, prio FROM bug WHERE {simple(g)}"])
    update = kind < 0.6
    head = f"UPDATE bug SET {assignment(g)}" if update else "DELETE FROM bug"
    what = g.random()
    if what < 0.45:
        return f"{head} WHERE {condition(g)}"
    if what < 0.62:
        order = g.choice(["", "prio", "prio DESC", "prio NULLS LAST", "owner COLLATE NOCASE", "lower(owner) DESC, prio", "date(due)", "score DESC NULLS FIRST", "z", "z DESC, id DESC", "tag, id DESC", "julianday(due) DESC"])
        where = f" WHERE {condition(g, 1)}" if g.random() < 0.6 else ""
        return f"{head}{where}{' ORDER BY ' + order if order else ''} LIMIT {g.choice([0, 1, 2, 3, -1])}"
    if update and what > 0.95:
        return g.choice(["UPDATE bug SET owner = p.name FROM person p WHERE p.id = bug.prio", f"UPDATE bug SET prio = p.n FROM person p WHERE p.name = bug.owner AND {simple(g)}"])
    rest = f" AND {simple(g)}" if g.random() < 0.3 else ""
    return f"{head} WHERE {whole(g)}{rest}"


# ---------------------------------------------------------------- the real run
BLOCKED = "a constraint of the database stops the statement"          # a taken key, a STRICT column; the preview does not say it: approval is refused


def copy_of(db):
    c = sqlite3.connect(":memory:", isolation_level=None)
    db.backup(c)
    return c


def in_words(sql):
    """(head, WHERE, ORDER BY, LIMIT) of a write that ends with LIMIT, each word looked for outside all parentheses and texts; None for any other write"""
    at, depth = {}, 0
    for m in re.finditer(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[()]|\b(?:WHERE|ORDER BY|LIMIT)\b", sql):
        word = m.group(0)
        if word in "()":
            depth += 1 if word == "(" else -1
        elif depth == 0 and word[0] not in "'\"":
            at[word] = m.span()
    if "LIMIT" not in at:
        return None
    end = at["LIMIT"][0]
    order = sql[at["ORDER BY"][1]:end].strip() if "ORDER BY" in at else None
    cut = at["ORDER BY"][0] if order else end
    where = sql[at["WHERE"][1]:cut].strip() if "WHERE" in at else None
    return sql[:at["WHERE"][0] if where else cut].strip(), where, order, sql[at["LIMIT"][1]:].strip()


def for_real(db, sql):
    """runs the statement on a copy of the database: {key: (old row or None, new row or None)} of the rows that it touched, and the bug table after it. sqlite3.Error if the database refuses it"""
    copy = copy_of(db)
    copy.execute("PRAGMA foreign_keys = ON")
    # the log and its triggers of the service came along in the copy: they are taken out, so that the statement runs in the database of its owner
    for (name, kind) in copy.execute("SELECT name, type FROM sqlite_master WHERE name GLOB '_[idku]_*' OR name GLOB '_log_*'").fetchall():
        copy.execute(f"DROP {kind} IF EXISTS {name}")
    old = {r[0]: r for r in copy.execute("SELECT * FROM bug")}
    copy.execute("CREATE TEMP TABLE touched(id)")
    for event, row in (("UPDATE", "OLD"), ("DELETE", "OLD"), ("INSERT", "NEW")):
        copy.execute(f"CREATE TEMP TRIGGER see_{event} AFTER {event} ON main.bug BEGIN INSERT INTO touched VALUES ({row}.id); END")
    limited = in_words(sql)
    if limited:
        head, where, order, n = limited
        keys = [r[0] for r in copy.execute(f"SELECT id FROM bug {'WHERE ' + where if where else ''} ORDER BY {order + ', id' if order else 'id'} LIMIT {n}")]
        sql = f"{head} WHERE id IN ({', '.join(map(str, keys)) or 'NULL'})"
    copy.execute("BEGIN")
    copy.execute(sql)
    copy.execute("COMMIT")
    after = {r[0]: r for r in copy.execute("SELECT * FROM bug")}
    effect = {k: (old.get(k), after.get(k)) for k, in copy.execute("SELECT id FROM touched")}
    rows = copy.execute("SELECT * FROM bug ORDER BY id").fetchall()
    copy.close()
    return effect, rows


def outcome(effect):
    """what a person is promised: which rows go, and which values the changed rows get"""
    return sorted((k, repr(new)) if new is None else (k, "new", *(repr(x) for i, x in enumerate(new) if old is None or repr(old[i]) != repr(x))) for k, (old, new) in effect.items())


def against(db, sql, plan, parts, rows):
    """why the preview is not what the real run does, or None. A statement that a constraint of the database stops has no effect to compare: BLOCKED"""
    listed = rows[plan.before:]
    try:
        effect, _ = for_real(db, sql)
    except sqlite3.IntegrityError:
        return BLOCKED
    if plan.kind == "insert":
        if plan.cls == "row":
            return f"keys said to be taken: {rows}" if rows else None
        names = [c.name for c in plan.tree.this.expressions]
        want = sorted(repr(tuple(new[BUG.index(c)] for c in names)) for _, new in effect.values())
        # the listing of an INSERT from a query holds the values before the column types convert them
        have = sorted(repr(stored(db, names, r)) for r in rows)
        return None if want == have else f"new rows {want} listed {have}"
    keys = sorted(r[0] for r in listed)
    if keys != sorted(effect):
        return f"rows changed {sorted(effect)} listed {keys}"
    names = parts[-1].names if plan.cls != "reads" else None
    for r in listed:
        old, new = effect[r[0]]
        if names is not None:
            for name, value in zip(names, r[1:]):
                if name in BUG and repr(old[BUG.index(name)]) != repr(value):
                    return f"old value of {name} in row {r[0]}: {old[BUG.index(name)]!r} listed {value!r}"
        if plan.kind == "update":
            for (column, _), i in zip(plan.sets, plan.new_at):
                kept = stored(db, [column], (r[i],))[0]
                if repr(kept) != repr(new[BUG.index(column)]):
                    return f"new value of {column} in row {r[0]}: {new[BUG.index(column)]!r} listed {r[i]!r}"
    return None


def stored(db, names, values):
    """the values as columns of these names keep them: the database of the test converts them itself, in a table of the same types (ANY: without a type)"""
    types = {r[1]: "" if r[2].upper() == "ANY" else r[2] for r in db.execute("PRAGMA table_info(bug)")}
    k = sqlite3.connect(":memory:", isolation_level=None)
    k.execute("CREATE TABLE k(" + ", ".join(f"{n} {types[n]}" for n in names) + ")")
    k.execute(f"INSERT INTO k VALUES ({', '.join('?' * len(names))})", values)
    kept = k.execute("SELECT * FROM k").fetchone()
    k.close()
    return kept


# ---------------------------------------------------------------- others
def row(g, table, key):
    return (key, *(g.choice(VALUES[c]) for c in SCHEMA[table][1][1:]))


def convert(g, table, strict, r):
    """a value that a STRICT table takes: its columns of a declared type refuse what they cannot hold"""
    if strict and table == "bug":
        r = list(r)
        if r[3] is not None:
            r[3] = int(r[3])
    return tuple(r)


def somebody_writes(g, db, strict, start):
    """one transaction of up to three writes; now and then everything is put back as it was"""
    db.execute("BEGIN")
    if g.random() < 0.15:
        for table, rows in start.items():
            db.execute(f"DELETE FROM {table}")
            db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(SCHEMA[table][1]))})", rows)
    for _ in range(g.randint(1, 3)):
        table = "bug" if g.random() < 0.75 else "person"
        k, what = g.randint(1, 12 if table == "bug" else 4), g.randrange(10)
        if what == 0:
            db.execute(f"DELETE FROM {table} WHERE id = ?", (k,))
        elif what == 1:
            db.execute(f"INSERT OR REPLACE INTO {table} VALUES ({', '.join('?' * len(SCHEMA[table][1]))})", convert(g, table, strict, row(g, table, k)))
        elif what == 2 and start[table]:
            db.execute(f"INSERT OR REPLACE INTO {table} VALUES ({', '.join('?' * len(SCHEMA[table][1]))})", g.choice(start[table]))
        elif what == 3:
            db.execute(f"UPDATE OR IGNORE {table} SET id = ? WHERE id = ?", (g.randint(1, 30), k))
        else:
            column = g.choice(SCHEMA[table][1][1:])
            value = g.choice(VALUES[column])
            if strict and table == "bug" and column == "prio" and value is not None:
                value = int(value)
            db.execute(f"UPDATE {table} SET {column} = ? WHERE id = ?", (value, k))
    db.execute("COMMIT")


# ---------------------------------------------------------------- one database
def one(seed, folder, count, writes=14):
    g = random.Random(seed)
    strict = sqlite3.sqlite_version_info >= (3, 37) and g.random() < 0.3
    path = os.path.join(folder, f"{seed}.db")
    others = sqlite3.connect(path, isolation_level=None)
    others.execute("PRAGMA synchronous = OFF")
    for ddl in tables(strict):
        others.execute(ddl)
    start = {"bug": [convert(g, "bug", strict, row(g, "bug", k)) for k in range(1, g.randint(3, 11))], "person": [row(g, "person", k) for k in range(1, g.randint(2, 5))]}
    for table, rows in start.items():
        others.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(SCHEMA[table][1]))})", rows)
    desk = Approvals(path, SCHEMA)
    desk.db.execute("PRAGMA synchronous = OFF")
    open_, wrong = {}, []

    def fail(sql, why):
        wrong.append((seed, sql, why))

    def shown_of(p):
        sql = desk.watch.open[p][0].sql
        try:
            return for_real(others, sql)[0]
        except sqlite3.IntegrityError:
            return None

    for attempt in range(60):
        if len(open_) == 4:
            break
        sql = statement(g, 100 + attempt)
        count["statements proposed"] += 1
        try:
            p, _ = desk.propose(sql)
        except Refused as e:
            count["refused"] += 1
            count["refused: " + re.sub(r"[\d'\"(].*", "", str(e))[:60]] += 1
            continue
        plan = desk.watch.open[p][0]
        count["accepted"] += 1
        count["accepted, class " + plan.cls] += 1
        why = against(others, sql, plan, desk.watch.open[p][1], desk.shown[p])
        if why == BLOCKED:
            count["accepted, stopped by a constraint at the real run"] += 1
        elif why:
            fail(sql, "at the proposal: " + why)
        open_[p] = [sql, True, shown_of(p)]

    for _ in range(writes):
        somebody_writes(g, others, strict, start)
        news = desk.news()
        for p, state in open_.items():
            sql, said, at_first = state
            said = state[1] = news.get(p, said)
            try:
                plan, now, parts = desk._preview(sql, desk.watch.open[p][0].cls)
            except Refused as e:
                count["a preview anew is refused after writes"] += 1
                if said and not desk.again:
                    # approval would be refused, so nothing untrue can be written; counted, and looked at apart
                    count["  of these, said to be true"] += 1
                continue
            same = sorted(map(repr, now)) == sorted(map(repr, desk.shown[p]))
            count["comparisons"] += 1
            count["comparisons, preview still true" if same else "comparisons, preview no longer true"] += 1
            if said != same or desk.look(p)["holds"] != said:
                fail(sql, f"said {said}, a preview anew says {same}")
            why = against(others, sql, plan, parts, now)
            if why == BLOCKED:
                count["previews anew that a constraint stops"] += 1
            elif why:
                fail(sql, "a preview anew: " + why)
            if said and at_first is not None:
                effect = shown_of(p)
                count["previews said to be true, held against a real run"] += 1
                if effect is None:                          # the key of an INSERT from a query has been taken since: the approval is refused by the database
                    count["  of these, stopped by a constraint since"] += 1
                elif outcome(effect) != outcome(at_first):
                    fail(sql, f"said to be true, but the effect changed from {outcome(at_first)} to {outcome(effect)}")
        if open_ and g.random() < 0.08:                    # a refresh: the preview of the same write, as things are now
            p = g.choice(sorted(open_))
            try:
                desk.refresh(p)
            except Refused:
                count["refresh refused"] += 1
            else:
                count["refreshed"] += 1
                open_[p][1:] = [True, shown_of(p)]
    if open_:
        p = g.choice(sorted(open_))
        sql, said, _ = open_[p]
        before = others.execute("SELECT * FROM bug ORDER BY id").fetchall()
        try:
            effect_rows = for_real(others, sql)[1]
        except sqlite3.IntegrityError:
            effect_rows = None                              # then the approval has to be refused, or find the preview changed
        version = desk.look(p)["version"]
        try:
            done = desk.approve(p, version)
        except Refused:
            done = None
            count["approval refused"] += 1
        after = others.execute("SELECT * FROM bug ORDER BY id").fetchall()
        if done:
            count["approvals written"] += 1
            if repr(after) != repr(effect_rows):
                fail(sql, f"the approval wrote {after}, the statement on a copy gives {effect_rows}")
        else:
            count["approvals not written"] += 1
            if repr(after) != repr(before):
                fail(sql, "nothing was to be written, the table changed")
            if done is False and said and not desk.again:
                fail(sql, "said to be true, and the approval found it changed")
    desk.db.close()
    others.close()
    return wrong


def run(seeds):
    count, wrong = collections.Counter(), []
    with tempfile.TemporaryDirectory() as folder:
        for seed in seeds:
            try:
                wrong += one(seed, folder, count)
            except Exception as e:                          # a fault of the package, or of this program
                wrong.append((seed, "", f"{type(e).__name__}: {e}"))
            for f in os.listdir(folder):
                os.remove(os.path.join(folder, f))
    return count, wrong


def test_previews_against_real_execution():
    count, wrong = run(range(60))
    assert not wrong, wrong[:3]
    assert count["accepted"] > 150 and count["comparisons"] > 2000 and count["approvals written"] > 5


def main():
    import argparse
    import platform
    p = argparse.ArgumentParser(description="previews of random statements against real execution")
    p.add_argument("databases", type=int, nargs="?", default=500)
    p.add_argument("--first", type=int, default=0)
    a = p.parse_args()
    count, wrong = run(range(a.first, a.first + a.databases))
    print(f"seeds {a.first} to {a.first + a.databases - 1}; Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}")
    for k in sorted(count):
        print(f"{count[k]:9d}  {k}")
    print(f"{len(wrong):9d}  differences")
    for w in wrong[:30]:
        print(w)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
