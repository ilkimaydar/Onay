"""mb.cpp against a slow second program on invented dumps (both tar dialects, odd texts, equal values written differently)"""
import collections, csv, io, json, os, random, subprocess, tarfile, time
import pytest
HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.join(HERE, "..", "exp", "mb.cpp")
CLS = {0: (2, 4, 3), 3: (32, 311, 310), 6: (72, 74, 73)}                       # artist, release, recording: edit, merge, delete
T0 = 1_400_000_000


@pytest.fixture(scope="session")
def mb(tmp_path_factory):
    b = str(tmp_path_factory.mktemp("bin") / "mb"); subprocess.run(["g++", "-O1", "-std=c++17", "-Wall", "-Wno-misleading-indentation", "-o", b, SRC], check=True); return b


def stamp(t):
    s = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(int(t))); f = f"{t - int(t):.6f}"[1:]
    return s + (f.rstrip("0") if f.strip(".0") else "") + "+00"


def esc(s): return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")


NAMES = ["A", "Bé", 'C "x"', "D\\e", "F\tg", "", "7", None]
def value(r, p):
    if p == "name": return r.choice(NAMES)
    if p == "type_id": return r.choice([1, "1", 2, "2", None])
    if p == "ended": return r.choice([True, False, 1, 0, "1"])
    if p == "begin_date": return r.choice([{"year": 1980, "month": None, "day": None}, {"year": "1980"}, {"year": 1981, "month": 2, "day": 3}, None, {"year": None, "month": None, "day": None}])
    return {"names": [{"name": r.choice("XY"), "artist": {"id": r.choice([5, 6]), "name": r.choice("PQ")}, "join_phrase": r.choice(["", None, " & "])} for _ in range(r.choice((1, 2)))]}


def same(p, a, b):
    def n(v):
        if isinstance(v, bool): return str(int(v))
        if v is None: return ""
        if isinstance(v, dict):
            d = {k: n(x) for k, x in v.items()}; d = {k: x for k, x in d.items() if x != ""}; return d if d else ""
        return str(v)
    if p == "artist_credit":
        c = lambda v: "" if v is None else [(str(x["artist"]["id"]), x["name"] or "", x["join_phrase"] or "") for x in v["names"]]
        return c(a) == c(b)
    return n(a) == n(b)


def world(seed):
    r = random.Random(seed); ed, data, vote = [], {}, []; ids = r.sample(range(1, 5000), 260); PROPS = ["type_id", "ended", "begin_date"] if seed % 3 == 0 else ["name", "type_id", "ended", "begin_date", "artist_credit"]
    for i in ids:
        c = r.choice(list(CLS)[:1] if seed % 3 == 0 else list(CLS)); k = r.choices((0, 1, 2), (12, 1, 1))[0]; t = CLS[c][k]; o = T0 + r.random() * 3e6; auto = int(r.random() < 0.4); st = 2 if auto else r.choice([2, 2, 2, 3, 4, 5, 6, 7, 9, 1])
        cl = None if st == 1 else o if auto else o + r.random() * 7.5 * 86400; e = r.randrange(1, 9)
        if k == 0:
            ps = r.sample(PROPS, r.randrange(1, 4)); d = {"new": {p: value(r, p) for p in ps}, "old": {p: value(r, p) for p in ps}, "entity": {"id": r.choice([e, str(e)]), "name": "zz"}}
            if r.random() < 0.1: d["old"].pop(ps[0])
        elif k == 1: d = {"new_entity": {"id": 99, "name": "n"}, "old_entities": [{"id": e, "name": "o"}] + ([{"id": e % 8 + 1, "name": "o"}] if r.random() < 0.3 else [])}
        else: d = {"name": "gone", "entity_id": e}
        ed.append((i, r.randrange(1, 5), t, st, auto, o, cl)); data[i] = d
        for _ in range(r.choice((0, 0, 1, 2, 3)) if not auto else 0): vote.append((r.randrange(1, 9), i, o + r.random() * 6 * 86400))
    ed += [(9000 + j, 1, 90, 2, 1, T0 + j, T0 + j) for j in range(20)]; data.update({9000 + j: {"x": [1, {"y": "}"}]} for j in range(20)}); r.shuffle(ed)
    return ed, data, vote


def dump(path, w, fmt):
    ed, data, vote = w; jt = lambda d: esc(json.dumps(d, ensure_ascii=False))
    tb = {"edit": "".join(f"{i}\t{who}\t{t}\t{st}\t{a}\t{stamp(o)}\t{stamp(c) if c else chr(92) + 'N'}\t{stamp(o + 604800)}\t\\N\t1\n" for i, who, t, st, a, o, c in ed),
          "edit_area": "1\t2\n", "edit_data": "".join(f"{i}\t{jt(d)}\n" for i, d in data.items()), "edit_note": "junk " * 9999 + "\n",
          "vote": "".join(f"{j}\t{who}\t{e}\t1\t{stamp(t)}\tf\n" for j, (who, e, t) in enumerate(vote))}
    with tarfile.open(path, "w", format=fmt) as t:
        for n, s in {"TIMESTAMP": "x\n", **{"mbdump/" + k: v for k, v in tb.items()}}.items():
            b = s.encode(); h = tarfile.TarInfo(n); h.size = len(b); h.mtime = 1.5
            t.addfile(h, io.BytesIO(b))


