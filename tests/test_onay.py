"""python -m pytest tests: the notice against the statement itself. After every write of somebody else the proposed statement runs on a copy of the database; a preview holds exactly as long as this
gives the same rows with the same old and new values as at the start. Statements, tables and writes are drawn by hypothesis, NULL among the values."""
import random
import re
import sqlite3
import tempfile

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from onay import Approvals, Plan, Refused

COLUMNS = ["id", "owner", "status", "votes"]
SCHEMA = {"bug": ("id", COLUMNS)}
OWNER, STATUS, VOTES = ["Ann", "Ben", None], ["open", "closed"], [0, 1, 2, 3, 5, None]

quoted = lambda v: "NULL" if v is None else repr(v)
simple = st.one_of(st.sampled_from(["owner = 'Ann'", "owner <> 'Ben'", "owner IS NULL", "status = 'open'", "status LIKE 'clo%'", "votes BETWEEN 1 AND 3", "votes IS NOT NULL", "id % 2 = 0"]),
                   st.integers(0, 5).map(lambda n: f"votes > {n}"), st.lists(st.integers(1, 12), min_size=1, max_size=4, unique=True).map(lambda v: f"id IN ({', '.join(map(str, v))})"))
conditions = st.recursive(simple, lambda c: st.one_of(st.tuples(c, st.sampled_from(["AND", "OR"]), c).map(lambda t: f"({t[0]} {t[1]} {t[2]})"), c.map(lambda x: f"NOT ({x})")), max_leaves=4)
wholes = st.one_of(conditions, st.sampled_from(["votes = (SELECT MAX(votes) FROM bug)", "votes = (SELECT MIN(votes) FROM bug WHERE status = 'open') AND status = 'open'", "votes > (SELECT AVG(votes) FROM bug)"]))
changes = st.sampled_from(["owner = 'Eda'", "status = 'closed'", "votes = votes + 1", "votes = 0, status = 'open'", "owner = NULL", "votes = CASE WHEN status = 'open' THEN 9 ELSE votes END"])
statements = st.one_of(st.tuples(changes, wholes).map(lambda t: f"UPDATE bug SET {t[0]} WHERE {t[1]}"), wholes.map(lambda w: f"DELETE FROM bug WHERE {w}"))


def effect(db, sql):
    """what the statement would do now, as a preview lists it: for every row that it touches the key, the old values of the columns that it names, and the new values of those that it sets.
    With an average, whose inputs no row shows, only the key and the columns that are set are listed"""
    copy = sqlite3.connect(":memory:", isolation_level=None)
    db.backup(copy)
    copy.execute("CREATE TEMP TABLE touched(id, o1, o2, o3, n1, n2, n3)")
    copy.execute("CREATE TEMP TRIGGER u AFTER UPDATE ON main.bug BEGIN INSERT INTO touched VALUES (OLD.id, OLD.owner, OLD.status, OLD.votes, NEW.owner, NEW.status, NEW.votes); END")
    copy.execute("CREATE TEMP TRIGGER d AFTER DELETE ON main.bug BEGIN INSERT INTO touched VALUES (OLD.id, OLD.owner, OLD.status, OLD.votes, 0, 0, 0); END")
    copy.execute(sql)
    named = [c in (sql.split(" WHERE ")[0] if "AVG" in sql else re.sub(r"\(SELECT.*?\)", "", sql)) for c in COLUMNS[1:]]
    is_set = [f"{c} = " in sql.split(" WHERE ")[0] for c in COLUMNS[1:]]
    rows = {(r[0], *(v for v, n in zip(r[1:4], named) if n), *(v for v, n in zip(r[4:], is_set) if n)) for r in copy.execute("SELECT * FROM touched")}
    after = copy.execute("SELECT * FROM bug ORDER BY id").fetchall()
    copy.close()
    return rows, after


def somebody_writes(g, db, start):
    """one transaction of up to three writes; now and then a row is put back as it was at the start"""
    db.execute("BEGIN")
    for _ in range(g.randint(1, 3)):
        k = g.randint(1, 12)
        what = g.randrange(5)
        if what == 0:
            db.execute("DELETE FROM bug WHERE id = ?", (k,))
        elif what == 1:
            db.execute("INSERT OR REPLACE INTO bug VALUES (?,?,?,?)", (k, g.choice(OWNER), g.choice(STATUS), g.choice(VOTES)))
        elif what == 2:
            db.execute("INSERT OR REPLACE INTO bug VALUES (?,?,?,?)", g.choice(start))
        else:
            column, values = g.choice([("owner", OWNER), ("status", STATUS), ("votes", VOTES)])
            db.execute(f"UPDATE bug SET {column} = ? WHERE id = ?", (g.choice(values), k))
    db.execute("COMMIT")


@settings(max_examples=60, deadline=None)
@given(st.lists(statements, min_size=1, max_size=3), st.integers(0, 2**32 - 1))
def test_the_notice_comes_exactly_when_the_effect_changes(proposed, seed):
    g = random.Random(seed)
    start = [(i, g.choice(OWNER), g.choice(STATUS), g.choice(VOTES)) for i in range(1, 11)]
    with tempfile.TemporaryDirectory() as folder:
        path = folder + "/a.db"
        others = sqlite3.connect(path, isolation_level=None)
        others.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, votes INTEGER)")
        others.executemany("INSERT INTO bug VALUES (?,?,?,?)", start)
        desk = Approvals(path, SCHEMA)
        shown = {desk.propose(sql)[0]: (sql, effect(others, sql)[0]) for sql in proposed}
        says = dict.fromkeys(shown, True)
        for _ in range(12):
            somebody_writes(g, others, start)
            says.update(desk.news())
            for p, (sql, at_first) in shown.items():
                assert says[p] == (effect(others, sql)[0] == at_first), sql
                assert desk.look(p)["holds"] == says[p]
        p, (sql, at_first) = next(iter(shown.items()))                    # the approval writes what was shown, or nothing
        now, after = effect(others, sql)
        before = others.execute("SELECT * FROM bug ORDER BY id").fetchall()
        assert desk.approve(p) == (now == at_first)
        assert others.execute("SELECT * FROM bug ORDER BY id").fetchall() == (after if now == at_first else before)
        desk.leave()
        assert [n for n, in others.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")] == ["bug"]
        desk.db.close()
        others.close()


@pytest.mark.parametrize("sql", ["UPDATE bug SET votes = RANDOM()", "DELETE FROM bug WHERE RANDOM() > 0", "SELECT * FROM bug", "DROP TABLE bug", "UPDATE pet SET owner = 'Ann'"])
def test_a_statement_that_cannot_be_previewed_is_refused(sql):
    with pytest.raises((Refused, ValueError)):
        Plan(sql, SCHEMA)
