"""service.py: approvals of writes on one SQLite file, and the same as a tool service (Model Context Protocol, revision 2026-07-28, Python SDK 2.x).

Tools: propose_write(sql) shows what a write would do and opens a preview; approve(preview, version) commits it if the
version is that of the preview now open and the preview, computed again inside the committing transaction, is still the
one that was shown; refresh(preview) shows the current state under the same address; withdraw(preview).
Every open preview is a resource, preview://<number>, with all listed rows, all rows that differ, and a version: a hash of
the listed rows, which a refresh changes when it changes the listing. The server reads the log of changes every few
milliseconds and sends the protocol's own message "resource updated" when a preview stops being true or becomes true
again, and after every refresh. Foreign keys are switched on, so that actions and checks of the schema run as declared.
Run: python -m onay DATABASE.db '{"bug": ["id", ["id", "owner", ...]]}'

A statement is refused, with the reason, when its preview would not be true to it (Plan.unfollowed, guard.check and
guard.confirm), and the approving transaction commits only if exactly the listed rows were changed, to the listed values
(guard.write). The steps are those of the service of our current programs (study/code/current/watch/service.py); the one of
the first experiments (study/code/watch/service.py) does not refuse these. Here the service also checks its inputs, says in
words what is wrong, and can take its log and its triggers out of the database again.
"""
import contextlib, hashlib, json, os, re, sqlite3

import sqlglot

from . import guard
from .hosts import SQLiteHost, Watch
from .plan import Plan, Refused


