"""python -m pytest tests: refuse rather than guess. What the service accepts changes exactly the listed rows, to the listed values; the rest is refused, with the reason.

Every case goes through the service on a new database file. The database is the judge: all its tables are compared before and after."""
import os
import sqlite3

import pytest

from onay import Approvals, Plan, Refused, guard

BUG = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, tag TEXT UNIQUE, prio INT);"
PERSON = "CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, n INT, data BLOB);"
TABLES = BUG + PERSON
FILL = "INSERT INTO bug VALUES (1,'ann','05',1),(2,'ben','x',2),(3,'cy','5',3); INSERT INTO person VALUES (1,'ann',5,x'00ff'),(2,'ben',2,x''),(3,'zed',7,NULL);"
SCHEMA = {"bug": ("id", ["id", "owner", "tag", "prio"]), "person": ("id", ["id", "name", "n", "data"])}
NEW = "INSERT INTO bug (id, owner, tag, prio) VALUES (9, 'z', 'x', 0)"


def service(tmp_path, ddl=TABLES, fill=FILL, setup=(), schema=SCHEMA):
    path = str(tmp_path / "t.db")
    db = sqlite3.connect(path, isolation_level=None); db.executescript(ddl); db.executescript(fill); db.close()
    a = Approvals(path, schema)
    for s in setup:
        a.db.execute(s)
    return a


