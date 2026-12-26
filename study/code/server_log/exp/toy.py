"""toy.py: an invented tracker in the format of the data set, for dry runs only. Usage: python3 -B toy.py FOLDER [BUGS] [CHANGES]"""
import json, os, random, sys
from bugs import COLS, FILES


def make(folder, nb=3000, nc=12000, bulk=60, seed=1):
    r = random.Random(seed); T = 10 ** 7; hist = {c: {} for c in COLS}; rep = {}; ev = []
    val = {c: [f"{c}{i}" for i in range({"owner": 60, "component": 12, "title": 10 ** 6}.get(c, 5))] for c in COLS}
    for b in range(1, nb + 1):
        t = r.randrange(T // 2); rep[str(b)] = {"opening": t, "reporter": r.randrange(200)}
        for c in COLS: hist[c][str(b)] = [{"when": t, "what": r.choice(val[c]), "who": rep[str(b)]["reporter"]}]
    ev = [(r.randrange(T // 2, T), r.randrange(200), str(r.randrange(1, nb + 1)), r.choice(COLS)) for _ in range(nc)] + [(r.randrange(T // 2, T), r.randrange(200), None, "owner") for _ in range(bulk)]
    now = lambda c, b: hist[c][b][-1]
    for t, who, b, c in sorted(ev, key=lambda x: x[0]):
        if b is not None:
            if now(c, b)["when"] <= t: hist[c][b].append({"when": t, "what": r.choice(val[c]), "who": who})
        else:
            o, s, new = r.choice(val["owner"]), r.choice(val["status"]), r.choice(val["owner"]); tt = t
            for x in rep:
                if now("owner", x)["what"] == o != new and now("status", x)["what"] == s and now("owner", x)["when"] <= tt: hist["owner"][x].append({"when": tt, "what": new, "who": who}); tt += r.randrange(2)
    d = os.path.join(folder, "v02", "toy"); os.makedirs(d, exist_ok=True); json.dump({"reports": rep}, open(os.path.join(d, "reports.json"), "w"))
    for c in COLS: f = FILES.get(c, c); json.dump({f: hist[c]}, open(os.path.join(d, f + ".json"), "w"))


if __name__ == "__main__": make(sys.argv[1], *map(int, sys.argv[2:]))
