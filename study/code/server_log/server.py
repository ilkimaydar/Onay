"""server.py: PostgreSQL of the package source, started by this program inside our own Colab machine and nowhere else.

Three locks: (1) the machine must be a Colab machine; (2) the environment must hold a word of the person who allows it (PGLOG_GO, such as GO 2026-12-25T22:38:00Z);
(3) the server has no network port, only a socket in the folder of the job. It is a child of this process and ends with it.
Three clusters stand side by side: two with the plain log (wal_level = replica, the default), of which the second only shows how far two equal servers differ, and one with the log for logical decoding
(wal_level = logical). Everything else is equal and stands in CONF.
"""
import ctypes
import glob
import importlib.util
import io
import os
import re
import select
import shutil
import signal
import subprocess
import time

BIN = max(glob.glob("/usr/lib/postgresql/*/bin"), key=lambda d: float(d.split("/")[4]), default="/usr/lib/postgresql/16/bin")      # where the package source puts the programs
CONF = {"listen_addresses": "''", "port": 5432, "shared_buffers": "'1GB'", "max_connections": 60, "max_wal_size": "'8GB'", "checkpoint_timeout": "'1h'",      # no timed checkpoint inside a repetition; every repetition starts right after one
        "autovacuum": "off", "jit": "off", "max_parallel_workers_per_gather": 0, "max_parallel_maintenance_workers": 0, "wal_sender_timeout": 0}      # one process for each query; compiling queries would only slow the rivals
OPTIONS = {"proto_version": "1", "publication_names": "p", "messages": "true"}


def locks():
    """why a server may not be started here; empty if it may"""
    why = []
    if not (os.path.isdir("/content") and importlib.util.find_spec("google") and importlib.util.find_spec("google.colab")): why.append("this is no Colab machine")
    if not re.fullmatch(r"GO \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", os.environ.get("PGLOG_GO", "")): why.append("nobody has allowed a server here (PGLOG_GO, such as GO 2026-12-25T22:38:00Z)")
    return why


def _child():
    """the server gets a fast shutdown when this process dies (PR_SET_PDEATHSIG = 1)"""
    ctypes.CDLL(None).prctl(1, signal.SIGINT)


def _fine():
    try: return int(open("/proc/self/schedstat").read().split()[0]) > 0
    except (OSError, IndexError, ValueError): return False


FINE = _fine()                                                # does this machine count the time of a process in nanoseconds? otherwise in clock ticks of 10 milliseconds


def oncpu(pid):
    """nanoseconds that a process has spent on a processor"""
    if FINE: return int(open(f"/proc/{pid}/schedstat").read().split()[0])
    s = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split(); return (int(s[11]) + int(s[12])) * 1_000_000_000 // os.sysconf("SC_CLK_TCK")


class Con:
    """one ordinary connection; every call is one round trip, and without BEGIN every call is one transaction"""

    def __init__(self, con):
        self.con = con; con.autocommit = True; self.cur = con.cursor(); self.pid = con.get_backend_pid()

    def do(self, sql, args=None): self.cur.execute(sql, args)
    def query(self, sql, args=None): self.cur.execute(sql, args); return self.cur.fetchall()
    def load(self, table, lines): self.cur.copy_expert(f"COPY {table} FROM STDIN", io.StringIO("".join(lines)))
    def close(self): self.con.close()


class Stream:
    """the server's own log, sent as it is written (streaming replication protocol, output plugin pgoutput)"""

    def __init__(self, con, slot, reader):
        self.con, self.slot, self.reader, self.keep, self.at = con, slot, reader, None, 0; self.cur = con.cursor(); self.cur.start_replication(slot_name=slot, decode=False, options=OPTIONS); self.pid = con.get_backend_pid()

    def next(self, wait=0.0):
        """the next committed transaction, or None if none arrives in time"""
        end = None
        while True:
            m = self.cur.read_message()
            if m is not None:
                b = m.payload; self.at = m.data_start
                if self.keep is not None: self.keep.append(b)
                tx = self.reader.feed(b)
                if tx is not None: return tx
                continue
            now = time.perf_counter(); end = now + wait if end is None else end
            if now >= end: return None
            select.select([self.cur], [], [], end - now)

    def done(self): self.cur.send_feedback(flush_lsn=self.at, reply=False, force=True)        # the server may forget what lies before
    def close(self): self.con.close()


