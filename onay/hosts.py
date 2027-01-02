"""hosts.py: the log of changes and the test of changed rows inside SQLite and DuckDB (both run in this process).

SQLite writes the log with triggers, in the same transaction as the change. DuckDB has no triggers; there the write
path of the service adds the log rows to the transaction. A log row holds: seq, key, new row or "absent", old row or "absent".
"""
from .watcher import RowWatcher, SumWatcher


def column_types(run, table):
    """{column: declared type} of a SQLite table, as the type decides what is converted. In a STRICT table a column of type ANY
    converts nothing; anywhere else the word ANY would convert, so such a column is given as one without a type"""
    types = {r[0]: r[1] for r in run(f"SELECT name, type FROM pragma_table_info('{table}')")}
    if any((t or "").upper() == "ANY" for t in types.values()):
        made = run(f"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = '{table}' COLLATE NOCASE")
        if made and "STRICT" in made[0][0].rsplit(")", 1)[-1].upper():
            types = {c: "" if (t or "").upper() == "ANY" else t for c, t in types.items()}
    return types


class Host:
    """common part: schema = {table: (key, [columns])}; the queries on the log have one parameter, the last position read"""
    arg = "?1"

    def __init__(self, schema):
        self.schema = schema
        self.pos = {t: 0 for t in schema}

    def run(self, sql, args=()):
        raise NotImplementedError

    def newest(self, table):
        """relation: the newest image of every key written after the position (deleted keys are missing)"""
        c = ", ".join(self.schema[table][1])
        return f"(SELECT {c} FROM _log_{table} WHERE _new AND seq IN (SELECT MAX(seq) FROM _log_{table} WHERE seq > {self.arg} GROUP BY _key))"

    def oldest(self, table):
        """relation: the image before the first of these writes (keys that were absent are missing)"""
        c = ", ".join(f"old_{x} AS {x}" for x in self.schema[table][1])
        return f"(SELECT {c} FROM _log_{table} WHERE _old AND seq IN (SELECT MIN(seq) FROM _log_{table} WHERE seq > {self.arg} GROUP BY _key))"

    def position(self, table):
        return self.run(f"SELECT COALESCE(MAX(seq), 0) FROM _log_{table}")[0][0]

    def written(self, table, a):
        return [r[0] for r in self.run(f"SELECT DISTINCT _key FROM _log_{table} WHERE seq > {self.arg}", (a,))]