def contents(a):
    names = [r[0] for r in a.db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%' AND name NOT GLOB '_log_*' ORDER BY name")]
    columns = {t: [r[1] for r in a.db.execute(f"PRAGMA table_info({t})")] for t in names}
    return {(t, r[0]): dict(zip(columns[t], r)) for t in names for r in a.db.execute(f"SELECT * FROM {t}")}


def exact(a, sql):
    """proposed and approved: the changed rows are the listed ones and hold the listed new values; returns the class"""
    pid, _ = a.propose(sql); plan = a.watch.open[pid][0]; listed = a.shown[pid][plan.before:]; before = contents(a)
    assert a.approve(pid)
    after = contents(a)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    if plan.kind == "insert":
        assert changed and not changed & set(before) and {t for t, _ in changed} == {"bug"}
        return plan.cls
    assert changed <= {("bug", r[0]) for r in listed}
    if plan.kind == "delete":
        assert changed == {("bug", r[0]) for r in listed} and not changed & set(after)
    else:
        assert set(after) == set(before)
        for r in listed:                                    # a listed row whose value stays as it was is not in `changed`
            stored, shown = [after["bug", r[0]][c] for c, _ in plan.sets], [r[i] for i in plan.new_at]
            assert all(x == y or str(x) == str(y) for x, y in zip(stored, shown)), (stored, shown)      # '7' listed, 7 stored: the column's type
    return plan.cls


def refusal(a, sql):
    """the reason that the proposal is refused with; nothing may be written or left open"""
    before = contents(a)
    with pytest.raises(Refused) as e:
        a.propose(sql)
    assert contents(a) == before and not a.watch.open and not a.db.in_transaction
    return str(e.value)


# ---- forms of a statement
FORMS = [
    *[(f"UPDATE OR {w} bug SET tag = 'x' WHERE id = 1", "conflict clause") for w in ("REPLACE", "IGNORE", "FAIL", "ABORT", "ROLLBACK")],
    (NEW.replace("INSERT", "INSERT OR REPLACE"), "conflict clause"),
    (NEW.replace("INSERT", "INSERT OR IGNORE"), "conflict clause"),
    (NEW + " ON CONFLICT(tag) DO UPDATE SET owner = 'up'", "conflict clause"),
    (NEW + " ON CONFLICT DO NOTHING", "conflict clause"),
    (NEW.replace("INSERT", "REPLACE"), "one UPDATE, DELETE or INSERT"),
    ("DELETE FROM bug WHERE id = 1; DELETE FROM person", "one UPDATE, DELETE or INSERT"),
    ("WITH person AS (SELECT 'ben' AS name) DELETE FROM bug WHERE owner IN (SELECT name FROM person)", "WITH"),
    ("WITH bug AS (SELECT 2 AS id) DELETE FROM bug WHERE id IN (SELECT id FROM bug)", "WITH"),
    ("DELETE FROM bug WHERE owner IN (WITH person AS (SELECT 'ben' AS name) SELECT name FROM person)", "WITH"),
    ("DELETE FROM bug WHERE owner = (WITH x AS (SELECT 'cy' AS name) SELECT name FROM x)", "WITH"),
    ("DELETE FROM main.bug WHERE id = 1", "schema prefix"),
    ("DELETE FROM bug WHERE owner IN (SELECT name FROM main.person)", "schema prefix"),
    ("INSERT INTO bug DEFAULT VALUES", "DEFAULT VALUES"),
    ("DELETE FROM bug WHERE prio > 1 ORDER BY prio", "ORDER BY without LIMIT"),
    ("DELETE FROM bug WHERE owner IN person", "name of a table"),
    ("DELETE FROM bug WHERE owner NOT IN person", "name of a table"),
    *[(f"DELETE FROM bug WHERE prio < {f}", "changes by itself") for f in ("date()", "time('now')", "datetime()", "julianday()", "unixepoch()", "strftime('%s')", "strftime('%s', lower('NOW'))",
                                                                          "timediff('now', '2000-01-01')", "CURRENT_TIME", "random()", "changes()", "total_changes()", "last_insert_rowid()",
                                                                          'date("now")', 'julianday("NOW")', "strftime('%s', \"now\")", 'datetime("subsec")', "datetime('subsecond')",
                                                                          'date((("now")))', 'unixepoch("now", \'start of day\')', "date(/* no time */)", "strftime('%Y')")],
    # a time value that the statement works out may come to 'now': refused, whatever it comes to
    *[(f"DELETE FROM bug WHERE tag < {f}", "worked out by the statement") for f in (
        "date('no' || 'w')", "date(x'6e6f77')", "date(CAST(x'6e6f77' AS TEXT))", "date(char(110, 111, 119))", "date(substr('xnow', 2))", "date(trim(' now '))", "date(replace('nxw', 'x', 'o'))",
        """julianday(json_extract('["now"]', '$[0]'))""", "timediff(tag, 'no' || 'w')", "date((SELECT name FROM person WHERE id = 1))", "datetime(lower(owner))")],
    # other spellings of the clock are not SQLite and are refused when the database runs the preview
    *[(f"DELETE FROM bug WHERE tag < {f}", "database refuses") for f in ("CURDATE()", "SYSDATE", "LOCALTIMESTAMP", "UTC_DATE")],
    *[(f"DELETE FROM bug {tail}", "not kept in the log of changes") for tail in ("WHERE rowid = 1", "WHERE _rowid_ < 3", "WHERE oid = 2", "ORDER BY rowid DESC LIMIT 2",
                                                                                "ORDER BY _rowid_ LIMIT 1", "WHERE prio > 0 ORDER BY oid LIMIT 1", "WHERE id IN (SELECT rowid FROM person)")],
    ("UPDATE bug SET owner = 'q' ORDER BY rowid LIMIT 1", "not kept in the log of changes"),
    ("UPDATE bug SET rowid = 9 WHERE id = 3", "unknown column"),
    ("UPDATE bug SET id = 9 WHERE id = 3", "the key itself"),
    ("UPDATE bug SET prio = CASE WHEN id < 3 THEN 9 ELSE (SELECT MAX(prio) FROM bug) END", "subquery in SET"),
    ("UPDATE bug SET prio = coalesce(owner, (SELECT MAX(prio) FROM bug))", "subquery in SET"),
    ("UPDATE bug SET prio = (SELECT MAX(b.prio) FROM bug b WHERE b.owner = bug.owner) + 1", "subquery in SET"),
    ("UPDATE bug SET owner = (SELECT owner FROM bug b WHERE b.id = bug.id + 1)", "subquery in SET"),
    ("UPDATE bug SET owner = p.name FROM person p WHERE p.id > bug.id", "several new values"),
    ("DELETE FROM bug WHERE CAST(tag AS STRING) = 5", "does not read this statement"),
    ("DELETE FROM bug WHERE typeof(CAST(prio AS DECIMAL(10, 2))) = 'integer'", "does not read this statement"),
    ("DELETE FROM bug WHERE id = ?", "database refuses"),
]


@pytest.mark.parametrize("sql, why", FORMS, ids=[s for s, _ in FORMS])
def test_refused_form(tmp_path, sql, why):
    assert why in refusal(service(tmp_path), sql)


# ---- what only the database knows
def table(tag="tag TEXT UNIQUE", tail="", key="id INTEGER PRIMARY KEY"):
    return f"CREATE TABLE bug({key}, owner TEXT, {tag}, prio INT{tail});" + PERSON


DECLARED = [table("tag TEXT UNIQUE ON CONFLICT REPLACE"), table("tag TEXT UNIQUE ON CONFLICT IGNORE"), table("tag TEXT NOT NULL ON CONFLICT REPLACE DEFAULT 'd'"),
            table(tail=", UNIQUE(owner, prio) ON CONFLICT REPLACE"), table(key="id INTEGER PRIMARY KEY ON CONFLICT REPLACE")]


@pytest.mark.parametrize("ddl", DECLARED)
def test_conflict_clause_in_the_table(tmp_path, ddl):
    a = service(tmp_path, ddl=ddl)
    assert "ON CONFLICT" in refusal(a, "UPDATE bug SET tag = 'x' WHERE id = 1")
    assert "ON CONFLICT" in refusal(a, NEW)
    assert exact(a, "DELETE FROM bug WHERE id = 2") == "row"          # a deletion resolves no conflict


TRIGGERS = [("CREATE TRIGGER casc AFTER DELETE ON bug BEGIN DELETE FROM person WHERE name = OLD.owner; END", "DELETE FROM bug WHERE id = 1"),
            ("CREATE TRIGGER casc AFTER UPDATE OF owner ON bug BEGIN DELETE FROM bug WHERE id = 3; END", "UPDATE bug SET owner = 'q' WHERE id = 1"),
            ("CREATE TRIGGER casc AFTER INSERT ON bug BEGIN UPDATE person SET name = 'new' WHERE id = 1; END", NEW.replace("'x'", "'y'")),
            ("CREATE TRIGGER casc BEFORE DELETE ON bug BEGIN SELECT RAISE(IGNORE); END", "DELETE FROM bug WHERE id = 1"),
            ("CREATE TEMP TRIGGER casc AFTER DELETE ON main.bug BEGIN DELETE FROM person; END", "DELETE FROM bug WHERE id = 1"),
            ("CREATE TRIGGER casc AFTER INSERT ON _log_bug BEGIN DELETE FROM person; END", "DELETE FROM bug WHERE id = 1")]


@pytest.mark.parametrize("trigger, sql", TRIGGERS)
def test_trigger_on_the_way_of_the_write(tmp_path, trigger, sql):
    assert "trigger casc" in refusal(service(tmp_path, setup=(trigger,)), sql)


def test_trigger_of_another_event_does_not_run(tmp_path):
    a = service(tmp_path, setup=("CREATE TRIGGER casc AFTER INSERT ON bug BEGIN DELETE FROM person; END",))
    assert exact(a, "DELETE FROM bug WHERE id = 1") == "row"


def noted(action, column="bug INT", target="id"):
    return TABLES + f"CREATE TABLE note(id INTEGER PRIMARY KEY, {column} REFERENCES bug({target}) {action});"


ACTIONS = [(noted("ON DELETE CASCADE"), 1, "DELETE FROM bug WHERE id = 1"), (noted("ON DELETE SET NULL"), 1, "DELETE FROM bug WHERE id = 1"),
           (noted("ON DELETE SET DEFAULT"), 1, "DELETE FROM bug WHERE id = 1"), (noted("ON UPDATE CASCADE", "bug TEXT", "tag"), "'05'", "UPDATE bug SET tag = 'zz' WHERE id = 1")]


@pytest.mark.parametrize("ddl, ref, sql", ACTIONS)
def test_foreign_key_action(tmp_path, ddl, ref, sql):
    fill = FILL + f"INSERT INTO note VALUES (5, {ref});"
    assert "foreign-key action" in refusal(service(tmp_path, ddl=ddl, fill=fill), sql)          # the service switches foreign keys on
    os.mkdir(tmp_path / "off")
    assert exact(service(tmp_path / "off", ddl=ddl, fill=fill, setup=("PRAGMA foreign_keys = OFF",)), sql) == "row"          # switched off by hand: no action runs


def test_foreign_key_action_on_the_table_itself(tmp_path):
    a = service(tmp_path, ddl="CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, tag TEXT, prio INT REFERENCES bug(id) ON DELETE CASCADE);" + PERSON,
                fill="INSERT INTO bug VALUES (1,'a','a',NULL),(2,'b','b',1);")
    assert "foreign-key action" in refusal(a, "DELETE FROM bug WHERE id = 1")


def test_foreign_key_without_action(tmp_path):
    a = service(tmp_path, ddl=noted("ON DELETE RESTRICT"), fill=FILL + "INSERT INTO note VALUES (5, 1);")
    assert exact(a, "DELETE FROM bug WHERE id = 2") == "row"
    pid, _ = a.propose("DELETE FROM bug WHERE id = 1")
    with pytest.raises(Refused, match="FOREIGN KEY"):
        a.approve(pid)
    assert ("bug", 1) in contents(a) and not a.db.in_transaction


def test_constraint_checked_at_commit(tmp_path):
    a = service(tmp_path, ddl=noted("DEFERRABLE INITIALLY DEFERRED"), fill=FILL + "INSERT INTO note VALUES (5, 1);")
    pid, _ = a.propose("DELETE FROM bug WHERE id = 1"); before = contents(a)
    with pytest.raises(Refused, match="FOREIGN KEY"):
        a.approve(pid)
    assert contents(a) == before and not a.db.in_transaction


def test_refresh_that_is_refused_keeps_the_preview(tmp_path):
    a = service(tmp_path); pid, _ = a.propose("DELETE FROM bug WHERE id = 1"); before = a.look(pid)
    a.db.execute("CREATE TRIGGER casc AFTER DELETE ON bug BEGIN DELETE FROM person; END")
    with pytest.raises(Refused, match="trigger casc"):
        a.refresh(pid)
    assert a.look(pid) == before and not a.db.in_transaction
    a.db.execute("DROP TRIGGER casc")
    a.refresh(pid)
    assert a.approve(pid) and ("bug", 1) not in contents(a)


def test_a_refused_statement_keeps_the_news_for_the_next_call(tmp_path):
    a = service(tmp_path); pid, _ = a.propose("DELETE FROM bug WHERE prio > 2")
    a.db.execute("UPDATE bug SET prio = 9 WHERE id = 1")
    with pytest.raises(Refused):
        a.propose("DELETE FROM main.bug")
    assert a.step() == {pid: False}


def test_what_cannot_be_read_is_refused(tmp_path):
    a = service(tmp_path)
    for sql in ("UPDATE bug SET WHERE", "DELETE FROM bug WHERE owner = 'x", "DELETE FROM bug WHERE prio > 1 AND"):
        assert "no SQL that can be read" in refusal(a, sql)


def test_table_of_the_same_name_elsewhere(tmp_path):
    a = service(tmp_path, setup=("CREATE TEMP TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, tag TEXT, prio INT)",))
    assert "temp" in refusal(a, "DELETE FROM bug WHERE id = 1")


def test_column_that_the_log_does_not_hold(tmp_path):
    a = service(tmp_path, schema={"bug": ("id", ["id", "owner", "prio"]), "person": SCHEMA["person"]})
    assert "log of changes" in refusal(a, "DELETE FROM bug WHERE tag = 'x'")


def test_schema_changed_by_another_connection(tmp_path):
    a = service(tmp_path); a.propose("DELETE FROM bug WHERE id = 3")                  # the connection has now compiled these statements once
    other = sqlite3.connect(a.db.execute("PRAGMA database_list").fetchone()[2], isolation_level=None)
    other.execute("CREATE TRIGGER casc AFTER DELETE ON bug BEGIN DELETE FROM person; END")
    with pytest.raises(Refused, match="trigger casc"):          # nothing in between: the service has not looked at the file since
        a.propose("DELETE FROM bug WHERE id = 3")
    assert list(a.watch.open) == ["1"] and not a.db.in_transaction
    other.execute("DROP TRIGGER casc"); other.close()
    assert exact(a, "DELETE FROM bug WHERE id = 3") == "row"


@pytest.mark.parametrize("value", ["9007199254740993", "'9007199254740993'", "id + 9007199254740992"])
def test_new_value_that_the_column_would_round(tmp_path, value):
    ddl = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, tag TEXT, prio INT, w REAL);" + PERSON
    schema = {"bug": ("id", ["id", "owner", "tag", "prio", "w"]), "person": SCHEMA["person"]}
    a = service(tmp_path, ddl=ddl, fill="INSERT INTO bug VALUES (1,'a','a',1,0.5);", schema=schema)
    assert "would round" in refusal(a, f"UPDATE bug SET w = {value} WHERE id = 1")
    assert exact(a, f"UPDATE bug SET prio = {value}, w = 9007199254740992 WHERE id = 1") == "row"          # a column of whole numbers keeps it
    rows = f"INSERT INTO bug (id, owner, tag, prio, w) SELECT id + 1, owner, 'b', 0, {value} FROM bug WHERE id = 1"          # its listing is the new rows
    assert "would round" in refusal(a, rows)
    assert exact(a, rows.replace(str(value), "0.25")) == "reads"


