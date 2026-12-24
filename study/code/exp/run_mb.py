"""run_mb.py: fetches the newest edit dump of MusicBrainz, streams it through mb.cpp, adds up the tables of our experiments.

Usage: python3 -B run_mb.py OUTDIR [--minutes M]     (needs g++ and lbzip2 or pbzip2 or bzip2; nothing is stored but the sums)
       With --minutes the download ends after M minutes; mb.cpp then counts the part that it has seen completely and says which part that is.
       python3 -B run_mb.py OUTDIR --cells    (only the tables, from OUTDIR/proposals.csv)
Dump: https://data.metabrainz.org/pub/musicbrainz/data/fullexport/ , file mbdump-edit.tar.bz2, CC BY-NC-SA 3.0
"""
import collections, concurrent.futures as cf, csv, hashlib, json, os, random, shutil, subprocess, sys, time, urllib.request
BASE = "https://data.metabrainz.org/pub/musicbrainz/data/fullexport/"; MIRROR = "https://mirrors.dotsrc.org/MusicBrainz/data/fullexport/"
UA = {"User-Agent": "research-script"}; PIECE, CONNECTIONS = 16 << 20, 4
FROM, TO = "2011-06-01", "2026-12-01"
HERE = os.path.dirname(os.path.abspath(__file__))
CLASS = {2: "artist", 11: "label", 21: "release group", 32: "release", 42: "work", 62: "place", 72: "recording", 82: "area", 132: "instrument", 141: "series", 151: "event"}
WAIT = ["under 1 h", "1 to 6 h", "6 to 24 h", "1 to 2 days", "2 to 3 days", "3 to 5 days", "5 to 6.9 days", "about 7 days", "7.1 to 14 days", "over 14 days"]
STATUS = {2: "applied", 3: "voted down", 4: "failed dependency", 5: "error", 6: "failed prerequisite", 7: "no votes", 9: "cancelled"}


def text(url):
    for i in range(6):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research-script"}), timeout=60).read().decode()
        except Exception as e:
            print("retry", i, url, e, flush=True); time.sleep(10 * (i + 1))
    raise SystemExit("not reachable: " + url)


def share(a, b): return a / b if b else None


def piece(url, a, b, tries=6, timeout=90):
    """bytes a to b (b included) of a file"""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=dict(UA, Range=f"bytes={a}-{b}")), timeout=timeout) as q: d = q.read()
            if len(d) == b - a + 1: return d
            raise IOError(f"{len(d)} bytes instead of {b - a + 1}")
        except Exception as e:
            if i + 1 == tries: raise
            print("retry", i, a, repr(e)[:100], flush=True); time.sleep(4 * (i + 1))


def length(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=dict(UA, Range="bytes=0-0")), timeout=30) as q: return int(q.headers["Content-Range"].split("/")[-1])


def source(last, name):
    """the official host, or a public mirror if it holds the same file (same length, three pieces drawn at random are equal) and is faster"""
    main, other = BASE + last + "/" + name, MIRROR + last + "/" + name; n = length(main); note = {"official": main, "bytes": n}
    try:
        if length(other) != n: raise IOError("another length")
        at = [random.Random(5).randrange(0, n - (1 << 20)) for _ in range(3)]; same = all(piece(main, x, x + (1 << 20) - 1) == piece(other, x, x + (1 << 20) - 1, 2, 30) for x in at); t = time.time(); piece(other, 5 * 10 ** 8, 5 * 10 ** 8 + PIECE - 1, 2, 30); v = PIECE / (time.time() - t) / 1e6
        note["mirror"] = {"url": other, "same_pieces": same, "MB_per_s": round(v, 1)}
        if same and v > 6: return other, n, note
    except Exception as e: note["mirror"] = {"url": other, "not_used": repr(e)[:120]}
    return main, n, note


def tables(path):
    n = [collections.Counter() for _ in range(9)]; tot = collections.Counter(); left = collections.Counter(); byy = collections.defaultdict(collections.Counter); byw = collections.defaultdict(collections.Counter); byt = collections.defaultdict(collections.Counter); conf = collections.Counter(); va = collections.Counter()
    for r in csv.DictReader(open(path)):
        r = {k: int(v) for k, v in r.items()}; c = r["count"]; o = r["overtaken"] > 0; st = r["status"]
        if st in (2, 4, 6): conf[STATUS[st], "outdated" if r["at_decision"] else "holds"] += c
        if st == 5: conf[STATUS[st], "outdated" if r["at_decision"] else "holds"] += c
        tot["all"] += c; tot["status " + STATUS.get(st, str(st))] += c; tot["overtaken, any outcome"] += c * o
        if st not in (2, 3, 4, 6):                      # decided: applied, voted down, failed because of other changes
            continue
        tot["decided"] += c; tot["overtaken"] += c * o; tot["entity gone"] += c * (r["overtaken"] == 2); tot["overtaken by another editor"] += c * r["by_other"]; tot["overtaken, strict"] += c * r["strict"]; tot["outdated at the decision"] += c * r["at_decision"]
        tot["votes"] += c * r["votes"]; tot["votes after"] += c * r["votes_after"]; tot["overtaken with a vote after"] += c * (r["votes_after"] > 0); tot["with a vote"] += c * (r["votes"] > 0)
        for d, k in ((byy, r["year"]), (byw, WAIT[r["wait"]]), (byt, CLASS[r["type"]])):
            d[k]["n"] += c; d[k]["overtaken"] += c * o; d[k]["votes"] += c * r["votes"]; d[k]["votes after"] += c * r["votes_after"]; d[k]["vote after"] += c * (r["votes_after"] > 0)
        if o: left[r["left20"]] += c; va[r["votes_after"]] += c
    ov = tot["overtaken"]; cum = 0; q = 0
    for b in range(19, -1, -1):                          # share of overtaken proposals with at least b/20 of the wait still to come
        cum += left[b]
        if b == 5: q = cum
    f, p = conf["failed dependency", "outdated"] + conf["failed prerequisite", "outdated"], sum(v for (s, _), v in conf.items() if s.startswith("failed"))
    return {"totals": dict(tot), "overtaken_share": share(ov, tot["decided"]), "overtaken_strict_share": share(tot["overtaken, strict"], tot["decided"]), "by_other_share": share(tot["overtaken by another editor"], tot["decided"]),
            "quarter_of_wait_left": share(q, ov), "wait_left_20_bins": [left[b] for b in range(20)], "vote_after_share": share(tot["overtaken with a vote after"], ov), "votes_after_share_of_all_votes": share(tot["votes after"], tot["votes"]),
            "votes_after_histogram": dict(sorted(va.items())), "log_finds_recorded_failures": share(f, p), "log_marks_applied": share(conf["applied", "outdated"], conf["applied", "outdated"] + conf["applied", "holds"]),
            "outcome_against_log": {f"{a}|{b}": v for (a, b), v in sorted(conf.items())}, "by_year": {str(k): dict(v) for k, v in sorted(byy.items())}, "by_wait": {k: dict(byw[k]) for k in WAIT if k in byw}, "by_class": {k: dict(v) for k, v in byt.items()}}


