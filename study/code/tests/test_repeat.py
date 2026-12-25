"""the order of run_repeat.py: every round holds every setting, the same seed gives the same order; and its check of the notices finds a difference"""
import collections, os, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "exp")]
from run_repeat import blocks, compare, schedule


def test_schedule():
    want = collections.Counter((e, k, n, w) for e, k, n, ways in blocks() for w in ways); S = schedule(5); assert S == schedule(5) and S != schedule(5, seed=6); orders = set()
    for r in range(5):
        x = [s[2:] for s in S if s[0] == r]; assert collections.Counter(x) == want; orders.add(tuple(x))
    assert len(orders) == 5 and want["duckdb", "size", 100, "watcher"] == want["duckdb", "size", 100, "touched, none"] == 4
    first = [next(w for r, j, e, k, n, w in S if (r, j) == b) for b in {(r, j) for r, j, e, k, n, w in S if (e, k, n) == ("duckdb", "size", 100)}]; assert len(set(first)) > 1      # the watcher does not always go first
    place = [i for i, s in enumerate(S) if s[2:5] == ("duckdb", "size", 100)]; assert all(any(abs(i - j) <= 4 for j in place if S[j][:2] == S[i][:2] and j != i) for i in place)       # the ways of one setting follow each other


def test_compare():
    f = lambda way, changes, told: dict(engine="duckdb", previews=100, way=way, changes=changes, told=told); a, b = (3, 7, False), (40, 7, True)
    assert compare([f("watcher", 100, [a, b]), f("touched, none", 100, [a, b]), f("all, none", 5, [a])]) == 0
    assert compare([f("watcher", 100, [a, b]), f("touched, none", 100, [a])]) == 1 and compare([f("watcher", 100, [a, b]), f("all, none", 5, [])]) == 1
