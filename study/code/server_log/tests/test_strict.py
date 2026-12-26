"""what a server checks and SQLite does not: one refusal recorded from a real server, others by hand, and everything that the job sends"""
import os, random, re, sys
import pytest
pytest.importorskip("pglast")
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "exp")]
import cost, exact, server, standin as S, strict
from common import ordered
from pgwatch import PgPlan
T = {t: [(c, S.KIND[exact.TYPES[t][c]]) for c in cols] for t, (_, cols) in exact.SCHEMA.items()}
# Recorded on 2026-12-26T01:43:31.911Z from PostgreSQL 16.16 (run CP5-60b_server_log, stdout_all.txt): ERROR:  ORDER BY "prio" is ambiguous at character 171
RECORDED = "SELECT bug.id, bug.owner, bug.status, bug.prio, bug.n, (CASE WHEN n > 1 THEN 1 ELSE prio END), (prio) FROM bug AS bug WHERE ((status = 'done' OR owner = 'ann')) ORDER BY prio DESC, bug.id LIMIT 1"


def session(): return strict.Session(lambda: T)


def test_the_refusal_of_the_real_server():
    with pytest.raises(strict.Refused, match='ORDER BY "prio" is ambiguous'): session().check(RECORDED)
    assert RECORDED.index("prio DESC") + 1 == 171             # the place that the server named
    session().check(RECORDED.replace("ORDER BY prio", "ORDER BY bug.prio"))


BAD = {"SELECT bug.id FROM bug WHERE owner = 3": "operator does not exist: text = int", "SELECT bug.id FROM bug WHERE prio = 'high'": "invalid input syntax for type int", "SELECT bug.id FROM bug WHERE n": "must be type boolean", "SELECT bug.id FROM bug WHERE owner = 'ann' AND n": "must be type boolean", "SELECT bug.id FROM bug WHERE owner = \"ann\"": 'column "ann" does not exist',
       "SELECT bug.id FROM bug AS b": 'missing FROM-clause entry for table "bug"', "SELECT id FROM bug, person": 'column reference "id" is ambiguous', "SELECT bug.id FROM bugs": 'relation "bugs" does not exist', "SELECT bug.nothing FROM bug": "does not exist", "SELECT n / 2 FROM bug": "a division", "SELECT owner + 1 FROM bug": "operator does not exist", "SELECT bug.id FROM bug WHERE n LIKE '1%'": "~~",
       "SELECT CASE WHEN n > 1 THEN 1 ELSE owner END FROM bug": "CASE types", "SELECT COALESCE(n, 'none') FROM bug": "invalid input syntax", "SELECT COALESCE(owner, n) FROM bug": "COALESCE types", "SELECT bug.id FROM bug WHERE owner IN ('ann', 3)": "operator does not exist", "SELECT owner, COUNT(*) FROM bug": "must appear in the GROUP BY", "SELECT owner FROM bug GROUP BY owner HAVING n > 1": "must appear in the GROUP BY",
       "SELECT bug.id FROM bug WHERE COUNT(*) > 1": "not allowed in WHERE", "SELECT SUM(owner) FROM bug": "does not exist", "SELECT MAX(COUNT(*)) FROM bug": "nested", "SELECT bug.id FROM bug WHERE n = (SELECT n, prio FROM bug)": "only one column", "SELECT bug.id FROM bug WHERE owner IN (SELECT n FROM bug)": "operator does not exist", "SELECT 1 AS p, bug.id FROM bug UNION ALL SELECT 2 AS p FROM bug": "same number of columns",
       "SELECT bug.id FROM bug UNION ALL SELECT bug.owner FROM bug": "UNION types", "SELECT bug.id, (CASE WHEN n > 1 THEN 1 ELSE prio END) FROM bug ORDER BY prio": "means the output column", "SELECT DISTINCT bug.owner FROM bug ORDER BY n": "must appear in select list", "INSERT INTO bug VALUES (1, 'ann', 'open', 1, 1, 1)": "more expressions", "INSERT INTO bug(id, owner) VALUES (1)": "more target columns", "INSERT INTO bug(id, n) VALUES (1, 'x')": "is of type int but expression is of type unknown",
       "UPDATE bug SET n = owner": "is of type int but expression is of type text", "UPDATE bug SET owner = 'a', owner = 'b'": "multiple assignments", "UPDATE bug SET nothing = 1": "does not exist", "DELETE FROM bug WHERE owner LIKE 'a\\%'": "backslash", "SELECT x.id FROM unnest('{}'::integer[]) AS x(id, a)": "1 columns available but 2", "EXECUTE q(1)": "does not exist", "SELECT version() FROM bug": "nobody has looked at", "SELECT bug.id::text::integer FROM bug": "nobody has looked at"}


@pytest.mark.parametrize("sql", BAD)
def test_what_the_server_would_refuse(sql):
    with pytest.raises(strict.Refused, match=re.escape(BAD[sql])): session().check(sql)


def test_reserved_words_are_refused_by_the_grammar():
    for q in ("SELECT u.id FROM user AS u WHERE u.end = 1 ORDER BY order", "UPDATE bug SET desc = 1", "SELECT bug.id FROM bug LIMIT 1, 2"):
        with pytest.raises(Exception) as e: session().check(q)
        assert "syntax" in str(e.value) and not isinstance(e.value, strict.Refused)