def main(out, only=False, minutes=0.0):
    t0 = time.time(); os.makedirs(out, exist_ok=True); res = {"from": FROM, "to": TO}
    if not only:
        last = text(BASE + "LATEST").strip().strip("/"); url = BASE + last + "/mbdump-edit.tar.bz2"
        want = next((l.split()[0] for l in text(BASE + last + "/SHA256SUMS").splitlines() if l.split()[-1].lstrip("*").endswith("mbdump-edit.tar.bz2")), None)
        print("dump", last, "sha256", want, flush=True)
        subprocess.run(["g++", "-O2", "-std=c++17", "-march=native", "-o", os.path.join(out, "..", "mb_bin"), os.path.join(HERE, "mb.cpp")], check=True); binary = os.path.abspath(os.path.join(out, "..", "mb_bin"))
        un = next((c for c in (["lbzip2", "-dc", "-n", os.environ.get("MB_THREADS", "8")], ["pbzip2", "-dc", "-p8"], ["bzip2", "-dc"]) if shutil.which(c[0])), None); print("unpack with", un, flush=True)
        url, whole, note = source(last, "mbdump-edit.tar.bz2"); print("read from", url, json.dumps(note), flush=True)
        un_p = subprocess.Popen(un, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL); mb = subprocess.Popen([binary, out, FROM, TO], stdin=un_p.stdout, stdout=subprocess.PIPE, text=True); un_p.stdout.close()
        import threading
        h = hashlib.sha256(); size = [0]; end = time.time() + 60 * minutes if minutes else None
        def feed():
            ex = cf.ThreadPoolExecutor(CONNECTIONS); wait, nxt, told = collections.deque(), 0, time.time()
            try:
                while (nxt < whole or wait) and not (end and time.time() > end):
                    while nxt < whole and len(wait) < CONNECTIONS + 2: z = min(whole, nxt + PIECE); wait.append(ex.submit(piece, url, nxt, z - 1)); nxt = z
                    b = wait.popleft().result(); un_p.stdin.write(b); h.update(b); size[0] += len(b)
                    if time.time() - told > 60: told = time.time(); print(f"downloaded {size[0] / 1e9:.2f} of {whole / 1e9:.2f} GB after {time.time() - t0:.0f} s", flush=True)
            except BrokenPipeError: pass
            except Exception as e: print("download ended:", repr(e)[:200], flush=True)
            ex.shutdown(wait=False, cancel_futures=True)
            try: un_p.stdin.close()
            except BrokenPipeError: pass
        th = threading.Thread(target=feed); th.start()
        for l in mb.stdout: print(l, end="", flush=True)
        th.join(); rc = [un_p.wait(), mb.wait()]; print("return codes (unpack, count)", rc, f"read {size[0] / 1e9:.2f} of {whole / 1e9:.2f} GB", flush=True); full = size[0] == whole
        res.update(dump=last, url=url, source=note, bytes=size[0], bytes_of_the_file=whole, read_completely=full, sha256=h.hexdigest(), sha256_stated=want, sha256_equal=h.hexdigest() == want if full else None, return_codes=rc)
        if full and h.hexdigest() != want: raise SystemExit("checksum differs")
        if mb.returncode: raise SystemExit("mb failed")
    res["code_sha256"] = {f: hashlib.sha256(open(os.path.join(HERE, f), "rb").read()).hexdigest() for f in ("mb.cpp", "run_mb.py")}
    res["meta"] = json.load(open(os.path.join(out, "meta.json"))); res["tables"] = tables(os.path.join(out, "proposals.csv"))
    if not res["meta"].get("votes_complete", True): res["tables"].update(vote_after_share=None, votes_after_share_of_all_votes=None, votes_after_histogram=None)
    res["seconds"] = round(time.time() - t0, 1)
    json.dump(res, open(os.path.join(out, "result.json"), "w"), indent=1); t = res["tables"]
    print({k: t[k] for k in ("overtaken_share", "by_other_share", "quarter_of_wait_left", "vote_after_share", "log_finds_recorded_failures", "log_marks_applied")}, res["seconds"], "s")


if __name__ == "__main__":
    main(sys.argv[1], "--cells" in sys.argv, float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 0.0)