def slow(w):
    ed, data, vote = w; kind = {t: (c, k) for c, ts in CLS.items() for k, t in enumerate(ts)}; r6 = lambda t: round(t, 6); cells = collections.Counter(); ch = collections.defaultdict(list)
    B = [3600, 21600, 86400, 172800, 259200, 432000, 6.9 * 86400, 7.1 * 86400, 14 * 86400]
    for i, who, t, st, a, o, c in ed:
        if t in kind and st == 2:
            cl, k = kind[t]; d = data[i]
            if k == 0:
                for p, v in d["new"].items():
                    if not same(p, v, d["old"].get(p)): ch[cl, int(d["entity"]["id"])].append((r6(c), i, who, p, v))
            elif k == 1: [ch[cl, x["id"]].append((r6(c), i, who, None, None)) for x in d["old_entities"]]
            else: ch[cl, d["entity_id"]].append((r6(c), i, who, None, None))
    for i, who, t, st, a, o, c in ed:
        if t not in kind or kind[t][1] or a or st == 1: continue
        d = data[i]; ps = [p for p, v in d["new"].items() if not same(p, v, d["old"].get(p))]
        if not ps: continue
        cur, gone, first, kd, fs, fo = {}, False, None, 0, None, None; o, c = r6(o), r6(c)
        for tt, e, w2, p, v in sorted(ch[kind[t][0], int(d["entity"]["id"])], key=lambda x: (x[0], x[1])):
            if not o < tt < c or e == i: continue
            if p is None: gone = True
            else: cur[p] = v
            bad = gone or any(p in cur and not same(p, cur[p], d["old"].get(p)) and not same(p, cur[p], d["new"][p]) for p in ps); st_ = gone or any(p in cur and not same(p, cur[p], d["old"].get(p)) for p in ps)
            if bad and first is None: first, kd = tt, 2 if gone else 1
            if st_ and fs is None: fs = tt
            if bad and fo is None and w2 != who: fo = tt
        now = gone or any(p in cur and not same(p, cur[p], d["old"].get(p)) and not same(p, cur[p], d["new"][p]) for p in ps)
        vs = [r6(x[2]) for x in vote if x[1] == i]; b = sum(c - o >= x for x in B)
        cells[time.gmtime(o).tm_year, t, st, b, kd, int(now), int(fs is not None), int(fo is not None), -1 if first is None else min(19, int(20 * (c - first) / (c - o))), min(9, len(vs)), min(9, sum(first is not None and first < x <= c for x in vs))] += 1
    return cells


@pytest.mark.parametrize("seed", range(12))
def test_mb(mb, tmp_path, seed):
    w = world(seed); p = str(tmp_path / "d.tar"); dump(p, w, tarfile.GNU_FORMAT if seed % 2 else tarfile.PAX_FORMAT)
    r = subprocess.run([mb, str(tmp_path), "2011-06-01", "2026-12-01"], stdin=open(p, "rb"), capture_output=True, text=True); assert r.returncode == 0, r.stderr
    got = collections.Counter({tuple(map(int, x[:-1])): int(x[-1]) for x in list(csv.reader(open(tmp_path / "proposals.csv")))[1:]}); want = slow(w)
    assert got == want, (sum(want.values()), {k: (got[k], want[k]) for k in set(got) | set(want) if got[k] != want[k]})
    m = json.load(open(tmp_path / "meta.json")); assert m["proposals"] == sum(want.values()) and m["edits"] == len(w[0]) and m["unread"] == 0


def ordered(seed):
    """the same invented world with edit numbers and rows in the order of the opening times, as in the real dump"""
    ed, data, vote = world(seed); ed = sorted(ed, key=lambda e: e[5]); no = {e[0]: i + 1 for i, e in enumerate(ed)}
    return [(no[e[0]],) + e[1:] for e in ed], {no[e[0]]: data[e[0]] for e in ed}, [(who, no[e], t) for who, e, t in vote]