class SQLiteHost(Host):
    dialect = "sqlite"

    def __init__(self, db, schema, old=False, stamp=False):
        super().__init__(schema); self.db, self.old, self.stamp = db, old, stamp          # stamp: the log also holds the time of each change

    def run(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def govern(self, table):
        k, cols = self.schema[table]; o = self.old
        # the log columns get the declared types of the table: SQLite converts by them when it compares
        ty = column_types(self.run, table)
        made = self.db.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
        if made is None:
            raise ValueError(f"the database has no table {table!r}")
        if "COLLATE" in (made[0] or "").upper():
            raise ValueError(f"table {table!r}: columns with their own collation are not supported")
        c, oc = ", ".join(cols), ", ".join("old_" + x for x in cols)
        self.db.execute(f"CREATE TABLE IF NOT EXISTS _log_{table}(seq INTEGER PRIMARY KEY AUTOINCREMENT, _key {ty[k]}, _new INT, " + ", ".join(f"{x} {ty[x]}" for x in cols)
                        + (", _old INT, " + ", ".join(f"old_{x} {ty[x]}" for x in cols) if o else "") + (", _at REAL DEFAULT ((julianday('now') - 2440587.5) * 86400.0)" if self.stamp else "") + ")")
        new = ", ".join("NEW." + x for x in cols); old = ", ".join("OLD." + x for x in cols); nul = ", ".join("NULL" for _ in cols)
        ins = f"INSERT INTO _log_{table}(_key, _new, {c}" + (f", _old, {oc}" if o else "") + ") VALUES "
        f = lambda key, n, nv, ol, ov: ins + f"({key}, {n}, {nv}" + (f", {ol}, {ov}" if o else "") + ")"
        self.db.execute(f"CREATE TRIGGER IF NOT EXISTS _i_{table} AFTER INSERT ON {table} BEGIN {f('NEW.' + k, 1, new, 0, nul)}; END")
        self.db.execute(f"CREATE TRIGGER IF NOT EXISTS _d_{table} AFTER DELETE ON {table} BEGIN {f('OLD.' + k, 0, nul, 1, old)}; END")
        self.db.execute(f"CREATE TRIGGER IF NOT EXISTS _u_{table} AFTER UPDATE ON {table} WHEN OLD.{k} IS NEW.{k} BEGIN {f('NEW.' + k, 1, new, 1, old)}; END")
        self.db.execute(f"CREATE TRIGGER IF NOT EXISTS _k_{table} AFTER UPDATE ON {table} WHEN OLD.{k} IS NOT NEW.{k} BEGIN {f('OLD.' + k, 0, nul, 1, old)}; {f('NEW.' + k, 1, new, 0, nul)}; END")

    def last_stamp(self):
        """time of the newest change that has been read"""
        return max((r[0] for t in self.schema for r in self.run(f"SELECT _at FROM _log_{t} WHERE seq = ?1", (self.pos[t],))), default=None) if self.stamp else None


class DuckHost(Host):
    dialect, arg = "duckdb", "$1"

    def __init__(self, db, schema, types, old=False):
        super().__init__(schema); self.db, self.types, self.old = db, types, old
        self.seq = {t: 0 for t in schema}

    def run(self, sql, args=()):
        return self.db.execute(sql, args).fetchall() if args else self.db.execute(sql).fetchall()

    def govern(self, table):
        k, cols = self.schema[table]; ty = self.types[table]
        self.db.execute(f"CREATE TABLE IF NOT EXISTS _log_{table}(seq BIGINT, _key {ty[k]}, _new BOOLEAN, " + ", ".join(f"{c} {ty[c]}" for c in cols)
                        + (", _old BOOLEAN, " + ", ".join(f"old_{c} {ty[c]}" for c in cols) if self.old else "") + ")")

    def record(self, table, entries):
        """entries: (key, new row or None, old row or None); called inside the writing transaction"""
        n = len(self.schema[table][1]); rows = []
        for key, new, old in entries:
            self.seq[table] += 1
            r = [self.seq[table], key, new is not None] + (list(new) if new is not None else [None] * n)
            if self.old:
                r += [old is not None] + (list(old) if old is not None else [None] * n)
            rows.append(r)
        self.db.executemany(f"INSERT INTO _log_{table} VALUES (" + ",".join("?" * len(rows[0])) + ")", rows)


class Watch:
    """all open previews of one database
    together: one query over the changed rows evaluates the conditions of all previews of a table at once; only previews
    whose condition holds for a changed row, or that list its key, are looked at further"""

    def __init__(self, host, sums=False, together=False):
        self.host, self.sums, self.together = host, sums, together and not sums
        self.open = {}                                     # id -> (plan, parts, watcher)
        self.by = {t: {} for t in host.schema}             # table -> {(id, part number): (part, query on new rows, on old rows)}
        self.lists = {t: {} for t in host.schema}          # table -> {key: {(id, part number)}}: who lists the key or misses it
        self.all = {}                                      # table -> (order of the parts, the common query)

    def add(self, pid, plan, parts):
        self.open[pid] = (plan, parts, SumWatcher(parts) if self.sums else RowWatcher(parts))
        for i, p in enumerate(parts):
            self.by[p.table][pid, i] = (p, p.select(self.host.newest(p.table)), p.select(self.host.oldest(p.table)) if self.sums else None)
            for k in p.shown:
                self.lists[p.table].setdefault(k, set()).add((pid, i))
        self.all = {}

    def drop(self, pid):
        _, parts, w = self.open.pop(pid)
        for i, p in enumerate(parts):
            del self.by[p.table][pid, i]
            for k in list(p.shown) + [k for j, k in getattr(w, "diff", {}) if j == i]:
                self.lists[p.table].get(k, set()).discard((pid, i))
        self.all = {}

    def rebase(self, pid):
        """The rows as they are now become those that the preview was taken from (after a confirming run of a preview that the
        log cannot decide). Only the differing rows are written over; the tables are not read again."""
        _, parts, w = self.open[pid]
        for (i, k), x in w.diff.items():
            p = parts[i]
            if x is None:
                p.shown.pop(k, None); self.lists[p.table].get(k, set()).discard((pid, i))
            else:
                p.shown[k] = x
        w.diff.clear()

    def _common(self, t):
        if t not in self.all:
            ids = [x for x, (p, _, _) in self.by[t].items() if p.alias == t]
            self.all[t] = ids, f"SELECT {t}.{self.host.schema[t][0]}" + "".join(f", ({self.by[t][x][0].where or '1=1'})" for x in ids) + f" FROM {self.host.newest(t)} AS {t}"
        return self.all[t]

    def step(self):
        """reads the log once; returns the previews whose answer has changed: {id: holds}"""
        h = self.host; before = {}; run = h.run
        for t in h.schema:
            a = h.pos[t]; b = h.position(t)
            if a == b:
                continue
            h.pos[t] = b; arg = (a,)
            if not self.by[t]:
                continue
            if self.sums:
                for (pid, i), (_, qn, qo) in self.by[t].items():
                    w = self.open[pid][2]; before.setdefault(pid, w.holds); w.feed(i, run(qo, arg), run(qn, arg))
                continue
            keys = h.written(t, a)
            if not self.together:
                for (pid, i), (_, qn, _) in self.by[t].items():
                    w = self.open[pid][2]; before.setdefault(pid, w.holds); w.feed(i, keys, run(qn, arg))
                continue
            ids, q = self._common(t); hit = {}
            for r in run(q, arg) if ids else ():
                for x, v in zip(ids, r[1:]):
                    if v:
                        hit.setdefault(x, []).append(r[0])
            look = {x: set(ks) for x, ks in hit.items()}
            for k in keys:
                for x in self.lists[t].get(k, ()):
                    look.setdefault(x, set()).add(k)
            for x in self.by[t]:
                if self.by[t][x][0].alias != t:
                    look[x] = set(keys); hit[x] = keys
            for (pid, i), ks in look.items():
                w = self.open[pid][2]; before.setdefault(pid, w.holds)
                w.feed(i, ks, [r for r in run(self.by[t][pid, i][1], arg) if r[0] in ks] if (pid, i) in hit else [])
                for k in ks:
                    if (i, k) in w.diff or k in w.parts[i].shown:
                        self.lists[t].setdefault(k, set()).add((pid, i))
                    elif k in self.lists[t]:
                        self.lists[t][k].discard((pid, i))
        return {pid: self.open[pid][2].holds for pid, was in before.items() if self.open[pid][2].holds != was}
