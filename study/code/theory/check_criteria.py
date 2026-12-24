"""check_criteria.py: tries to break Theorems 1 and 2 of CP5 on all small cases.

A state gives every key one row or "absent" (None). A preview v maps a state to what the approver sees.
A watcher knows v(D0) and the log: per transaction the written keys with their new rows (after images),
or with old and new rows (both images). It is exact if it can always tell whether v(current state) = v(D0).

The program decides the existence of an exact watcher from first principles, without the theorems:
for every shown preview, every set of written keys and every final content of these keys it collects all start
states that the watcher cannot tell apart and asks whether they agree on the answer.
Then it compares the result with the criteria:
  Theorem 1 (after images): two states with the same preview can be mixed key by key.
  Theorem 2 (both images):  for every set of keys, the fibres of a preview class are equal or disjoint.

Usage: python3 -B check_criteria.py [number of random previews] [seed] [result.json]
The number of cases is fixed by the arguments, so that a second run gives the same counts.
"""
import itertools, json, random, sys, time


def classes(states, v):
    c = {}
    for d in states:
        c.setdefault(v[d], set()).add(d)
    return c


def put(d, keys, vals):
    d = list(d)
    for k, x in zip(keys, vals):
        d[k] = x
    return tuple(d)


def subsets(n):
    for r in range(1, n + 1):
        yield from itertools.combinations(range(n), r)


def exact_after(dom, cls):
    """first principles: watcher sees the preview and the after images"""
    n = len(dom)
    for c in cls.values():
        for q in subsets(n):
            for u in itertools.product(*(dom[k] for k in q)):
                a = {put(d, q, u) in c for d in c}
                if len(a) > 1:
                    return False
    return True


def exact_both(dom, cls):
    """first principles: watcher also sees the before image of every written key"""
    n = len(dom)
    for c in cls.values():
        for q in subsets(n):
            g = {}
            for d in c:
                g.setdefault(tuple(d[k] for k in q), []).append(d)
            for w, ds in g.items():
                for u in itertools.product(*(dom[k] for k in q)):
                    if len({put(d, q, u) in c for d in ds}) > 1:
                        return False
    return True


def mixable(cls):
    """criterion of Theorem 1: single-key exchange keeps the preview"""
    for c in cls.values():
        for d, e in itertools.product(c, c):
            for k in range(len(d)):
                if d[k] != e[k] and put(d, (k,), (e[k],)) not in c:
                    return False
    return True


def is_product(dom, cls):
    n = len(dom)
    for c in cls.values():
        size = 1
        for k in range(n):
            size *= len({d[k] for d in c})
        if size != len(c):
            return False
    return True


def rectangular(cls):
    """criterion of Theorem 2: fibres over every set of keys are equal or disjoint"""
    for c in cls.values():
        n = len(next(iter(c)))
        for q in subsets(n - 1 + 1):
            if len(q) == n:
                continue
            rest = [k for k in range(n) if k not in q]
            f = {}
            for d in c:
                f.setdefault(tuple(d[k] for k in q), set()).add(tuple(d[k] for k in rest))
            for a, b in itertools.combinations(f.values(), 2):
                if a & b and a != b:
                    return False
    return True


def exact_by_search(dom, cls, both, steps):
    """second, independent route: play all histories of single writes up to a length and compare what the watcher has seen"""
    n = len(dom)
    for c in cls.values():
        level = {(): [(d, d) for d in c]}          # log -> list of (start, current)
        for _ in range(steps):
            nxt = {}
            for log, pairs in level.items():
                for d0, d in pairs:
                    for k in range(n):
                        for x in dom[k]:
                            e = put(d, (k,), (x,))
                            nxt.setdefault(log + ((k, d[k], x) if both else (k, x),), []).append((d0, e))
            for pairs in nxt.values():
                if len({e in c for _, e in pairs}) > 1:
                    return False
            level = nxt
    return True


def main(count=90000, seed=20261224, out=None):
    rng = random.Random(seed)
    t0 = time.process_time()
    tally = {"previews": 0, "after_exact": 0, "both_exact": 0, "searched": 0, "disagree": 0, "both_only": 0}
    shapes = [((0, 1), (0, 1)), ((0, 1, 2), (0, 1)), ((0, 1), (0, 1), (0, 1)), ((0, 1, 2), (0, 1, 2)), ((0, 1, 2), (0, 1), (0, 1))]
    # 1. all previews with two values on 2x2 and 2x2x2 states, and all partitions-by-labels on 2x2
    for dom, labels in [(shapes[0], 4), (shapes[2], 2), (shapes[1], 2)]:
        states = list(itertools.product(*dom))
        for lab in itertools.product(range(labels), repeat=len(states)):
            one(dom, states, dict(zip(states, lab)), tally, search=len(states) <= 6)
    allcases = dict(tally)
    print("exhaustive part", tally, round(time.process_time() - t0, 1), "s", flush=True)
    # 2. random previews; half of them are built to satisfy a criterion, so that both answers are frequent
    for _ in range(count):
        dom = rng.choice(shapes)
        states = list(itertools.product(*dom))
        kind = rng.randrange(4)
        if kind == 0:
            v = {d: rng.randrange(rng.choice((2, 3, 6))) for d in states}
        elif kind == 1:                                   # row by row: preview is a tuple of functions of single rows
            f = [{x: rng.randrange(3) for x in dk} for dk in dom]
            v = {d: tuple(f[k][x] for k, x in enumerate(d)) for d in states}
        elif kind == 2:                                   # additive summary modulo a small number
            m = rng.choice((2, 3, 5))
            f = [{x: rng.randrange(m) for x in dk} for dk in dom]
            v = {d: sum(f[k][x] for k, x in enumerate(d)) % m for d in states}
        else:                                             # one point moved in a product partition
            f = [{x: rng.randrange(2) for x in dk} for dk in dom]
            v = {d: tuple(f[k][x] for k, x in enumerate(d)) for d in states}
            d = rng.choice(states); v[d] = v[rng.choice(states)]
        one(dom, states, v, tally, search=len(states) <= 9 and rng.random() < 0.1)
    print("with random part", tally, round(time.process_time() - t0, 1), "s")
    print("RESULT", "PASS" if tally["disagree"] == 0 else "FAIL")
    if out:
        sizes = sorted({len(list(itertools.product(*d))) for d in shapes})
        json.dump({"program": "check_criteria.py", "seed": seed, "random_previews": count, "exhaustive_part": allcases,
                   "all": tally, "states_smallest": sizes[0], "states_largest": sizes[-1],
                   "result": "PASS" if tally["disagree"] == 0 else "FAIL"}, open(out, "w"), indent=1)
    return tally


def one(dom, states, v, tally, search):
    cls = classes(states, v)
    a, b = exact_after(dom, cls), exact_both(dom, cls)
    ca, cb, cp = mixable(cls), rectangular(cls), is_product(dom, cls)
    tally["previews"] += 1
    tally["after_exact"] += a
    tally["both_exact"] += b
    tally["both_only"] += b and not a
    if a != ca or a != cp or b != cb or (a and not b):
        tally["disagree"] += 1
        print("COUNTEREXAMPLE", dom, v, a, ca, cp, b, cb)
    if search:
        tally["searched"] += 1
        if exact_by_search(dom, cls, False, len(dom)) != a or exact_by_search(dom, cls, True, len(dom)) != b:
            tally["disagree"] += 1
            print("COUNTEREXAMPLE (search)", dom, v, a, b)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 90000, int(sys.argv[2]) if len(sys.argv) > 2 else 20261224,
         sys.argv[3] if len(sys.argv) > 3 else None)