# ---- what the watcher has to see
def somebody(a):
    return sqlite3.connect(a.db.execute("PRAGMA database_list").fetchone()[2], isolation_level=None)


def test_statement_that_raises_an_error_on_new_rows(tmp_path):
    a = service(tmp_path); pid, _ = a.propose("DELETE FROM bug WHERE abs(prio) = 1"); qid, _ = a.propose("UPDATE bug SET owner = 'q' WHERE id = 2")
    other = somebody(a)
    other.execute("UPDATE bug SET prio = -9223372036854775807 - 1 WHERE id = 3")          # abs() of it overflows
    assert a.news() == {pid: False} and not a.look(pid)["holds"] and a.look(qid)["holds"]
    with pytest.raises(Refused, match="overflow"):
        a.approve(pid)
    other.execute("UPDATE bug SET owner = 'z' WHERE id = 2")
    assert a.news() == {qid: False}                                                      # the other previews are still watched
    other.execute("UPDATE bug SET prio = 3 WHERE id = 3"); other.execute("UPDATE bug SET owner = 'ben' WHERE id = 2")
    assert a.news() == {pid: True, qid: True} and a.approve(pid) and a.approve(qid) and not a.again
    other.close()


def test_only_the_columns_that_are_read_are_watched(tmp_path):
    a = service(tmp_path); plan = Plan("DELETE FROM bug WHERE prio > (SELECT AVG(b.prio) FROM bug b WHERE b.owner = bug.tag)", SCHEMA)
    _, parts = plan.preview(a.host.run)
    assert plan.cls == "reads" and sorted(p.names for p in parts) == [["owner", "prio"], ["tag", "prio"]]          # a change elsewhere costs no run of the preview


