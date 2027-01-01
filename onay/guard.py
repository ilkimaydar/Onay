"""guard.py: what only the database can say, for the service (SQLite).

The planner works a preview out from its reading of the statement and from the rows of the governed tables. The database can do more
than the statement says, or read it in another way. The rule is to refuse rather than guess.
  check()    before a preview: as SQLite compiles it, the write changes its table in main and that table's log and nothing else (no
             other trigger, no foreign-key action, no table of the same name elsewhere), the definition of the table has no
             ON CONFLICT REPLACE or IGNORE, and SQLite reads the statement as the planner does
  confirm()  after a preview: the log can answer what the watcher will ask, and the database selects the listed rows
  write()    inside the approving transaction: the statement runs; Refused unless the log and the count of changed rows show exactly
             the listed rows, and an updated row holds the listed new values; then the caller rolls back
"""
import collections
import re
import sqlite3
import sys

import sqlglot
import sqlglot.expressions as E

from .plan import Refused

ALIASES = {"substring": "substr", "ceiling": "ceil", "pow": "power", "string_agg": "group_concat"}        # one function under two names
ALLOW = None if sys.version_info >= (3, 11) else lambda *a: sqlite3.SQLITE_OK                            # 3.10 cannot take an authorizer out
KINDS = {"delete": sqlite3.SQLITE_DELETE, "update": sqlite3.SQLITE_UPDATE, "insert": sqlite3.SQLITE_INSERT}


def program(db, sql, args=()):
    """the program that SQLite compiles for a statement: equal programs, equal effects"""
    text, db.text_factory = db.text_factory, lambda b: b.decode("utf-8", "surrogateescape")              # a blob in a program is no text
    try:
        return [(r[1], r[2], r[3], r[4], re.sub(r"^(\w+)\(", lambda m: ALIASES.get(m[1], m[1]) + "(", str(r[5])), r[6]) for r in db.execute("EXPLAIN " + sql, args)]
    finally:
        db.text_factory = text


def effects(db, sql):
    """what SQLite's authorizer reports while it compiles a write: every change as (action, table, column, schema, trigger),
    the names of the triggers and views at work, and the other schemas that are read"""
    changes, at_work, elsewhere = [], set(), set()

    def look(action, a, b, schema, source):
        if source is not None:
            at_work.add(source.lower())
        if action in KINDS.values():
            changes.append((action, a.lower(), b.lower() if action == sqlite3.SQLITE_UPDATE else "", schema, source and source.lower()))
        elif action == sqlite3.SQLITE_READ and schema not in (None, "main"):
            elsewhere.add(f"{schema}.{a}")
        return sqlite3.SQLITE_OK

    db.set_authorizer(look)
    try:
        program(db, sql)
    finally:
        db.set_authorizer(ALLOW)
    return changes, at_work, elsewhere


def declared(db, table):
    """ON CONFLICT REPLACE or IGNORE in the definition of a table: the word, or None"""
    row = db.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ? COLLATE NOCASE", (table,)).fetchone()
    words = [k.text.upper() for k in sqlglot.Dialect.get_or_raise("sqlite").tokenize(row[0])] if row else []
    return next((c for a, b, c in zip(words, words[1:], words[2:]) if (a, b) == ("ON", "CONFLICT") and c in ("REPLACE", "IGNORE")), None)


def faithful(db, plan):
    """the listing is built from the planner's rendering of the statement: SQLite has to compile that rendering to the same program"""
    theirs, mine = plan.sql, plan.tree
    if plan.limit is not None:       # SQLite does not compile ORDER BY and LIMIT in a write (the listed rows are named by key): both are taken off
        depth = 0
        for k in sqlglot.Dialect.get_or_raise("sqlite").tokenize(plan.sql):
            depth += {"L_PAREN": 1, "R_PAREN": -1}.get(k.token_type.name, 0)
            if depth == 0 and k.token_type.name in ("ORDER_BY", "LIMIT"):
                theirs = plan.sql[:k.start]
                break
        mine = mine.copy()
        mine.set("order", None)
        mine.set("limit", None)
    read = mine.sql(dialect="sqlite")
    if program(db, theirs) != program(db, read):
        raise Refused(f"SQLite does not read this statement as the preview would; the preview reads: {read}")


def current(db):
    """EXPLAIN compiles against the schema that the connection has loaded, and only a statement that runs loads a newer one:
    without this a trigger or foreign key that another connection has made would not be seen"""
    for _, name, _ in db.execute("PRAGMA database_list").fetchall():
        db.execute(f'SELECT count(*) FROM "{name}".sqlite_master').fetchone()


