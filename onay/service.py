"""service.py: approvals of writes on one SQLite file, and the same as a tool service (Model Context Protocol, revision 2026-07-28, Python SDK 2.x).

Tools: propose_write(sql) shows what a write would do and opens a preview; approve(preview) commits it if the preview,
computed again inside the committing transaction, is still the one that was shown; refresh(preview) shows the current
state under the same address; withdraw(preview).
Every open preview is a resource, preview://<number>. The server reads the log of changes every few milliseconds and sends
the protocol's own message "resource updated" when a preview stops being true, or becomes true again.
Run: python -m onay DATABASE.db '{"bug": ["id", ["id", "owner", ...]]}'

The steps are those of the service of our experiments (study/code/watch/service.py); here it also checks its inputs, says
in words what is wrong, and can take its log and its triggers out of the database again.
"""
import contextlib, json, os, re, sqlite3

import sqlglot

from .hosts import SQLiteHost, Watch
from .plan import Plan, Refused


class Approvals:
    """Approvals(path, {table: (key, [columns])}): previews of writes on one SQLite file, and a notice when one of them stops being true.

    propose(sql)     opens a preview; returns (its number, news)
    look(number)     what a person reads: statement, rows, listing, differs (the rows that have changed since), holds
    news()           changes since the last call: {number: True if the preview holds, False if it does not}
    refresh(number)  the preview of the same write in the current state
    approve(number)  computes the preview again inside the writing transaction and writes only if it is the one that was shown; True if written
    withdraw(number) closes a preview without writing
    tidy(), leave()  shorten the log; take log and triggers out of the database

    It adds to every table that you name a second table _log_<table> and four triggers, and switches the file to write-ahead logging. Use one object per file."""

    def __init__(self, path, schema):
        if not os.path.isfile(path):
            raise ValueError(f"there is no database file {str(path)!r}")
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10, cached_statements=2000)
        self.schema = self._checked(schema)
        self.before = self.db.execute("PRAGMA journal_mode").fetchone()[0]
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL")
        self.host = SQLiteHost(self.db, self.schema, stamp=True)
        for t in self.schema:
            self.host.govern(t); self.host.pos[t] = self.host.position(t)
        self.watch = Watch(self.host, together=True); self.shown = {}; self.changed = {}; self.n = 0; self.version = None
        self.now = {}                                             # previews that the log cannot decide: the rows of the last run

    def _checked(self, schema):
        """the tables and columns that were named, compared with the database"""
        out = {}
        for t, v in dict(schema).items():
            if not isinstance(v, (tuple, list)) or len(v) != 2 or isinstance(v[1], str) or not isinstance(v[0], str):
                raise ValueError(f"table {t!r}: give (key, [columns]), for example ('id', ['id', 'title'])")
            k, c = v[0], list(v[1])
            have = [r[1] for r in self.db.execute("SELECT * FROM pragma_table_info(?)", (t,))]
            if not have:
                names = [r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' AND name NOT LIKE '\\_log\\_%' ESCAPE '\\'")]
                raise ValueError(f"the database has no table {t!r}; it has {', '.join(names) or 'none'}")
            for x in [k, *c]:
                if x not in have:
                    raise ValueError(f"table {t!r} has no column {x!r}; it has {', '.join(have)}")
            out[t] = (k, c if k in c else [k, *c])
        if not out:
            raise ValueError("name at least one table: {table: (key, [columns])}")
        return out

    def _open(self, pid):
        """the number of an open preview, as text"""
        pid = str(pid)
        if pid not in self.watch.open:
            raise ValueError(f"there is no open preview {pid!r}; open are: {', '.join(self.watch.open) or 'none'}")
        return pid

    def _take(self, pid, sql):
        self.db.execute("BEGIN")                                  # one snapshot for the log and the preview
        try:
            said = self._step(); plan = Plan(sql, self.schema); rows, parts = plan.preview(self.host.run)
        except sqlglot.errors.ParseError as e:
            why = re.sub(r"<class '[\w.]*?(\w+)'>", lambda m: m.group(1).upper(), e.errors[0].get("description", "") if e.errors else "")
            raise Refused(f"this is no SQL that can be read ({why or 'syntax'})") from None
        except sqlite3.OperationalError as e:
            raise Refused(f"the database refuses the statement: {e}") from None
        finally:
            self.db.execute("COMMIT")
        self.watch.add(pid, plan, parts); self.shown[pid] = rows; self.changed.pop(pid, None)
        if not plan.exact:
            self.now[pid] = rows
        return said

    def propose(self, sql):
        """opens the preview of an UPDATE, DELETE or INSERT; returns (its number, news of the other previews). Nothing is written"""
        self.n += 1; pid = str(self.n); return pid, self._take(pid, sql)

    def refresh(self, pid):
        """the preview of the same write in the current state; returns the news of the other previews"""
        pid = self._open(pid); sql = self.watch.open[pid][0].sql; self.watch.drop(pid); self.now.pop(pid, None); return self._take(pid, sql)

    def withdraw(self, pid):
        """closes a preview without writing"""
        pid = self._open(pid); self.watch.drop(pid); self.shown.pop(pid); self.changed.pop(pid, None); self.now.pop(pid, None)

    def approve(self, pid):
        """computes the preview again inside the writing transaction and writes only if it is the one that was shown; True if written"""
        pid = self._open(pid); plan = self.watch.open[pid][0]; self.db.execute("BEGIN IMMEDIATE")
        try:
            now = Plan(plan.sql, self.schema).preview(self.host.run)[0]; same = self._same(now, pid)
            if same:
                self.db.execute(plan.final(now))
            self.db.execute("COMMIT" if same else "ROLLBACK")
        except BaseException:
            self.db.execute("ROLLBACK"); raise
        if same:
            self.withdraw(pid)
        return same

    def step(self):
        """previews whose answer has changed since the last call"""
        self.db.execute("BEGIN")                                  # one snapshot for the log and the tables
        try:
            return self._step()
        finally:
            self.db.execute("COMMIT")

    def _step(self):
        said = self.watch.step()
        for pid in [p for p in said if p in self.now]:            # rows that the statement reads have changed: one run of the preview query decides
            plan = self.watch.open[pid][0]; was = self._same(self.now[pid], pid); rows, parts = Plan(plan.sql, self.schema).preview(self.host.run)
            self.watch.drop(pid); self.watch.add(pid, plan, parts); self.now[pid] = rows; is_ = self._same(rows, pid)
            if is_ == was:
                said.pop(pid)
            else:
                said[pid] = is_
        for pid in said:
            self.changed[pid] = self.host.last_stamp()
        return said

    def _same(self, rows, pid):
        return sorted(rows, key=repr) == sorted(self.shown[pid], key=repr)

    def news(self):
        """previews whose answer has changed since the last call: {number: does it hold?}"""
        v = self.db.execute("PRAGMA data_version").fetchone()[0]          # changes when another connection has committed
        if v == self.version:
            return {}
        self.version = v; return self.step()

    def look(self, pid, listing=20):
        """what a person reads before approving. listing: how many rows are shown (None: all); rows is the number of all, differing_rows of those that have changed"""
        pid = self._open(pid); plan, parts, w = self.watch.open[pid]
        if pid in self.now:
            a, b = ({r[0]: r[1:] for r in x} for x in (self.shown[pid], self.now[pid])); holds = self._same(self.now[pid], pid)
            differs = [{"row": k, "shown": a.get(k), "now": b.get(k)} for k in sorted(set(a) | set(b), key=repr) if a.get(k) != b.get(k)]
        else:
            holds = w.holds; differs = [{"row": k, "shown": parts[i].shown.get(k), "now": x} for (i, k), x in w.diff.items()]
        return {"preview": pid, "statement": plan.sql, "holds": holds, "log_decides": plan.exact, "rows": len(self.shown[pid]), "listing": self.shown[pid][:listing],
                "differing_rows": len(differs), "differs": differs[:listing], "changed_at": self.changed.get(pid)}

    def tidy(self):
        """removes the rows of the log that this object has read; returns their number"""
        self.step(); n = 0
        for t in self.schema:                                     # the newest row stays: it holds the position
            n += self.db.execute(f"DELETE FROM _log_{t} WHERE seq < ?", (self.host.pos[t],)).rowcount
        return n

    def leave(self):
        """takes the log and the triggers out of the database, gives the file its old journal mode back if nobody else uses it, and closes it. SQLite keeps an empty table of its own, sqlite_sequence"""
        for t in self.schema:
            for x in "idku":
                self.db.execute(f"DROP TRIGGER IF EXISTS _{x}_{t}")
            self.db.execute(f"DROP TABLE IF EXISTS _log_{t}")
        if self.before != "wal":
            with contextlib.suppress(sqlite3.OperationalError):
                self.db.execute(f"PRAGMA journal_mode={self.before}")
        self.db.close()


def serve(path, schema, ms=10, approve=True):
    """the server; approve=False leaves the tool approve out, so that a client can propose and watch but never write"""
    import anyio
    from mcp.server.mcpserver import MCPServer
    from mcp.server.subscriptions import InMemorySubscriptionBus, ResourceUpdated
    a = Approvals(path, schema); bus = InMemorySubscriptionBus()

    async def tell(said):
        for pid in said:
            await bus.publish(ResourceUpdated(uri=f"preview://{pid}"))

    @contextlib.asynccontextmanager
    async def life(_):
        async def loop():
            while True:
                await tell(a.news()); await anyio.sleep(ms / 1000)
        async with anyio.create_task_group() as g:
            g.start_soon(loop); yield {}; g.cancel_scope.cancel()

    s = MCPServer("approvals", subscriptions=bus, lifespan=life, log_level="ERROR")

    async def answer(call):
        """the result of a tool as JSON; what the desk refuses comes back in words"""
        try:
            said, out = call()
        except ValueError as e:                                   # Refused is one
            return json.dumps({"refused": str(e)})
        await tell(said); return json.dumps(out)

    def opened(sql):
        pid, said = a.propose(sql); return said, a.look(pid)

    @s.tool()
    async def propose_write(sql: str) -> str:
        """Shows what an UPDATE, DELETE or INSERT would do. Nothing is written. Listen to preview://<number>."""
        return await answer(lambda: opened(sql))

    async def commit(preview: str) -> str:
        """Commits the write if its preview is still the one that was shown. Only after a person has said yes to this preview."""
        def call():
            done = a.approve(preview); return a.step(), {"committed": done}
        return await answer(call)
    if approve:
        s.tool(name="approve")(commit)

    @s.tool()
    async def refresh(preview: str) -> str:
        """Shows the preview of the same write in the current state."""
        return await answer(lambda: (a.refresh(preview), a.look(preview)))

    @s.tool()
    async def withdraw(preview: str) -> str:
        """Closes a preview without writing."""
        return await answer(lambda: (a.withdraw(preview) or {}, {}))

    @s.resource("preview://{number}")
    def look(number: str) -> str:
        return json.dumps(a.look(number))

    anyio.run(s.run_stdio_async)