def test_column_without_a_type(tmp_path):
    ddl = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, tag TEXT, prio INT, z);" + PERSON
    schema = {"bug": ("id", ["id", "owner", "tag", "prio", "z"]), "person": SCHEMA["person"]}
    a = service(tmp_path, ddl=ddl, fill="INSERT INTO bug VALUES (1,'a','a',7,5); INSERT INTO person VALUES (1,'ann',5,NULL),(2,'ben',2,NULL);", schema=schema)
    pid, _ = a.propose("UPDATE bug SET prio = z / (SELECT count(*) FROM person)")             # 5 / 2 is 2, 5.0 / 2 is 2.5
    qid, _ = a.propose("UPDATE bug SET owner = z WHERE id = 1")
    other = somebody(a); other.execute("UPDATE bug SET z = 5.0"); other.close()
    assert a.news() == {pid: False, qid: False}                                             # qid: owner would become '5.0', not '5'
    assert not a.approve(pid) and not a.approve(qid)                                        # 5.0 is not the 5 that was shown
    a.refresh(qid)
    assert a.approve(qid) and contents(a)["bug", 1]["owner"] == "5.0"
    assert exact(a, "UPDATE bug SET prio = (SELECT z FROM bug WHERE id = 1) WHERE id = 1") == "reads"


