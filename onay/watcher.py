"""watcher.py: does the preview still hold? Theorem 1 as a program, and the one-number version of Proposition 2.

RowWatcher sees new rows only and keeps the listed rows and the keys that differ.
SumWatcher sees old and new rows and keeps one 128-bit number per part (and no rows).
Both are fed with the listing of the changed rows alone, never with the table.
"""
import hashlib

MOD = 1 << 128


def digest(key, entry):
    return int.from_bytes(hashlib.blake2b(repr((key, entry)).encode(), digest_size=16).digest(), "big")


class RowWatcher:
    def __init__(self, parts):
        self.parts = parts
        self.diff = {}                       # (part, key) -> what the listing would show now (None: not listed)

    def feed(self, i, changed, listed):
        """part i: the keys that a transaction wrote and the listing rows of their new images"""
        p = self.parts[i]; now = {}
        for r in listed:
            if p.bound is None or p.bound(r):
                now[r[0]] = tuple(r[1:])
        for k in changed:
            x = now.get(k)
            if repr(x) == repr(p.shown.get(k)):      # the same values of the same kind: in a column without a type 5 can become 5.0
                self.diff.pop((i, k), None)
            else:
                self.diff[i, k] = x

    @property
    def holds(self):
        return not self.diff


class SumWatcher:
    def __init__(self, parts):
        self.parts = parts
        self.sum = [sum(digest(k, x) for k, x in p.shown.items()) % MOD for p in parts]
        self.now = list(self.sum)

    def feed(self, i, old, new):
        """part i: listing rows of the old and of the new images of the written keys"""
        p = self.parts[i]; s = self.now[i]
        for r in new:
            if p.bound is None or p.bound(r):
                s += digest(r[0], tuple(r[1:]))
        for r in old:
            if p.bound is None or p.bound(r):
                s -= digest(r[0], tuple(r[1:]))
        self.now[i] = s % MOD

    @property
    def holds(self):
        return self.now == self.sum
