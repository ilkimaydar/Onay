"""service.py: approvals as a tool service (Model Context Protocol, revision 2026-07-28, Python SDK 2.x), over SQLite.

Tools: propose_write(sql) shows what a write would do and opens a preview; approve(preview, version) commits it if the
version is that of the preview now open and the preview, computed again inside the committing transaction, is still the
one that was shown; refresh(preview) shows the current state under the same address; withdraw(preview).
Every open preview is a resource, preview://<number>, with all listed rows, all rows that differ, and a version: a hash of
the listed rows, which a refresh changes when it changes the preview. The server reads the log of changes every few
milliseconds and sends the protocol's own message "resource updated" when a preview stops being true or becomes true
again, and after every refresh. Foreign keys are switched on, so that actions and checks of the schema run as declared.
Run: python3 -B -m watch.service DATABASE.db '{"bug": ["id", ["id", "owner", ...]]}' [milliseconds]

A statement is refused, with the reason, when its preview would not be true to it (plan.unfollowed, guard.check and
guard.confirm), and the approving transaction commits only if exactly the listed rows were changed, to the listed values (guard.write).
"""
import contextlib, hashlib, json, sqlite3, sys, time

from . import guard
from .hosts import SQLiteHost, Watch
from .plan import Plan, Refused


class Approvals:
    def __init__(self, path, schema):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10, cached_statements=2000)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA recursive_triggers=ON")           # a REPLACE conflict then runs the delete triggers: the log sees the row that goes
        self.db.execute("PRAGMA foreign_keys=ON")                 # off by default in SQLite; the guard refuses statements that would set off an action
        self.schema = {t: (k, c) for t, (k, c) in schema.items()}
        self.host = SQLiteHost(self.db, self.schema, stamp=True)
        for t in self.schema:
            self.host.govern(t); self.host.pos[t] = self.host.position(t)
        self.watch = Watch(self.host, together=True); self.shown = {}; self.changed = {}; self.n = 0; self.version = None
        self.now = {}                                             # previews that the log cannot decide: the rows of the last run
        self.told = {}                                            # what was said last about each preview
        self.again = False                                        # True: a condition raised an error on a new row; previews are run again

    def _preview(self, sql, cls=None):
        """plan and preview of a statement; Refused if the preview would not be true to it.
        cls: the class of the preview that is open: one that was taken from the rows read is taken the same way again"""
        try:
            plan = Plan(sql, self.schema)
            if cls == "reads":
                plan.by_text = cls, plan.why
            guard.check(self.db, plan); rows, parts = plan.preview(self.host.run); guard.confirm(self.host, plan, rows, parts)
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
        self.n += 1; pid = str(self.n); return pid, self._take(pid, sql)

    def refresh(self, pid):
        return self._take(pid, self.watch.open[pid][0].sql)

    def withdraw(self, pid):
        self.watch.drop(pid); self.shown.pop(pid); self.changed.pop(pid, None); self.now.pop(pid, None); self.told.pop(pid)
        if not self.watch.open:
            self.again = False                                    # back to the log, from here on

    def preview_version(self, pid):
        """a mark of the listed rows: it changes when a refresh changes the preview"""
        return hashlib.blake2b(repr(sorted(map(repr, self.shown[pid]))).encode(), digest_size=8).hexdigest()

    def approve(self, pid, version=None):
        """the rule of others: compare and write in one transaction that nobody can enter. Refused, and nothing written, if the statement can no longer
        be previewed or if it would change anything but the listed rows.
        version: that of the preview that the approver read (look). The server always passes it, so that a preview that a refresh has replaced
        since then is not committed; None, for the library, approves the preview that is open."""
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
        v = self.db.execute("PRAGMA data_version").fetchone()[0]          # changes when another connection has committed
        if v == self.version:
            return {}
        self.version = v; return self.step()

    def look(self, pid):
        plan, parts, w = self.watch.open[pid]
        if pid in self.now and self.now[pid] is None:
            holds = False; differs = [{"row": None, "error": "the statement raises an error on the rows as they are now"}]
        elif pid in self.now:                                     # a looked-up value is named by its column and the key of its row
            name = lambda r: r[:2] if isinstance(r[0], str) and r[0].endswith(" of row") else r[0]
            a, b = ({name(r): r[1:] for r in x} for x in (self.shown[pid], self.now[pid])); holds = self._same(self.now[pid], pid)
            differs = [{"row": k, "shown": a.get(k), "now": b.get(k)} for k in sorted(set(a) | set(b), key=repr) if a.get(k) != b.get(k)]
        else:
            holds = w.holds; differs = [{"row": k, "shown": parts[i].shown.get(k), "now": x} for (i, k), x in w.diff.items()]
        return {"preview": pid, "version": self.preview_version(pid), "statement": plan.sql, "holds": holds, "log_decides": plan.exact, "rows": len(self.shown[pid]), "listing": self.shown[pid], "differs": differs, "changed_at": self.changed.get(pid)}


def serve(path, schema, ms):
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

    @s.tool()
    async def propose_write(sql: str) -> str:
        """Shows what an UPDATE, DELETE or INSERT would do. Nothing is written. Listen to preview://<number>."""
        try:
            pid, said = a.propose(sql)
        except Refused as e:
            return json.dumps({"refused": str(e)})
        await tell(said); return json.dumps(a.look(pid))

    @s.tool()
    async def approve(preview: str, version: str) -> str:
        """Commits the write if this version of its preview is the one that is open and still true."""
        try:
            r = {"committed": a.approve(preview, version)}
        except Refused as e:
            r = {"committed": False, "refused": str(e)}
        await tell(a.step()); return json.dumps(r)

    @s.tool()
    async def refresh(preview: str) -> str:
        """Shows the preview of the same write in the current state."""
        try:
            said = a.refresh(preview)
        except Refused as e:
            return json.dumps({"refused": str(e)})
        await tell([*said, preview]); return json.dumps(a.look(preview))          # the resource has changed, whoever asked

    @s.tool()
    async def withdraw(preview: str) -> str:
        """Closes a preview without writing."""
        a.withdraw(preview); return "{}"

    @s.resource("preview://{number}")
    def look(number: str) -> str:
        return json.dumps(a.look(number))

    anyio.run(s.run_stdio_async)


if __name__ == "__main__":
    serve(sys.argv[1], json.loads(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 10)