# ---- the commit itself
def test_trigger_made_after_the_proposal(tmp_path):
    a = service(tmp_path); pid, _ = a.propose("DELETE FROM bug WHERE id = 1")
    a.db.execute("CREATE TRIGGER casc AFTER DELETE ON bug BEGIN DELETE FROM person; END"); before = contents(a)
    with pytest.raises(Refused, match="trigger casc"):
        a.approve(pid)
    assert contents(a) == before and not a.db.in_transaction and pid in a.watch.open


@pytest.mark.parametrize("sql, lie, why", [
    ("DELETE FROM bug WHERE prio > 1", lambda rows: rows[:1], "other rows"),
    ("UPDATE bug SET owner = 'q' WHERE prio > 1", lambda rows: [(1, *rows[0][1:]), rows[1]], "other rows"),
    ("UPDATE bug SET owner = 'q' WHERE prio > 1", lambda rows: [(r[0], *r[1:-1], "p") for r in rows], "other values"),
])
def test_write_that_differs_from_the_listing_is_not_kept(tmp_path, sql, lie, why):
    a = service(tmp_path); pid, _ = a.propose(sql); plan = a.watch.open[pid][0]; before = contents(a)
    a.db.execute("BEGIN IMMEDIATE")
    with pytest.raises(Refused, match=why):
        guard.write(a.host, plan, lie(a.shown[pid]))
    a.db.execute("ROLLBACK")
    assert contents(a) == before