class Cluster:
    def __init__(self, root, name, level):
        self.root, self.name, self.level = root, name, level; self.dir, self.sock = os.path.join(root, name), os.path.join(root, "s_" + name); self.proc = None

    def _as(self, *cmd, **k): return dict(args=list(cmd), user="postgres", group="postgres", extra_groups=[], cwd=self.root, env={"PATH": BIN + ":/usr/bin:/bin", "LC_ALL": "C.UTF-8", "TZ": "UTC"}, **k)

    def start(self):
        why = locks()
        if why: raise PermissionError("no server is started: " + "; ".join(why))
        os.makedirs(self.root, exist_ok=True); shutil.chown(self.root, "postgres", "postgres"); os.makedirs(self.sock, exist_ok=True); shutil.chown(self.sock, "postgres", "postgres")
        r = subprocess.run(**self._as(f"{BIN}/initdb", "-D", self.dir, "-U", "postgres", "-A", "trust", "-E", "UTF8", "--locale=C.UTF-8", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
        if r.returncode: raise RuntimeError("initdb: " + r.stdout[-2000:])
        with open(os.path.join(self.dir, "postgresql.conf"), "a") as f: f.write("\n" + "\n".join(f"{k} = {v}" for k, v in {**CONF, "wal_level": self.level, "unix_socket_directories": f"'{self.sock}'"}.items()) + "\n")
        self.out = open(os.path.join(self.root, self.name + ".log"), "ab"); self.proc = subprocess.Popen(**self._as(f"{BIN}/postgres", "-D", self.dir, stdout=self.out, stderr=subprocess.STDOUT, preexec_fn=_child)); end = time.time() + 60
        while True:
            try: self.admin = self.connect("postgres"); break
            except Exception as e:
                if self.proc.poll() is not None or time.time() > end: raise RuntimeError(f"the server did not start: {e}\n" + self.tail())
                time.sleep(0.2)
        got = {k: self.admin.query(f"SHOW {k}")[0][0] for k in ("server_version", "wal_level", "fsync", "synchronous_commit", "full_page_writes", "shared_buffers", "checkpoint_timeout", "autovacuum", "jit", "max_parallel_workers_per_gather", "listen_addresses", "wal_writer_delay")}
        if got["wal_level"] != self.level or got["listen_addresses"]: raise RuntimeError(f"wrong settings: {got}")
        return got

    def tail(self, n=3000):
        try: return open(os.path.join(self.root, self.name + ".log"), errors="replace").read()[-n:]
        except OSError: return ""

    def stop(self):
        if self.proc is None or self.proc.poll() is not None: return
        try: self.admin.close()
        except Exception: pass
        self.proc.send_signal(signal.SIGINT)                  # fast shutdown of our own child; if a reader of the log hangs, the immediate one: the data are copies and not needed any more
        try: self.proc.wait(15)
        except subprocess.TimeoutExpired: self.proc.send_signal(signal.SIGQUIT); self.proc.wait(15)

    def dsn(self, db): return dict(host=self.sock, port=CONF["port"], user="postgres", dbname=db)

    def connect(self, db):
        import psycopg2
        return Con(psycopg2.connect(**self.dsn(db)))

    def info(self): return (self.root, self.name, self.level)

    # ---- databases
    def create(self, db): self.admin.do(f"CREATE DATABASE {db}")

    def copy(self, template, db):
        """a fresh copy of a database, file by file, between two checkpoints"""
        import psycopg2
        end = time.time() + 15
        while True:                                           # a sender of the log that is just leaving still holds the old copy for a moment
            try: self.admin.do(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"); break
            except psycopg2.errors.ObjectInUse:
                if time.time() > end: raise
                time.sleep(0.05)
        self.admin.do(f"CREATE DATABASE {db} TEMPLATE {template} STRATEGY = FILE_COPY")

    def flush(self, on):
        """fsync on or off, for the whole cluster, without a restart"""
        self.admin.do(f"ALTER SYSTEM SET fsync = {'on' if on else 'off'}"); self.admin.do("SELECT pg_reload_conf()"); end = time.time() + 10
        while self.admin.query("SHOW fsync")[0][0] != ("on" if on else "off"):
            if time.time() > end: raise RuntimeError("fsync was not changed")
            time.sleep(0.05)

    # ---- the log
    def stream(self, db, reader, tables, slot="w"):
        """a publication of the tables, a slot, and a connection that receives the log from here on"""
        import psycopg2
        import psycopg2.extras
        c = self.connect(db)
        if not c.query("SELECT 1 FROM pg_publication WHERE pubname = 'p'"): c.do("CREATE PUBLICATION p FOR TABLE " + ", ".join(tables))
        c.query("SELECT slot_name FROM pg_create_logical_replication_slot(%s, 'pgoutput')", (slot,)); c.close()
        return Stream(psycopg2.connect(connection_factory=psycopg2.extras.LogicalReplicationConnection, **self.dsn(db)), slot, reader)

    def unslot(self, db, slot="w"):
        """drops a slot of this database when its sender has gone"""
        c = self.connect(db); end = time.time() + 20
        while (r := c.query("SELECT active FROM pg_replication_slots WHERE slot_name = %s", (slot,))) and r[0][0]:
            if time.time() > end: raise RuntimeError(f"the slot {slot} stays in use")
            time.sleep(0.01)
        if r: c.do("SELECT pg_drop_replication_slot(%s)", (slot,))
        c.close()

    def clean(self):
        """after an error: ends every other connection and drops the slots, so that the next measurement starts as if nothing had happened"""
        self.admin.query("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND backend_type IN ('client backend', 'walsender')"); end = time.time() + 20
        while left := self.admin.query("SELECT slot_name, database, active FROM pg_replication_slots"):
            if time.time() > end: raise RuntimeError(f"slots stay in use: {left}")
            for slot, db, active in left:
                if not active: c = self.connect(db); c.do("SELECT pg_drop_replication_slot(%s)", (slot,)); c.close()
            time.sleep(0.05)

    def position(self): return self.admin.query("SELECT pg_current_wal_insert_lsn()::text")[0][0]

    def written(self, a, b):
        """bytes of the log between two positions: all, records alone, images of whole pages, number of records"""
        n = int(self.admin.query("SELECT pg_wal_lsn_diff(%s::pg_lsn, %s::pg_lsn)", (b, a))[0][0]); r = subprocess.run([f"{BIN}/pg_waldump", "-p", os.path.join(self.dir, "pg_wal"), "-s", a, "-e", b, "--stats"], capture_output=True, text=True)
        x = waldump_total(r.stdout); return {"bytes": n, **(x or {"waldump": (r.stderr or r.stdout)[-300:]})}


def waldump_total(text):
    """the last line of pg_waldump --stats: records, their bytes, bytes of page images"""
    m = re.search(r"^Total\s+(\d+)\s+(\d+) \[[^\]]*\]\s+(\d+) \[[^\]]*\]\s+(\d+) \[100%\]\s*$", text, re.M)
    return {"records": int(m[1]), "record_bytes": int(m[2]), "page_bytes": int(m[3])} if m else None
