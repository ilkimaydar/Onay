"""bugs.py: real bulk writes and real concurrent changes from the Eclipse and Mozilla bug trackers.

Data: github.com/ansymo/msr2013-bug_dataset, commit f5084232f88b1b92d60c8492be5f0737fac320f7, folder data/v02
(Lamkanfi, Perez, Demeyer, MSR 2013). Every column of every bug with all its values: when, what, who.
Mail addresses of owners are replaced by numbers while reading and are never written out.

The file holds: load() -> History, mine() -> bulk writes, Timeline (what happened to one write before it was made).
Definitions: PLAN.md, Section 2, and amendment 1.
"""
import hashlib, io, json, os, sys, tarfile, time, urllib.request
import numpy as np

COMMIT = "f5084232f88b1b92d60c8492be5f0737fac320f7"
URL = f"https://codeload.github.com/ansymo/msr2013-bug_dataset/tar.gz/{COMMIT}"
COLS = ["product", "component", "version", "op_sys", "priority", "severity", "status", "resolution", "owner", "title"]
FILES = {"status": "bug_status", "owner": "assigned_to", "title": "short_desc"}
SQLCOLS = COLS[:9]                       # columns that may stand in a condition
TITLE = 9
GAP, MINROWS, JOIN, MAXVALS = 5, 10, 60, 3
DROP_ORDER = ["op_sys", "severity", "priority", "version", "resolution", "component", "product", "status", "owner"]
DAY = 86400


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(folder):
    """download once, unpack data/v02 only, return checksums"""
    os.makedirs(folder, exist_ok=True)
    if not os.path.isdir(os.path.join(folder, "v02")):
        p = os.path.join(folder, "bugs.tar.gz")
        for i in range(5):
            try:
                urllib.request.urlretrieve(URL, p); break
            except Exception as e:
                print("retry", i, e, flush=True); time.sleep(5 * (i + 1))
        with tarfile.open(p) as t:
            for m in t:
                if "/data/v02/" in m.name and m.isfile():
                    m.name = m.name.split("/data/", 1)[1]
                    t.extract(m, folder, filter="data")
    return {f"{s}/{f}": sha256(os.path.join(folder, "v02", s, f)) for s in ("eclipse", "mozilla") for f in sorted(os.listdir(os.path.join(folder, "v02", s)))}


class History:
    """all transactions of one tracker in commit order; every transaction changes one bug
    before, after: value codes of the ten columns, -1 in all columns = bug absent"""
    pass