# ---- accepted statements: exactly the listed rows and values
ACCEPTED = [
    ("DELETE FROM bug WHERE prio > 1", "row"), ("UPDATE bug SET prio = prio + 1, owner = 'q' WHERE prio < 3", "row"), ("DELETE FROM bug AS b WHERE b.id = 2", "row"),
    ("UPDATE bug SET prio = '7' WHERE id = 1", "row"), ("DELETE FROM bug ORDER BY prio DESC LIMIT 2", "first"), ("UPDATE bug SET owner = 'q' WHERE prio > 0 LIMIT 1", "first"),
    ("DELETE FROM bug WHERE prio = (SELECT MAX(prio) FROM bug)", "extreme"), ("DELETE FROM bug WHERE owner = (SELECT name FROM person WHERE id = 1)", "lookup"),
    ("UPDATE bug SET owner = (SELECT name FROM person WHERE id = 2) WHERE id = 1", "lookup"), ("UPDATE bug SET tag = (SELECT data FROM person WHERE id = 1) WHERE id = 1", "reads"),
    ("UPDATE bug SET owner = (SELECT name FROM person WHERE id < 2) WHERE id = 3", "chain"), ("DELETE FROM bug WHERE owner IN (SELECT name FROM person WHERE id < 3)", "chain"),
    ("DELETE FROM bug WHERE prio > (SELECT AVG(prio) FROM bug)", "reads"), ("UPDATE bug SET owner = p.name FROM person p WHERE p.id = bug.prio", "reads"),
    ("UPDATE bug SET prio = (SELECT MAX(prio) FROM bug) + 1", "reads"),                                       # worked out before the first row changes
    (NEW.replace("'x'", "'y'"), "row"), ("INSERT INTO bug (id, owner, tag, prio) SELECT id + 10, name, name, 0 FROM person", "reads"),
    # read wrongly before: the selection inside looks at the row outside, returns no row, or has a column of the row outside
    ("DELETE FROM bug WHERE owner = tag AND prio = (SELECT MAX(prio) FROM bug b WHERE b.owner = bug.tag)", "reads"),
    ("DELETE FROM bug WHERE owner IS NOT (SELECT name FROM person WHERE id = 1 LIMIT 0)", "reads"),
    ("DELETE FROM bug WHERE owner IS NOT (SELECT name FROM person WHERE id = 1 LIMIT 1 OFFSET 1)", "reads"),
    ("DELETE FROM bug WHERE owner = (SELECT bug.owner FROM person WHERE id = 1)", "reads"),
    # a text column against a number that was looked up: SQLite compares them as numbers, '05' is 5
    ("DELETE FROM bug WHERE tag = (SELECT n FROM person WHERE id = 1)", "reads"), ("DELETE FROM bug WHERE tag IN (SELECT n FROM person)", "reads"),
    # one value taken from several rows: the database says which
    ("UPDATE bug SET owner = (SELECT name FROM person WHERE id > 0 ORDER BY name DESC) WHERE id = 1", "reads"),
    ("UPDATE bug SET owner = (SELECT name FROM person WHERE id > 0 ORDER BY name) WHERE id = 1", "reads"),
    ("UPDATE bug SET owner = (SELECT p.name FROM person p JOIN bug b ON p.id = b.prio WHERE b.id > 1) WHERE id = 1", "reads"),
]


