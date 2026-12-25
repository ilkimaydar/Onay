"""python -m onay.selftest: proposals of agents while others write. After every transaction the answer of the watcher is compared with the preview computed again."""
import os
import random
import sqlite3
import sys
import tempfile

from . import Approvals, Plan, Refused, SQLiteHost, Watch, __version__

SCHEMA = {"bug": ("id", ["id", "owner", "status", "votes"]), "account": ("name", ["name", "closed"])}
CREATE = "CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT, votes INTEGER); CREATE TABLE account(name TEXT PRIMARY KEY, closed INTEGER)"
WRITES = ["UPDATE bug SET owner = 'Ben' WHERE owner = 'Ann' AND status = 'open'", "DELETE FROM bug WHERE status = 'closed' AND votes < 3", "UPDATE bug SET votes = votes + 1 WHERE id IN (3, 5, 8)",
          "UPDATE bug SET status = 'closed' WHERE votes BETWEEN 2 AND 6",
          "UPDATE bug SET owner = 'Eda' WHERE status = 'open' AND owner IN (SELECT name FROM account WHERE closed = 1)",      # through another table: exact, because the preview records what was found there
          "UPDATE bug SET votes = 0 WHERE votes > (SELECT AVG(votes) FROM bug)"]                                                # an average: the query is run again before a notice


def one_write(g, db, start):
    """a small transaction of somebody else; every third one puts a row back as it was at the start"""
    db.execute("BEGIN")
    if g.random() < 0.33:
        db.execute("INSERT OR REPLACE INTO bug VALUES (?,?,?,?)", g.choice(start))
    for _ in range(g.randint(1, 3)):
        k = g.randint(1, 30)
        if g.random() < 0.2:
            db.execute("UPDATE account SET closed = 1 - closed WHERE name = ?", (g.choice(["Ann", "Ben", "Eda"]),))
            continue
        g.choice([lambda: db.execute("UPDATE bug SET status = ? WHERE id = ?", (g.choice(["open", "closed"]), k)), lambda: db.execute("UPDATE bug SET owner = ? WHERE id = ?", (g.choice(["Ann", "Ben", "Eda"]), k)),
                  lambda: db.execute("DELETE FROM bug WHERE id = ?", (k,)), lambda: db.execute("INSERT OR REPLACE INTO bug VALUES (?,?,?,?)", (k, g.choice(["Ann", "Ben"]), "open", g.randint(0, 9)))])()
    db.execute("COMMIT")


def main():
    ok = []

    def check(name, good):
        ok.append(bool(good))
        print(f"{'PASS' if good else 'FAIL'}  {name}", flush=True)
    with tempfile.TemporaryDirectory() as d:
        wrong = steps = broken = back = 0
        for seed in range(12):
            g, f = random.Random(seed), os.path.join(d, f"{seed}.db")
            other = sqlite3.connect(f, isolation_level=None)
            other.executescript(CREATE)
            other.executemany("INSERT INTO account VALUES (?,?)", [("Ann", 0), ("Ben", 1), ("Eda", 0)])
            start = [(i, g.choice(["Ann", "Ben", "Eda"]), g.choice(["open", "closed"]), g.randint(0, 9)) for i in range(1, 25)]
            other.executemany("INSERT INTO bug VALUES (?,?,?,?)", start)
            desk, says = Approvals(f, SCHEMA), {}
            for sql in WRITES:
                says[desk.propose(sql)[0]] = True
            for _ in range(40):
                one_write(g, other, start)
                news = desk.news()
                for p in says:
                    now = sorted(map(repr, Plan(desk.watch.open[p][0].sql, SCHEMA).preview(desk.host.run)[0])) == sorted(map(repr, desk.shown[p]))
                    broken, back = broken + (says[p] and not now), back + (now and not says[p])
                    says[p] = news.get(p, says[p])
                    wrong, steps = wrong + (says[p] != now), steps + 1
            other.close()
            desk.db.close()
        check(f"notice equals the preview computed again: {steps - wrong} of {steps} times; {broken} previews stopped being true, {back} became true again", wrong == 0 and broken > 20 and back > 0)
        f = os.path.join(d, "a.db")
        other = sqlite3.connect(f, isolation_level=None)
        other.executescript(CREATE)
        other.executemany("INSERT INTO bug VALUES (?,?,?,?)", [(12, "Ann", "open", 1), (17, "Ann", "open", 2), (40, "Ben", "open", 0)])
        desk = Approvals(f, SCHEMA)
        p, _ = desk.propose(WRITES[0])
        other.execute("UPDATE bug SET status = 'closed' WHERE id = 17")
        news, look = desk.news(), desk.look(p)
        check("the notice names the row", news == {p: False} and [x["row"] for x in look["differs"]] == [17])
        check("an outdated approval writes nothing", desk.approve(p) is False and other.execute("SELECT owner FROM bug WHERE id = 12").fetchone() == ("Ann",))
        desk.refresh(p)
        check("the new preview can be approved, and only its rows are written", desk.approve(p) is True and other.execute("SELECT id, owner FROM bug ORDER BY id").fetchall() == [(12, "Ben"), (17, "Ann"), (40, "Ben")])
        said = []
        for bad in (lambda: Approvals(os.path.join(d, "none.db"), SCHEMA), lambda: Approvals(f, {"bugs": ("id", ["id"])}), lambda: Approvals(f, {"bug": ("id", ["id", "titel"])}), lambda: Approvals(f, {"bug": ["id", "votes"]}),
                    lambda: desk.approve("7"), lambda: desk.propose("UPDATE bug SET WHERE"), lambda: desk.propose("DELETE FROM bug WHERE stat = 'open'")):
            try:
                bad()
            except ValueError as e:
                said.append(len(str(e)) > 20 and "\x1b" not in str(e))
        check("a wrong file, table, column, schema, number and statement are refused in words", said == [True] * 7)
        read = desk.tidy()
        left, _ = desk.propose("DELETE FROM bug WHERE votes > 1")
        other.execute("UPDATE bug SET votes = 0 WHERE id = 17")
        check(f"after {read} rows of the log were removed the next notice comes all the same", read > 0 and desk.news() == {left: False})
        desk.leave()
        rest = [x[0] for x in other.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite%'")]
        other.execute("UPDATE bug SET votes = 9 WHERE id = 12")
        check("leave() takes the log and the triggers out of the database", sorted(rest) == ["account", "bug"])
        try:
            Plan("UPDATE bug SET owner = 'x' WHERE RANDOM() > 0", SCHEMA)
            check("a statement with chance in it is refused", False)
        except Refused:
            check("a statement with chance in it is refused", True)
        db = sqlite3.connect(":memory:", isolation_level=None)
        db.executescript(CREATE)
        db.execute("INSERT INTO bug VALUES (1, 'Ann', 'open', 0)")
        host = SQLiteHost(db, SCHEMA)
        for table in SCHEMA:
            host.govern(table)
        plan, w = Plan(WRITES[0], SCHEMA), Watch(host)
        w.add(1, plan, plan.preview(host.run)[1])
        db.execute("INSERT INTO bug VALUES (2, 'Ann', 'open', 0)")
        check("watching inside a program of your own", w.step() == {1: False})
    print(f"onay {__version__}: {sum(ok)} of {len(ok)} checks passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