def load(folder, tracker):
    d = os.path.join(folder, "v02", tracker)
    rep = json.load(open(os.path.join(d, "reports.json")))["reports"]
    ids = np.array(sorted(int(b) for b in rep), dtype=np.int64)
    pos = {int(b): i for i, b in enumerate(ids)}
    n = len(ids)
    opening = np.array([rep[str(b)]["opening"] for b in ids], dtype=np.int64)
    reporter = np.array([rep[str(b)]["reporter"] for b in ids], dtype=np.int64)
    del rep
    first = np.full((n, len(COLS)), -1, dtype=np.int32)
    values, chunks, stat = [], [], {"repeats": 0, "unsorted": 0, "first_not_at_opening": 0}
    for c, name in enumerate(COLS):
        f = FILES.get(name, name)
        h = json.load(open(os.path.join(d, f + ".json")))[f]
        code = {}; ev = []
        while h:                                         # frees the text while it reads
            b, us = h.popitem()
            i = pos.get(int(b))
            if i is None:
                continue
            if any(us[j]["when"] > us[j + 1]["when"] for j in range(len(us) - 1)):
                stat["unsorted"] += 1; us = sorted(us, key=lambda u: u["when"])
            stat["first_not_at_opening"] += int(us[0]["when"] != opening[i])
            old = None
            for j, u in enumerate(us):
                v = code.setdefault(u["what"], len(code))
                if j == 0:
                    first[i, c] = v
                elif v == old:
                    stat["repeats"] += 1
                else:
                    ev.append((u["when"], 1, u["who"] if u["who"] is not None else -1, i, c, v))
                old = v
        values.append([None] * len(code))
        for k, v in code.items():
            values[c][v] = k if name not in ("owner", "title") else v           # no addresses, no titles are kept
        chunks.append(np.array(ev, dtype=np.int64).reshape(-1, 6)); del h, ev
    e = np.concatenate(chunks); del chunks
    ins = np.stack([opening, np.zeros(n, int), reporter, np.arange(n), np.full(n, -1), np.full(n, -1)], axis=1)
    e = np.concatenate([ins, e]); e = e[np.lexsort((e[:, 4], e[:, 3], e[:, 2], e[:, 1], e[:, 0]))]
    # a change that carries the second of the opening or an earlier one comes after the insertion of its bug
    same = np.ones(len(e), bool); same[1:] = (e[1:, 0] != e[:-1, 0]) | (e[1:, 1] != e[:-1, 1]) | (e[1:, 2] != e[:-1, 2]) | (e[1:, 3] != e[:-1, 3])
    tx = np.cumsum(same) - 1; m = tx[-1] + 1
    H = History(); H.tracker, H.ids, H.values, H.stat = tracker, ids, values, stat
    H.when = e[same, 0]; H.who = e[same, 2]; H.bug = e[same, 3].astype(np.int32); H.insert = e[same, 1] == 0
    H.before = np.full((m, len(COLS)), -1, dtype=np.int32); H.after = np.full((m, len(COLS)), -1, dtype=np.int32)
    cur = np.full((n, len(COLS)), -1, dtype=np.int32); lost = 0
    starts = np.flatnonzero(same); ends = np.append(starts[1:], len(e))
    E = e[:, 4:6].tolist(); B = H.bug.tolist(); I = H.insert.tolist()
    for t, (a, b) in enumerate(zip(starts.tolist(), ends.tolist())):
        i = B[t]
        if I[t]:
            H.after[t] = first[i]; cur[i] = first[i]; continue
        if cur[i, 0] < 0:                    # change before the opening: count, apply to the first values
            lost += 1; continue
        H.before[t] = cur[i]
        for k in range(a, b):
            cur[i, E[k][0]] = E[k][1]
        H.after[t] = cur[i]
    stat.update(bugs=n, transactions=int(m), changes=int(len(e) - n), before_opening=lost, persons=int(len(np.unique(H.who))),
                first=int(H.when[0]), last=int(H.when[-1]))
    H.final = cur
    return H


def state_at(H, t):
    """table contents after all transactions with when < t"""
    n = len(H.ids); cur = np.full((n, len(COLS)), -1, dtype=np.int32)
    k = np.searchsorted(H.when, t, side="left")
    last = np.full(n, -1, dtype=np.int64); last[H.bug[:k]] = np.arange(k)     # later assignment wins
    ok = last >= 0; cur[ok] = H.after[last[ok]]
    return cur


def mine(H):
    """bulk writes: PLAN.md, Section 2"""
    runs = {}
    out = []
    ch = (H.before != H.after) & ~H.insert[:, None] & (H.before[:, :1] >= 0)
    rows, cols = np.nonzero(ch[:, :9])
    order = np.argsort(rows, kind="stable")
    for r, c in zip(rows[order].tolist(), cols[order].tolist()):
        w, p, v = int(H.when[r]), int(H.who[r]), int(H.after[r, c])
        key = (p, c, v); g = runs.get(key)
        if g is not None and w - g["end"] <= GAP:
            g["end"] = w; g["bugs"].add(int(H.bug[r]))
        else:
            if g is not None and len(g["bugs"]) >= MINROWS:
                out.append(g)
            runs[key] = {"who": p, "t": w, "end": w, "set": {c: v}, "bugs": {int(H.bug[r])}}
    out += [g for g in runs.values() if len(g["bugs"]) >= MINROWS]
    nruns = len(out)
    out.sort(key=lambda g: (g["who"], g["t"], min(g["set"])))
    kept = []
    for g in out:                                        # same person, same bugs, within a minute: one write
        for h in reversed(kept[-20:]):
            if h["who"] == g["who"] and abs(h["t"] - g["t"]) <= JOIN and h["bugs"] == g["bugs"]:
                h["set"].update(g["set"]); h["t"] = min(h["t"], g["t"]); h["end"] = max(h["end"], g["end"]); break
        else:
            kept.append(g)
    kept.sort(key=lambda g: (-len(g["bugs"]), g["t"], min(g["set"])))
    final = []; byp = {}
    for g in kept:                                       # overlapping runs of one person: the larger one stays
        for h in byp.get(g["who"], []):
            if g["t"] <= h["end"] + JOIN and h["t"] <= g["end"] + JOIN and 2 * len(g["bugs"] & h["bugs"]) > len(g["bugs"]):
                break
        else:
            final.append(g); byp.setdefault(g["who"], []).append(g)
    final.sort(key=lambda g: (g["t"], g["who"]))
    H.stat.update(runs=nruns, writes=len(final))
    return final


