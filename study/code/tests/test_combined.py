"""the indexes of run_combined.py: every type of statement is the beginning of an index, and no smaller number of chains exists"""
import itertools, os, random, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "exp")]
from run_combined import chains, design, shape


def brute(sets):
    """smallest cover by chains = largest set of types of which none contains another (Dilworth)"""
    S = list(sets); return max(len(c) for k in range(1, len(S) + 1) for c in itertools.combinations(S, k) if not any(a < b or b < a for a, b in itertools.combinations(c, 2)))


def test_chains():
    r = random.Random(7)
    for _ in range(300):
        S = {frozenset(c for c in "abcde" if r.random() < 0.5) for _ in range(r.randint(1, 9))}; C = chains(S)
        assert sorted(map(sorted, (s for c in C for s in c))) == sorted(map(sorted, S)) and all(a < b for c in C for a, b in zip(c, c[1:])) and len(C) == brute(S)


def test_design():
    P = ["UPDATE bug SET owner = 'x' WHERE status = 'a = b AND product = c' AND product = 'p' AND owner <> 'x'", "UPDATE bug SET owner = 'x' WHERE status = 'n' AND owner <> 'x'", "UPDATE bug SET status = 'x' WHERE owner = 'o' AND status <> 'x'"]
    assert shape(P[0]) == ({"status", "product"}, {"owner"}); d = dict(product=5, status=9, owner=50)
    assert sorted(design("types", P, d)) == [["owner", "status"], ["status", "product", "owner"]] and design("one", P, d) == [["status"]] and design("none", P, d) == [] and len(design("column", P, d)) == 9