def test_prepared_statements_belong_to_one_connection():
    a, b = session(), session(); a.check("PREPARE q(integer[], varchar[]) AS SELECT u.id, (u.a = 'k') FROM unnest($1, $2) AS u(id, a)"); a.check("EXECUTE q('{}'::integer[], ARRAY['k', NULL]::varchar[])"); a.check("EXPLAIN EXECUTE q(ARRAY[1, NULL]::integer[], ARRAY[NULL]::varchar[])")
    for s, q, why in ((a, "PREPARE q AS SELECT bug.id FROM bug", "already exists"), (b, "EXECUTE q('{}'::integer[], '{}'::varchar[])", "does not exist"), (a, "EXECUTE q('{}'::integer[])", "wrong number"), (a, "EXECUTE q('{}'::varchar[], '{}'::varchar[])", "is of type int")):
        with pytest.raises(strict.Refused, match=why): s.check(q)


def test_every_given_statement_is_one_that_postgresql_takes():
    r = random.Random(5); s = session()
    for _ in range(400): [s.check(exact.statement(r, c)) for c in exact.ROWS + exact.SUMS + exact.BOTH]
    near = ["UPDATE bug SET owner = 'u1' WHERE product = 'A' AND status = 'NEW' AND owner <> 'u1'", "UPDATE bug SET status = 'X', resolution = '' WHERE component = 'it''s' AND version = '1' AND status <> 'X' AND resolution <> ''"]; import bugs
    t = strict.Session(lambda: {"bug": [("id", "int")] + [(c, "text") for c in bugs.COLS]}); [t.check(q) for v in exact.variety(near, [5, 6], r, 50).values() for q in v]


def test_the_order_of_the_servers_own_answer():
    """for every form of an order and of a new value: the rule of the names is kept, and the rows are those of the preview"""
    c = S.Cluster("", "l", "logical"); c.create("small"); con = c.connect("small"); exact.tables(con); r = random.Random(2); [con.do(f"INSERT INTO bug VALUES ({', '.join('NULL' if x is None else repr(x) for x in exact.bug(r, k))})") for k in range(1, 13)]; n = 0
    for order in ("n", "prio DESC", "owner, n DESC", "n NULLS FIRST", "prio DESC NULLS LAST", "n % 2, id DESC"):
        for new in ("owner = 'ben'", "n = n + 1", "status = 'done', prio = 0", "prio = CASE WHEN n > 1 THEN 1 ELSE prio END", "n = prio", "owner = CASE WHEN n > 1 THEN status ELSE owner END"):
            for table in ("bug", "bug b"): p = PgPlan(f"UPDATE {table} SET {new} WHERE id IN (SELECT id FROM bug ORDER BY {order} LIMIT 5)", exact.SCHEMA); assert p.cls == "first"; rows, parts = p.preview(con.query); q = p.look(parts); assert len(q) == 1 and ordered(con.query(q[0])) == ordered(rows) and [x[0] for x in con.query(q[0])] == [x[0] for x in rows]; n += 1
    assert n == 72


def test_the_triggers_and_their_text():
    cols = ["product", "status"]; t = {"bug": [("id", "int"), ("product", "text"), ("status", "text")]}
    for old in (False, True):
        s = strict.Session(lambda: t); create, body, trig = cost.trigger(cols, old); s.check(create); t["_log_bug"] = [("seq", "big"), ("_key", "int"), ("_new", "bool"), ("id", "int"), ("product", "text"), ("status", "text")] + ([("_old", "bool"), ("old_id", "int"), ("old_product", "text"), ("old_status", "text")] if old else [])
        s.check(body); s.body(body); s.check(trig); wrong = body.replace("NEW.status", "NEW.state", 1); s.check(wrong); s.body(wrong)
        with pytest.raises(strict.Refused, match="new.state does not exist"): s.check(trig)
        del t["_log_bug"]


def test_the_texts_of_the_server_part(monkeypatch):
    """the questions to the catalog that only server.py asks"""
    monkeypatch.setitem(strict.CALLS, "current_database", ((), "name")); src = open(os.path.join(H, "..", "server.py")).read(); more = {"pg_stat_activity": [("pid", "int"), ("backend_type", "text"), ("datname", "name")], "pg_replication_slots": [("slot_name", "name"), ("database", "name"), ("active", "bool"), ("active_pid", "int")], "pg_publication": [("pubname", "name")]}
    monkeypatch.setattr(strict, "SYSTEM", {**strict.SYSTEM, **more}); s = session(); n = 0
    for q in re.findall(r'(?:do|query)\("(SELECT [^"]+)"', src): s.check(q.replace("%s::pg_lsn", "'0/0'::pg_lsn").replace("%s", "'w'")) if "pg_create_logical" not in q else None; n += 1
    assert n >= 9


def test_the_stand_in_keeps_the_rules_for_visitors():
    c = S.Cluster("", "l", "logical"); c.create("a"); con = c.connect("a"); exact.tables(con)
    with pytest.raises(RuntimeError, match="already exists"): c.create("a")
    with pytest.raises(RuntimeError, match="accessed by other users"): c.copy("a", "w")
    con.do("PREPARE q AS SELECT bug.id FROM bug")
    b = c.connect("a")
    with pytest.raises(strict.Refused): b.query("EXECUTE q")
    b.close(); con.close(); c.copy("a", "w"); st = c.stream("w", None, ["bug"])
    with pytest.raises(RuntimeError, match='slot "w" already exists'): c.stream("a", None, ["bug"])
    with pytest.raises(RuntimeError, match="stays in use"): c.unslot("w")
    with pytest.raises(RuntimeError, match="active logical replication slot"): c.copy("a", "w")
    with pytest.raises(RuntimeError, match="already closed"): con.query("SELECT 1")
    st.close(); c.unslot("w"); many = " UNION ALL ".join(f"SELECT {i} AS p, bug.id FROM bug" for i in range(1001)); assert con.closed and c.connect("w").query(many) == []; st = c.stream("w", None, ["bug"]); x = c.connect("w"); c.clean(); assert st.closed and x.closed and not c.slots
