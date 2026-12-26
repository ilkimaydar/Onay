"""the loop that receives the log, on a cursor made by hand: what arrives late, in pieces, several at once, or not at all"""
import collections, os, sys, threading, time
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, '..')]
import server, standin as S
from pgoutput import EPOCH, Reader


class Cur:
    """as psycopg2 describes its replication cursor: read_message() never waits and returns None if nothing complete is there; select() on it wakes up when something arrives"""
    def __init__(self): self.r, self.w = os.pipe(); self.box = collections.deque(); self.lock = threading.Lock(); self.asked = 0
    def fileno(self): return self.r
    def push(self, *bs):
        with self.lock: self.box += bs
        os.write(self.w, b".")
    def read_message(self):
        self.asked += 1
        with self.lock:
            if self.box: b = self.box.popleft(); return type("M", (), {"payload": b, "data_start": 7})()
        os.set_blocking(self.r, False)
        try: os.read(self.r, 100)
        except BlockingIOError: pass
        return None


def stream():
    s = server.Stream.__new__(server.Stream); s.cur = Cur(); s.reader = Reader({"t": ("id", ["id"])}); s.keep = None; s.at = 0; return s


def tx(i): return [S.begin(i, EPOCH + i), S.relation(5, "t", [("id", 23, 1)]), S.insert(5, [i]), S.commit(EPOCH + i)]


def test_nothing_arrives():
    s = stream(); a = time.time(); assert s.next(0) is None and time.time() - a < 0.05; a = time.time(); assert s.next(0.2) is None and 0.18 < time.time() - a < 0.6 and s.cur.asked < 10


def test_late_and_in_pieces():
    s = stream(); m = tx(9)
    def later():
        for b in m: time.sleep(0.05); s.cur.push(b)
    threading.Thread(target=later).start(); a = time.time(); t = s.next(5); assert t.xid == 9 and 0.15 < time.time() - a < 1 and [c.key for c in t.changes] == [9] and s.cur.asked < 30 and s.at == 7


def test_several_at_once_and_half_of_one():
    s = stream(); s.keep = []; s.cur.push(*tx(1), *tx(2), *tx(3)[:2]); assert s.next(0).xid == 1 and s.next(0).xid == 2 and s.next(0) is None; s.cur.push(*tx(3)[2:]); assert s.next(1).xid == 3 and len(s.keep) == 12 and s.next(0) is None