@pytest.mark.parametrize("sql, cls", ACCEPTED, ids=[s for s, _ in ACCEPTED])
def test_accepted(tmp_path, sql, cls):
    assert exact(service(tmp_path), sql) == cls


@pytest.mark.parametrize("sql, change", [
    ("DELETE FROM bug WHERE (owner, prio) IN (SELECT * FROM (SELECT name, n FROM person))", "UPDATE person SET n = 1 WHERE id = 1"),
    ("DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b JOIN person p USING (id) WHERE p.n > 6)", "UPDATE person SET n = 9 WHERE id = 1"),
    ("DELETE FROM bug WHERE id IN (SELECT id FROM bug NATURAL JOIN person)", "UPDATE person SET id = 30 WHERE id = 3"),
])
def test_columns_read_without_being_named_are_watched(tmp_path, sql, change):
    a = service(tmp_path); pid, _ = a.propose(sql)
    other = sqlite3.connect(a.db.execute("PRAGMA database_list").fetchone()[2], isolation_level=None); other.execute(change); other.close()
    assert a.news() == {pid: False} and not a.approve(pid)


COMMON = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, n INT); CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT, n INT);"


@pytest.mark.parametrize("sql", [
    "DELETE FROM bug WHERE id IN (SELECT b.id FROM bug b JOIN person p USING (n))",
    "DELETE FROM bug WHERE id IN (SELECT id FROM bug NATURAL JOIN person)",
])
def test_a_join_column_that_is_not_the_key_is_watched(tmp_path, sql):
    a = service(tmp_path, ddl=COMMON, fill="INSERT INTO bug VALUES (1,'ann',5),(2,'ben',2); INSERT INTO person VALUES (1,'ann',5),(2,'ben',7);",
                schema={"bug": ("id", ["id", "owner", "n"]), "person": ("id", ["id", "name", "n"])})
    pid, _ = a.propose(sql)
    other = somebody(a); other.execute("UPDATE person SET n = 9 WHERE id = 1"); other.close()
    assert a.news() == {pid: False} and not a.approve(pid)


def test_a_preview_from_the_rows_read_stays_one(tmp_path):
    a = service(tmp_path); pid, _ = a.propose("UPDATE bug SET owner = (SELECT name FROM person WHERE id > 0 ORDER BY name DESC) WHERE id = 1")
    other = sqlite3.connect(a.db.execute("PRAGMA database_list").fetchone()[2], isolation_level=None)
    other.execute("DELETE FROM person WHERE id < 3"); other.close()                  # one row is left: the value is the same
    assert a.news() == {} and a.approve(pid) and contents(a)["bug", 1]["owner"] == "zed"


def test_the_class_follows_the_rows_of_each_preview(tmp_path):
    a = service(tmp_path); plan = Plan("UPDATE bug SET owner = (SELECT name FROM person WHERE id < 2) WHERE id = 1", SCHEMA)
    seen = []
    for change in (None, "UPDATE person SET id = 0 WHERE id = 2", "DELETE FROM person WHERE id = 0"):          # one row, two rows, one row
        if change:
            a.db.execute(change)
        rows, _ = plan.preview(a.host.run); seen.append((plan.cls, plan.exact, [r[plan.new_at[0]] for r in rows[plan.before:]]))
    assert [(c, e) for c, e, _ in seen] == [("chain", True), ("reads", False), ("chain", True)] and seen[0][2] == seen[2][2] == ["ann"]
