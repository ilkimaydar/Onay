"""the watchers against a brute-force oracle: after every change the preview query is run again on the whole table"""
import os, sqlite3, sys
from hypothesis import given, settings, strategies as st
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, "..")]
from watch.hosts import SQLiteHost, Watch
from watch.plan import Plan

S = {"bug": ("id", ["id", "owner", "status", "prio"]), "person": ("id", ["id", "name"])}
STATEMENTS = ["UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'", "DELETE FROM bug WHERE NOT (prio > 1) OR status IS NULL", "UPDATE bug SET prio = prio + 1 WHERE prio < 3",
              "DELETE FROM bug WHERE owner = 'ann' ORDER BY prio, id LIMIT 2", "DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", "DELETE FROM bug WHERE prio = (SELECT MIN(prio) FROM bug)",
              "DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 1)", "INSERT INTO bug (id, owner, status, prio) VALUES (2, 'cy', 'open', 1)",
              "DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id < 3)", "UPDATE bug SET prio = 0 WHERE owner NOT IN (SELECT name FROM person)", "DELETE FROM bug WHERE NOT EXISTS (SELECT 1 FROM person WHERE person.name = bug.owner)",
              "DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b JOIN person p ON b.owner = p.name WHERE b.prio > 1) OR status = 'done'"]
row = st.tuples(st.sampled_from(["ann", "ben", None]), st.sampled_from(["open", "done", None]), st.sampled_from([0, 1, 2, 3, None]))
change = st.one_of(st.tuples(st.just("bug"), st.integers(1, 4), st.one_of(st.none(), row)), st.tuples(st.just("person"), st.just(1), st.sampled_from(["ann", "ben", None])))


def brute_force_holds(db, sql, shown):
    """the slow answer: the complete preview, computed again from the tables, equals the shown one"""
    run = lambda q, a=(): db.execute(q, a).fetchall()
    return sorted(Plan(sql, S).preview(run)[0], key=repr) == shown


def write(db, table, key, new):
    db.execute(f"DELETE FROM {table} WHERE id = ?", (key,)) if new is None else db.execute(f"INSERT OR REPLACE INTO {table} VALUES (?{', ?' * len(new if table == 'bug' else [new])})", (key, *(new if table == "bug" else [new])))


@settings(max_examples=300, deadline=None)
@given(st.sampled_from(STATEMENTS), st.lists(st.one_of(st.none(), row), min_size=4, max_size=4), st.lists(change, min_size=1, max_size=8), st.booleans())
def test_watchers_against_brute_force(sql, start, changes, old_rows_too):
    db = sqlite3.connect(":memory:", isolation_level=None); db.execute("PRAGMA recursive_triggers = ON")          # REPLACE then also logs the deletion
    db.executescript("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, prio INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT); INSERT INTO person VALUES (1, 'ann');")
    for k, r in enumerate(start, 1):
        if r is not None: write(db, "bug", k, r)
    h = SQLiteHost(db, S, old_rows_too); [h.govern(t) for t in S]
    p = Plan(sql, S); rows, parts = p.preview(h.run); shown = sorted(rows, key=repr); w = Watch(h, sums=old_rows_too); w.add(1, p, parts); assert p.exact
    for table, key, new in changes:
        write(db, table, key, new); w.step()
        assert w.open[1][2].holds == brute_force_holds(db, sql, shown), (sql, table, key, new)