@pytest.mark.parametrize("seed", range(8))
def test_a_part_is_counted_right(mb, tmp_path, seed):
    """stopped somewhere in the table of the changes: every proposal decided before the reported horizon is there with its right entries, and no other"""
    w = ordered(seed); p = str(tmp_path / "d.tar"); dump(p, w, tarfile.GNU_FORMAT if seed % 2 else tarfile.PAX_FORMAT); raw = open(p, "rb").read()
    a = raw.index(b"mbdump/edit_data"); b = raw.index(b"junk junk"); r0 = random.Random(seed); done = 0
    for at in sorted(r0.randrange(a + 2000, b) for _ in range(6)):
        r = subprocess.run([mb, str(tmp_path), "2011-06-01", "2026-12-01", "0", str(at)], stdin=open(p, "rb"), capture_output=True, text=True)
        if r.returncode == 6: continue
        assert r.returncode == 0, r.stderr
        m = json.load(open(tmp_path / "meta.json")); h = m["horizon"]; assert m["stopped_by"] == "the size limit" and not m["votes_complete"] and m["missing_before_horizon"] == 0
        got = collections.Counter({tuple(map(int, x[:-1])): int(x[-1]) for x in list(csv.reader(open(tmp_path / "proposals.csv")))[1:]}); ed, data, _ = w
        want = slow_before(w, h); assert got == want, (at, sum(want.values()), sum(got.values())); done += sum(want.values())
    assert done > 20


@pytest.mark.parametrize("seed", range(6))
def test_a_part_that_starts_in_the_middle(mb, tmp_path, seed):
    """the rows of the changes begin with a later edit, as rewritten tables do; the older ones come behind the cut"""
    ed, data, vote = ordered(seed + 20); k = 60 + 9 * seed; ids = list(data); turned = {i: data[i] for i in ids[k:] + ids[:k]}; p = str(tmp_path / "d.tar"); dump(p, (ed, turned, vote), tarfile.GNU_FORMAT); raw = open(p, "rb").read()
    at = raw.index(("\n%d\t{" % ids[0]).encode(), raw.index(b"mbdump/edit_data")) + 1
    r = subprocess.run([mb, str(tmp_path), "2011-06-01", "2026-12-01", "0", str(at)], stdin=open(p, "rb"), capture_output=True, text=True); assert r.returncode == 0, r.stderr
    m = json.load(open(tmp_path / "meta.json")); s, h = m["start"], m["horizon"]; assert s > T0 and m["missing_before_horizon"] == 0
    got = collections.Counter({tuple(map(int, x[:-1])): int(x[-1]) for x in list(csv.reader(open(tmp_path / "proposals.csv")))[1:]}); w = (ed, data, []); early = [e for e in ed if e[4] == 0 and e[6] is not None and round(e[5], 6) < s and round(e[6], 6) < h]
    want = slow_before(w, h); base = slow_before((ed, data, []), h)
    for e in early: want = want - (base - slow_before(([(*x[:4], 1 if x[0] == e[0] else x[4], *x[5:]) for x in ed], data, []), h)) if e[3] == 2 else want - (base - slow_before(([x for x in ed if x[0] != e[0]], data, []), h))
    assert got == +want


def slow_before(w, h):
    """the slow program on the whole world, but only proposals decided before h are counted; without votes"""
    ed, data, vote = w; late = {e[0] for e in ed if e[6] is not None and round(e[6], 6) >= h and e[4] == 0 and e[3] != 2}      # proposals that were not applied and end later: they change nothing, leave them out
    full = slow(([e for e in ed if e[0] not in late], data, [])); applied_late = [e for e in ed if e[6] is not None and round(e[6], 6) >= h and e[4] == 0 and e[3] == 2]
    for e in applied_late: full -= only(w, e[0], late)
    return +full


def only(w, i, late):
    """the cell of one applied proposal"""
    ed, data, vote = w; one = [e for e in ed if e[0] not in late]; a = slow((one, data, [])); b = slow(([(*e[:4], 1 if e[0] == i else e[4], *e[5:]) for e in one], data, [])); return a - b


def test_votes_cut_off(mb, tmp_path):
    w = ordered(3); p = str(tmp_path / "d.tar"); dump(p, w, tarfile.GNU_FORMAT); raw = open(p, "rb").read(); at = raw.index(b"mbdump/vote") + 700
    r = subprocess.run([mb, str(tmp_path), "2011-06-01", "2026-12-01", "0", str(at)], stdin=open(p, "rb"), capture_output=True, text=True); assert r.returncode == 0, r.stderr
    m = json.load(open(tmp_path / "meta.json")); assert not m["votes_complete"]; got = collections.Counter({tuple(map(int, x[:-1])): int(x[-1]) for x in list(csv.reader(open(tmp_path / "proposals.csv")))[1:]}); assert got == slow((w[0], w[1], []))


def test_broken_download_is_a_part(mb, tmp_path):
    w = ordered(5); p = str(tmp_path / "d.tar"); dump(p, w, tarfile.GNU_FORMAT); raw = open(p, "rb").read(); at = (raw.index(b"mbdump/edit_data") + raw.index(b"junk junk")) // 2; open(p, "wb").write(raw[:at])
    r = subprocess.run([mb, str(tmp_path), "2011-06-01", "2026-12-01"], stdin=open(p, "rb"), capture_output=True, text=True); assert r.returncode == 0, r.stderr
    m = json.load(open(tmp_path / "meta.json")); assert m["stopped_by"] == "the end of the download" and m["horizon"] > T0