class Approvals:
    """Approvals(path, {table: (key, [columns])}): previews of writes on one SQLite file, and a notice when one of them stops being true.

    propose(sql)     opens a preview; returns (its number, news). Refused (a ValueError) with the reason if the preview would not be true to the statement
    look(number)     what a person reads: statement, rows, listing, differs (the rows that have changed since), holds, version
    news()           changes since the last call: {number: True if the preview holds, False if it does not}
    refresh(number)  the preview of the same write in the current state
    approve(number, version)  computes the preview again inside the writing transaction and writes only if it is the one that was shown; True if written, False if not,
                     Refused if the write would change anything but the listed rows to the listed values, or if the version (from look) is not that of the open preview
    withdraw(number) closes a preview without writing
    tidy(), leave()  shorten the log; take log and triggers out of the database

    It adds to every table that you name a second table _log_<table> and four triggers, switches the file to write-ahead logging and its own
    connection to foreign keys on. Use one object per file."""

    def __init__(self, path, schema):
        if not os.path.isfile(path):
            raise ValueError(f"there is no database file {str(path)!r}")
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10, cached_statements=2000)
        self.schema = self._checked(schema)
        self.before = self.db.execute("PRAGMA journal_mode").fetchone()[0]
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA recursive_triggers=ON")           # a REPLACE conflict then runs the delete triggers: the log sees the row that goes
        self.db.execute("PRAGMA foreign_keys=ON")                 # off by default in SQLite; the guard refuses statements that would set off an action
        self.host = SQLiteHost(self.db, self.schema, stamp=True)
        for t in self.schema:
            self.host.govern(t); self.host.pos[t] = self.host.position(t)
        self.watch = Watch(self.host, together=True); self.shown = {}; self.changed = {}; self.n = 0; self.version = None
        self.now = {}                                             # previews that the log cannot decide: the rows of the last run
        self.told = {}                                            # what was said last about each preview
        self.again = False                                        # True: a condition raised an error on a new row; previews are run again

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

    def _preview(self, sql, cls=None):
        """plan and preview of a statement; Refused if the preview would not be true to it.
        cls: the class of the preview that is open: one that was taken from the rows read is taken the same way again"""
        try:
            plan = Plan(sql, self.schema)
            if cls == "reads":
                plan.by_text = cls, plan.why
            guard.check(self.db, plan); rows, parts = plan.preview(self.host.run); guard.confirm(self.host, plan, rows, parts)
        except sqlglot.errors.SqlglotError as e:
            found = getattr(e, "errors", None)
            why = re.sub(r"<class '[\w.]*?(\w+)'>", lambda m: m.group(1).upper(), found[0].get("description", "") if found else "")
            raise Refused(f"this is no SQL that can be read ({why or 'syntax'})") from None
        except (sqlite3.Error, sqlite3.Warning) as e:
            raise Refused(f"the database refuses the statement: {e}") from None
        return plan, rows, parts

    def _take(self, pid, sql):
        self.db.execute("BEGIN")                                  # one snapshot for the log and the preview
        try:
            plan, rows, parts = self._preview(sql); said = self._step()       # after: a refused statement leaves the news for the next call
        finally:
            self.db.execute("COMMIT")
        if pid in self.watch.open:                                # refresh: the old preview goes only when the new one stands
            self.watch.drop(pid); self.now.pop(pid, None); said.pop(pid, None)
        self.watch.add(pid, plan, parts); self.shown[pid] = rows; self.changed.pop(pid, None); self.told[pid] = True
        if not plan.exact:
            self.now[pid] = rows
        return said

    def propose(self, sql):
        """opens the preview of an UPDATE, DELETE or INSERT; returns (its number, news of the other previews). Nothing is written"""
        self.n += 1; pid = str(self.n); return pid, self._take(pid, sql)

    def refresh(self, pid):
        """the preview of the same write in the current state; returns the news of the other previews"""
        pid = self._open(pid); return self._take(pid, self.watch.open[pid][0].sql)

    def withdraw(self, pid):
        """closes a preview without writing"""
        pid = self._open(pid); self.watch.drop(pid); self.shown.pop(pid); self.changed.pop(pid, None); self.now.pop(pid, None); self.told.pop(pid)
        if not self.watch.open:
            self.again = False                                    # back to the log, from here on

    def preview_version(self, pid):
        """a mark of the listed rows: it changes when a refresh changes the listing"""
        return hashlib.blake2b(repr(sorted(map(repr, self.shown[pid]))).encode(), digest_size=8).hexdigest()

    def approve(self, pid, version=None):
        """computes the preview again inside the writing transaction and writes only if it is the one that was shown; True if written, False if it has changed.
        Refused, and nothing written, if the statement can no longer be previewed or would change anything but the listed rows to the listed values.
        version: that of the preview that the approver read (look). The server always asks for it, so that a preview that a refresh has replaced
        since then is not committed; None, for a program of your own, approves the preview that is open."""
        pid = self._open(pid)
        if version is not None and version != self.preview_version(pid):
            raise Refused("the preview has been replaced since this version was read; read it again")
        opened = self.watch.open[pid][0]; self.db.execute("BEGIN IMMEDIATE")
        try:
            plan, now, _ = self._preview(opened.sql, opened.cls); same = self._same(now, pid)
            if same:
                guard.write(self.host, plan, now)
            try:
                self.db.execute("COMMIT" if same else "ROLLBACK")
            except sqlite3.Error as e:                            # a deferred constraint is checked here
                raise Refused(f"the database refuses the write: {e}") from None
        except BaseException:
            if self.db.in_transaction:                            # ON CONFLICT ROLLBACK ends it by itself
                self.db.execute("ROLLBACK")
            raise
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
        if not self.again:
            try:
                said = self._watched()
            except sqlite3.Error:                                 # a condition or a new value raises an error on a new row
                self.again = True
        if self.again:
            said = self._run_all()
        self.told.update(said)
        for pid in said:
            self.changed[pid] = self.host.last_stamp()
        return said

    def _watched(self):
        """the changes as the log shows them"""
        said = self.watch.step()
        for pid in [p for p in said if p in self.now]:            # rows that the statement reads have changed: one run of the preview query decides
            plan = self.watch.open[pid][0]; was = self._same(self.now[pid], pid)
            rows = self.host.run(plan.listing_sql); self.watch.rebase(pid)        # the listing alone; the watched rows are not read again
            self.now[pid] = rows; is_ = self._same(rows, pid)
            if is_ == was:
                said.pop(pid)
            else:
                said[pid] = is_
        return said

    def _run_all(self):
        """after such an error, and until no preview is open: every preview is run again; one that cannot be run does not hold"""
        said = {}
        for t in self.schema:
            self.host.pos[t] = self.host.position(t)
        for pid, (plan, _, _) in self.watch.open.items():
            again = Plan(plan.sql, self.schema)
            if plan.cls == "reads":
                again.by_text = "reads", again.why
            try:
                self.now[pid] = again.preview(self.host.run)[0]
            except (sqlite3.Error, Refused):
                self.now[pid] = None
            holds = self.now[pid] is not None and self._same(self.now[pid], pid)
            if holds != self.told[pid]:
                said[pid] = holds
        return said

    def _same(self, rows, pid):
        return sorted(map(repr, rows)) == sorted(map(repr, self.shown[pid]))      # the same values of the same kind: 5 is not 5.0 here

    def news(self):
        """previews whose answer has changed since the last call: {number: does it hold?}"""
        v = self.db.execute("PRAGMA data_version").fetchone()[0]          # changes when another connection has committed
        if v == self.version:
            return {}
        self.version = v; return self.step()

    def look(self, pid, listing=None):
        """what a person reads before approving: all listed rows and all rows that differ. rows is the number of listed rows, differing_rows of those that have changed,
        version the mark to hand to approve. listing=n cuts the listing after n rows, for a program that shows them in pages"""
        pid = self._open(pid); plan, parts, w = self.watch.open[pid]
        if pid in self.now and self.now[pid] is None:
            holds = False; differs = [{"row": None, "error": "the statement raises an error on the rows as they are now"}]
        elif pid in self.now:                                     # a looked-up value is named by its column and the key of its row
            name = lambda r: r[:2] if isinstance(r[0], str) and r[0].endswith(" of row") else r[0]
            a, b = ({name(r): r[1:] for r in x} for x in (self.shown[pid], self.now[pid])); holds = self._same(self.now[pid], pid)
            differs = [{"row": k, "shown": a.get(k), "now": b.get(k)} for k in sorted(set(a) | set(b), key=repr) if repr(a.get(k)) != repr(b.get(k))]
        else:
            holds = w.holds; differs = [{"row": k, "shown": parts[i].shown.get(k), "now": x} for (i, k), x in w.diff.items()]
        return {"preview": pid, "version": self.preview_version(pid), "statement": plan.sql, "holds": holds, "log_decides": plan.exact, "rows": len(self.shown[pid]),
                "listing": self.shown[pid][:listing], "differing_rows": len(differs), "differs": differs, "changed_at": self.changed.get(pid)}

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

    async def commit(preview: str, version: str) -> str:
        """Commits the write if this version of its preview is the one that is open and still true. Only after a person has said yes to this version."""
        def call():
            try:
                out = {"committed": a.approve(preview, version)}
            except Refused as e:
                out = {"committed": False, "refused": str(e)}
            return a.step(), out
        return await answer(call)
    if approve:
        s.tool(name="approve")(commit)

    @s.tool()
    async def refresh(preview: str) -> str:
        """Shows the preview of the same write in the current state."""
        return await answer(lambda: ([*a.refresh(preview), preview], a.look(preview)))          # the resource has changed, whoever asked

    @s.tool()
    async def withdraw(preview: str) -> str:
        """Closes a preview without writing."""
        return await answer(lambda: (a.withdraw(preview) or {}, {}))

    @s.resource("preview://{number}")
    def look(number: str) -> str:
        return json.dumps(a.look(number))

    anyio.run(s.run_stdio_async)