def check(db, plan):
    """Refused unless the write that approval would run does what the statement says and nothing more"""
    why = plan.unfollowed()
    if why:
        raise Refused(why)
    current(db)
    table, log = plan.table.lower(), "_log_" + plan.table.lower()
    own = {f"_{x}_{table}" for x in "idku"}
    logs = {f"_{x}_{t.lower()}" for t in plan.schema for x in "idku"}       # the triggers that write the logs
    changes, at_work, elsewhere = effects(db, plan.final([]))              # with LIMIT: the statement that names the rows by key
    triggers = {r[0].lower() for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' UNION ALL SELECT name FROM sqlite_temp_master WHERE type = 'trigger'")}
    others = sorted(at_work & triggers - logs)
    if others:
        raise Refused(f"the write would run the trigger {others[0]}, which can change rows that the preview does not list")
    if elsewhere:
        raise Refused(f"the statement reads {sorted(elsewhere)[0]}, which the preview does not watch")
    columns = [c for c, _ in plan.sets] if plan.kind == "update" else [""]
    said = collections.Counter((KINDS[plan.kind], table, c.lower(), "main") for c in columns)
    made = collections.Counter(x[:4] for x in changes if x[4] is None)
    for _, other, _, schema in made - said:
        if schema != "main":
            raise Refused(f"the write goes to {schema}.{other}, which the preview does not watch")
        raise Refused(f"a foreign-key action would change the table {other}: rows that the preview does not list")
    for action, other, _, schema, by in changes:
        if by is not None and (action, other, schema) != (sqlite3.SQLITE_INSERT, log, "main"):
            raise Refused(f"the trigger {by} does more than write the log")
    clause = declared(db, plan.table) if plan.kind != "delete" else None
    if clause:
        raise Refused(f"the table {plan.table} is declared with ON CONFLICT {clause}, which replaces or skips rows that the preview does not list")
    faithful(db, plan)


def new_values(plan, rows):
    """the listed new values as (column, value): those of an UPDATE, and those of an INSERT that reads rows, whose listing is the new rows"""
    if plan.kind == "update":
        return [(c, r[i]) for (c, _), i in zip(plan.sets, plan.new_at) for r in rows[plan.before:]]
    if plan.kind == "insert" and plan.cls == "reads":
        into = plan.tree.this
        names = [c.name for c in into.expressions] if isinstance(into, E.Schema) else plan.cols
        return [(c, v) for r in rows for c, v in zip(names, r)]
    return []                                   # an INSERT of given rows lists which keys are taken, not values


def rounded(host, plan, rows):
    """a column of floating-point numbers that would store a listed new value as another number: a large whole number, also as text"""
    declared = {r[0].lower(): (r[1] or "").upper() for r in host.run("SELECT name, type FROM pragma_table_info(?1)", (plan.table,))}
    for c, value in new_values(plan, rows):
        d = declared.get(c.lower(), "")
        if any(w in d for w in ("REAL", "FLOA", "DOUB")) and not any(w in d for w in ("INT", "CHAR", "CLOB", "TEXT", "BLOB")):      # SQLite's rules for REAL
            if not host.run("SELECT typeof(?1) NOT IN ('integer', 'text') OR CAST(?1 AS REAL) = CAST(?1 AS NUMERIC)", (value,))[0][0]:
                return c
    return None


def confirm(host, plan, rows, parts):
    """after the preview: the log can answer what the watcher will ask, and the database selects the rows that are listed"""
    try:
        for p in parts:
            program(host.db, p.select(host.newest(p.table)), (0,))
    except sqlite3.Error as e:
        raise Refused(f"the log of changes cannot answer this condition: {e}") from None
    c = rounded(host, plan, rows)
    if c:
        raise Refused(f"the column {c} holds floating-point numbers and would round a new value: the listed value would not be the stored one")
    if plan.kind == "insert":
        return
    listed = [r[0] for r in rows[plan.before:]]
    if plan.kind == "update" and (plan.tree.args.get("from_") or plan.tree.args.get("from")) and len(set(listed)) != len(listed):
        raise Refused("a row has several new values, one for each matching row of FROM: which one SQLite writes is not defined")
    if plan.cls in ("extreme", "lookup", "chain"):                # listed by the planner's own steps: the database is asked for the same rows
        where = f" WHERE {plan.where.this.sql(dialect='sqlite')}" if plan.where is not None else ""
        got = [r[0] for r in host.run(f"SELECT {plan.alias}.{plan.key} FROM {plan.table} AS {plan.alias}{where}")]
        if collections.Counter(got) != collections.Counter(listed):
            raise Refused("the database selects other rows than the preview")


def write(host, plan, rows):
    """runs the confirmed statement inside the caller's transaction; Refused if it changed anything but the listed rows, or put in other values"""
    db = host.db
    at, total = host.position(plan.table), db.total_changes
    try:
        db.execute(plan.final(rows)).fetchall()
    except sqlite3.Error as e:
        raise Refused(f"the database refuses the write: {e}") from None
    log = host.run(f"SELECT _key, _new FROM _log_{plan.table} WHERE seq > ?1", (at,))
    if plan.kind == "insert":
        given = plan.tree.expression
        good = len(log) == len(given.expressions if isinstance(given, E.Values) else rows) and all(new for _, new in log)
    else:
        good = collections.Counter(k for k, _ in log) == collections.Counter(r[0] for r in rows[plan.before:]) and all(bool(new) == (plan.kind == "update") for _, new in log)
    if not good or db.total_changes - total != 2 * len(log):                       # every changed row counts twice: itself and its line in the log
        raise Refused("the write changed other rows than the listed ones, so nothing was written")
    if plan.kind == "update":
        holds = f"SELECT 1 FROM {plan.table} WHERE {plan.key} = ?" + "".join(f" AND {c} IS ? COLLATE BINARY" for c, _ in plan.sets)
        if not all(host.run(holds, (r[0], *(r[i] for i in plan.new_at))) for r in rows[plan.before:]):
            raise Refused("the write put in other values than the listed ones, so nothing was written")