ORDER = [COLS.index(x) for x in ("owner", "component", "version", "product", "status", "resolution", "priority", "severity", "op_sys")]


def select(cond, nots, cur):
    """rows (indices) that satisfy the condition; cur may be the table or a list of row images"""
    idx = None
    for c in ORDER:
        if c not in cond:
            continue
        col = cur[:, c] if idx is None else cur[idx, c]
        vs = list(cond[c]); m = col == vs[0]
        for v in vs[1:]:
            m |= col == v
        idx = np.flatnonzero(m) if idx is None else idx[m]
    if idx is None:
        idx = np.flatnonzero(cur[:, 0] >= 0)
    for c, v in nots.items():
        idx = idx[cur[idx, c] != v]
    return idx[cur[idx, 0] >= 0]


def mask(cond, nots, cur):
    m = np.zeros(len(cur), bool); m[select(cond, nots, cur)] = True
    return m


def statements(H, writes):
    """gives every write its condition; needs the table just before the write"""
    n = len(H.ids); cur = np.full((n, len(COLS)), -1, dtype=np.int32, order="F"); k = 0
    for g in writes:
        k2 = int(np.searchsorted(H.when, g["t"], side="left"))
        if k2 > k:                                       # the last image of every bug touched since the last write
            b, i = np.unique(H.bug[k:k2][::-1], return_index=True)
            cur[b] = H.after[k2 - 1 - i]; k = k2
        rows = np.fromiter(sorted(g["bugs"]), dtype=np.int64); sub = cur[rows]
        g["exists_all"] = bool((sub[:, 0] >= 0).all())
        cond, nots = {}, {}
        for c in range(9):
            vs = set(np.unique(sub[:, c]).tolist())
            if len(vs) <= MAXVALS:
                cond[c] = frozenset(vs)
            if c in g["set"] and (c not in cond or g["set"][c] in cond[c]):
                nots[c] = g["set"][c]
        sel = select(cond, nots, cur)
        g["cond"], g["nots"], g["selected"] = cond, nots, int(len(sel))
        g["kind"] = "condition" if len(sel) == len(rows) and np.array_equal(sel, rows) else "list"
        if g["kind"] == "condition":
            gen = dict(cond)
            for name in DROP_ORDER:
                c = COLS.index(name)
                if c in gen and len(gen) > 1:
                    t2 = {x: y for x, y in gen.items() if x != c}; n2 = dict(nots)
                    if c in g["set"]:
                        n2[c] = g["set"][c]
                    if len(select(t2, n2, cur)) == len(rows):
                        gen = t2; g["gen_nots"] = n2
            g["gen"] = gen; g.setdefault("gen_nots", nots)
    return writes


