"""service.py: approvals as a tool service (Model Context Protocol, revision 2026-07-28, Python SDK 2.x), over SQLite.

Tools: propose_write(sql) shows what a write would do and opens a preview; approve(preview) commits it if the preview,
computed again inside the committing transaction, is still the one that was shown; refresh(preview) shows the current
state under the same address; withdraw(preview).
Every open preview is a resource, preview://<number>. The server reads the log of changes every few milliseconds and sends
the protocol's own message "resource updated" when a preview stops being true, or becomes true again.
Run: python3 -B -m watch.service DATABASE.db '{"bug": ["id", ["id", "owner", ...]]}' [milliseconds]
"""
import contextlib, json, sqlite3, sys, time

from .hosts import SQLiteHost, Watch
from .plan import Plan, Refused


class Approvals:
    def __init__(self, path, schema):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10, cached_statements=2000)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL")
        self.schema = {t: (k, c) for t, (k, c) in schema.items()}
        self.host = SQLiteHost(self.db, self.schema, stamp=True)
        for t in self.schema:
            self.host.govern(t); self.host.pos[t] = self.host.position(t)
        self.watch = Watch(self.host, together=True); self.shown = {}; self.changed = {}; self.n = 0; self.version = None
        self.now = {}                                             # previews that the log cannot decide: the rows of the last run

    def _take(self, pid, sql):
        self.db.execute("BEGIN")                                  # one snapshot for the log and the preview
        try:
            said = self._step(); plan = Plan(sql, self.schema); rows, parts = plan.preview(self.host.run)
        finally:
            self.db.execute("COMMIT")
        self.watch.add(pid, plan, parts); self.shown[pid] = rows; self.changed.pop(pid, None)
        if not plan.exact:
            self.now[pid] = rows
        return said

    def propose(self, sql):
        self.n += 1; pid = str(self.n); return pid, self._take(pid, sql)

    def refresh(self, pid):
        sql = self.watch.open[pid][0].sql; self.watch.drop(pid); self.now.pop(pid, None); return self._take(pid, sql)

    def withdraw(self, pid):
        self.watch.drop(pid); self.shown.pop(pid); self.changed.pop(pid, None); self.now.pop(pid, None)

    def approve(self, pid):
        """the rule of others, kept as it is: compare and write in one transaction that nobody can enter"""
        plan = self.watch.open[pid][0]; self.db.execute("BEGIN IMMEDIATE")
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
        v = self.db.execute("PRAGMA data_version").fetchone()[0]          # changes when another connection has committed
        if v == self.version:
            return {}
        self.version = v; return self.step()

    def look(self, pid):
        plan, parts, w = self.watch.open[pid]
        if pid in self.now:
            a, b = ({r[0]: r[1:] for r in x} for x in (self.shown[pid], self.now[pid])); holds = self._same(self.now[pid], pid)
            differs = [{"row": k, "shown": a.get(k), "now": b.get(k)} for k in sorted(set(a) | set(b), key=repr) if a.get(k) != b.get(k)]
        else:
            holds = w.holds; differs = [{"row": k, "shown": parts[i].shown.get(k), "now": x} for (i, k), x in w.diff.items()]
        return {"preview": pid, "statement": plan.sql, "holds": holds, "log_decides": plan.exact, "rows": len(self.shown[pid]), "listing": self.shown[pid][:20], "differs": differs[:20], "changed_at": self.changed.get(pid)}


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
    async def approve(preview: str) -> str:
        """Commits the write if its preview is still the one that was shown."""
        r = {"committed": a.approve(preview)}; await tell(a.step()); return json.dumps(r)

    @s.tool()
    async def refresh(preview: str) -> str:
        """Shows the preview of the same write in the current state."""
        await tell(a.refresh(preview)); return json.dumps(a.look(preview))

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
