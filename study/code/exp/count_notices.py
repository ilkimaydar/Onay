"""count_notices.py: when did the first notice come, and which notices were withdrawn? Counted afterwards, from the raw files of the two bug trackers.

It uses nothing of bugs.py but the list of the bulk writes (time, person, bugs, changed columns). The condition of each write, the preview taken one day
earlier and every change since then are worked out here again, with plain dictionaries, from these definitions:
  condition   for each of nine columns whose values among the bugs of the write number at most three: one of these values; a changed column does not have the new value yet
  preview     title, columns of the condition, changed columns; it counts if at least half of the bugs of the write were selected then
  notice      from the first moment at which an entry differs from the preview and its last change came from another person than the writer, until there is none
Usage: python3 -B count_notices.py FOLDER_WITH_v02 TRACKER OUT.json [seconds]"""
import bisect, collections, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
NINE = ["product", "component", "version", "op_sys", "priority", "severity", "status", "resolution", "owner"]; ALL = NINE + ["title"]; FILE = {"status": "bug_status", "owner": "assigned_to", "title": "short_desc"}


def read(folder, tracker):
    """first row of every bug and all transactions (time, new bug or not, person, bug, {column: value}) in the order of the run"""
    d = os.path.join(folder, "v02", tracker); rep = json.load(open(os.path.join(d, "reports.json")))["reports"]; first = {int(b): {} for b in rep}; tx = collections.defaultdict(dict)
    for c in ALL:
        name = FILE.get(c, c); h = json.load(open(os.path.join(d, name + ".json")))[name]
        for b, us in h.items():
            b = int(b)
            if b not in first: continue
            us = sorted(us, key=lambda u: u["when"]); last = first[b][c] = us[0]["what"]
            for u in us[1:]:
                if u["what"] != last: tx[u["when"], 1, -1 if u["who"] is None else u["who"], b][c] = last = u["what"]
        del h
    for b, r in rep.items(): tx[r["opening"], 0, r["reporter"], int(b)] = first[int(b)]
    return sorted(tx.items(), key=lambda x: x[0])


def writes(folder, tracker):
    """the bulk writes with a condition, as bugs.py finds them"""
    import bugs
    H = bugs.load(folder, tracker); W = bugs.statements(H, bugs.mine(H))
    return [{"write": j, "t": int(g["t"]), "end": int(g["end"]), "who": int(g["who"]), "columns": sorted(bugs.COLS[c] for c in g["set"]), "bugs": sorted(int(H.ids[b]) for b in g["bugs"])} for j, g in enumerate(W) if g["kind"] == "condition"]


def main(folder, tracker, out, wait=86400):
    W = writes(folder, tracker); T = read(folder, tracker); times = [k[0] for k, _ in T]
    cut = lambda t, right: (bisect.bisect_right if right else bisect.bisect_left)(times, t)
    # table just before each write, only for the bugs of the write; and the whole table at the preview
    need = sorted([(cut(g["t"], False), 0, i) for i, g in enumerate(W)] + [(cut(g["t"] - wait, True), 1, i) for i, g in enumerate(W)])
    # first pass: the condition of every write from the rows of its bugs just before it
    row, pos, cond = {}, 0, {}
    def forward(row, pos, to):
        for (t, change, who, b), v in T[pos:to]:
            if change: row[b] = {**row[b], **v}
            else: row[b] = dict(v)
        return to
    for to, what, i in need:
        pos = forward(row, pos, to)
        if what: continue
        g = W[i]; mine = [row[b] for b in g["bugs"]]; one, new = {}, {}
        for (t, change, who, b), v in T[to:cut(g["end"], True)]:                    # the values that the write gives
            if change and who == g["who"] and b in set(g["bugs"]):
                for c in g["columns"]:
                    if c in v: new.setdefault(c, collections.Counter())[v[c]] += 1
        new = {c: n.most_common(1)[0][0] for c, n in new.items()}; assert set(new) == set(g["columns"]), (i, new)
        for c in NINE:
            v = {r[c] for r in mine}
            if len(v) <= 3: one[c] = v
        no = {c: new[c] for c in g["columns"] if c not in one or new[c] in one[c]}; cond[i] = one, no
        sel = [b for b, r in row.items() if all(r[c] in v for c, v in one.items()) and all(r[c] != v for c, v in no.items())]
        assert sorted(sel) == g["bugs"], f"write {g['write']}: the condition selects {len(sel)} bugs, the write {len(g['bugs'])}"
    # second pass: the preview one wait earlier, then every change up to the write
    row, pos, res = {}, 0, []
    for to, what, i in need:
        pos = forward(row, pos, to)
        if not what: continue
        g = W[i]; one, no = cond[i]; show = sorted(set(one) | set(no) | set(g["columns"]) | {"title"})
        entry = lambda r: tuple(r[c] for c in show) if r is not None and all(r[c] in v for c, v in one.items()) and all(r[c] != v for c, v in no.items()) else None
        shown = {b: e for b, r in row.items() if (e := entry(r)) is not None}
        if 2 * sum(b in shown for b in g["bugs"]) < len(g["bugs"]): continue
        now, state, last = {}, "holds", {}; story = []; t0 = g["t"] - wait
        for (t, change, who, b), v in T[to:cut(g["t"], False)]:
            old = now.get(b, row.get(b)); r = {**old, **v} if change else dict(v); before, after = entry(old), entry(r); now[b] = r
            if before == after: continue                                             # the entry stays as it was: no new last change
            last[b] = who != g["who"]; wrong = {x for x in last if entry(now[x]) != shown.get(x) and last[x]}
            s = "outdated" if wrong else "holds"
            if s != state: story.append([t - t0, s, None if s == "outdated" else "undone" if after == shown.get(b) else "changed again by the writer"]); state = s
        end = {b for b in last if entry(now[b]) != shown.get(b)}
        res.append({"write": g["write"], "rows": len(shown), "outdated": state == "outdated", "by_anybody": bool(end), "story": story})
    o, v = [x for x in res if x["outdated"]], [x for x in res if not x["outdated"]]; q = 0.75 * wait
    s = {"tracker": tracker, "wait_s": wait, "previews": len(res), "outdated": len(o), "valid": len(v), "first_notice_with_a_quarter_left": sum(x["story"][0][0] <= q for x in o), "last_notice_with_a_quarter_left": sum(x["story"][-1][0] <= q for x in o),
         "outdated_with_a_withdrawn_notice": sum(len(x["story"]) > 1 for x in o), "valid_with_a_withdrawn_notice": sum(bool(x["story"]) for x in v), "why_withdrawn": dict(collections.Counter(x["story"][-1][2] for x in v if x["story"])), "cases": [x for x in res if x["story"]]}
    json.dump({"summary": {k: x for k, x in s.items() if k != "cases"}, "previews": res}, open(out, "w"), separators=(",", ":")); print(json.dumps({k: x for k, x in s.items() if k != "cases"}, indent=1))
    for x in s["cases"]: print(x["write"], x["rows"], "outdated" if x["outdated"] else "valid", x["by_anybody"], x["story"])


if __name__ == "__main__":
    main(*sys.argv[1:4], *(int(x) for x in sys.argv[4:5]))