class Timeline:
    """what others did to the preview of one write before it was made"""

    def __init__(self, H, g, days=30, display="listed", general=False):
        self.H, self.g = H, g
        self.t = g["t"]
        i1 = int(np.searchsorted(H.when, self.t, side="left")); i0 = int(np.searchsorted(H.when, self.t - days * DAY, side="left"))
        self.i0, self.i1 = i0, i1
        A, B = H.before[i0:i1], H.after[i0:i1]
        if g["kind"] == "condition":
            cond, nots = (g["gen"], g["gen_nots"]) if general else (g["cond"], g["nots"])
            self.ma, self.mb = mask(cond, nots, A), mask(cond, nots, B)
            used = set(cond) | set(nots)
        else:
            ins = np.isin(H.bug[i0:i1], np.fromiter(g["bugs"], dtype=np.int64))
            self.ma, self.mb = ins & (A[:, 0] >= 0), ins & (B[:, 0] >= 0)
            used = set()
        used |= set(g["set"])
        if display == "listed":
            show = sorted(used | {TITLE})
        elif display == "no title":
            show = sorted(used)
        else:
            show = list(range(len(COLS)))
        self.show = show
        diff = (A[:, show] != B[:, show]).any(axis=1)
        self.rel = np.flatnonzero((self.ma != self.mb) | (self.ma & self.mb & diff))      # listing changed
        self.touch = np.flatnonzero(self.ma | self.mb)                                   # satisfies the condition before or after
        self.other = H.who[i0:i1] != g["who"]
        self.when = H.when[i0:i1]
        self.bug = H.bug[i0:i1]
        self.lists = [(tuple(A[r, show]) if self.ma[r] else None, tuple(B[r, show]) if self.mb[r] else None) for r in self.rel]
        self.bugs = g["bugs"]
        # rows listed just before the write: exactly the bugs of the write (condition write) or those that exist (list write)

    def at(self, w):
        """answers for the window of w seconds"""
        t0 = self.t - w
        a = int(np.searchsorted(self.when, t0, side="right"))          # transactions after the preview
        r0 = int(np.searchsorted(self.rel, a, side="left"))
        shown, now, last = {}, {}, {}
        for j in range(r0, len(self.rel)):
            b = int(self.bug[self.rel[j]])
            if b not in shown:
                shown[b] = self.lists[j][0]
        # listed at t - w: bugs of the write whose listing did not change, plus those listed before their first change
        listed = {b for b in self.bugs if b not in shown} | {b for b, x in shown.items() if x is not None}
        if self.g["kind"] == "list":
            listed = {b for b in listed}
        could = sum(b in listed for b in self.bugs)
        res = {"rows": len(listed), "could": 2 * could >= len(self.bugs)}
        if not res["could"]:
            return res
        skip = {b for b, x in shown.items() if x is None} if self.g["kind"] == "list" else set()
        D_all, D_oth = set(), set(); first_all = first_oth = None; T = []; again = 0
        for j in range(r0, len(self.rel)):
            r = self.rel[j]; b = int(self.bug[r])
            if b in skip:
                continue
            x = self.lists[j][1]; o = bool(self.other[r])
            if x == shown[b]:
                D_all.discard(b); D_oth.discard(b)
            else:
                D_all.add(b)
                (D_oth.add if o else D_oth.discard)(b)
            tt = int(self.when[r])
            if D_all and first_all is None:
                first_all = tt
            if D_oth and first_oth is None:
                first_oth = tt
            T.append((tt, bool(D_oth)))
            now[b] = x
        res.update(outdated_all=bool(D_all), outdated=bool(D_oth), first_all=None if first_all is None else first_all - t0,
                   first=None if first_oth is None else first_oth - t0)
        # rows that nobody approved as they are, and approved rows that are not so any more
        res["unseen"] = sum(now[b] is not None for b in D_oth); res["entered"] = sum(shown[b] is None for b in D_oth)
        res["left"] = sum(now[b] is None for b in D_oth); res["differ"] = len(D_oth)
        # the state of the preview over time, for polling
        res["steps"] = [(tt - t0, d) for tt, d in T]
        # other ways to notice (transactions by others only)
        oth = self.other[a:]
        res["table"] = bool(oth.any()); res["table_first"] = int(self.when[a + int(np.argmax(oth))] - t0) if res["table"] else None
        tch = self.touch[np.searchsorted(self.touch, a, side="left"):]; tch = tch[self.other[tch]]
        res["condition"] = len(tch) > 0; res["condition_first"] = int(self.when[tch[0]] - t0) if len(tch) else None
        rl = self.rel[r0:]; rl = rl[self.other[rl]]; rl = [r for r in rl if int(self.bug[r]) not in skip]
        res["used"] = len(rl) > 0; res["used_first"] = int(self.when[rl[0]] - t0) if len(rl) else None
        lst = np.fromiter(listed, dtype=np.int64, count=len(listed))
        on = np.flatnonzero(np.isin(self.bug[a:], lst) & oth) + a
        res["version"] = len(on) > 0; res["version_first"] = int(self.when[on[0]] - t0) if len(on) else None
        res["values"] = any(shown[b] is not None for b in D_oth)
        return res


def polled(steps, w, tau):
    """run the preview again tau, 2 tau, ... seconds after it was taken, strictly before the decision at w
    returns (said to be outdated by the last run, time of the first run that saw a difference or None)"""
    last = (int(np.ceil(w / tau)) - 1) * tau
    said, seen = False, None
    for i, (tt, d) in enumerate(steps):
        if tt <= last:
            said = d
        if d and seen is None:
            q = int(np.ceil(tt / tau)) * tau
            if q <= last and (i + 1 == len(steps) or q < steps[i + 1][0]):
                seen = q
    return said, seen
