"""run_moments.py on random small trackers: every answer against the rebuilt table and a slow walk through the transactions"""
import os, random, sys
import numpy as np, pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "exp")); sys.path.insert(0, os.path.dirname(__file__))
import bugs, run_moments
from test_bugs import listing, make


@pytest.mark.parametrize("seed", range(12))
def test_random_moments(tmp_path, monkeypatch, seed):
    monkeypatch.setattr(bugs, "MINROWS", 2); make(tmp_path, seed); H = bugs.load(tmp_path, "toy"); W = [g for g in bugs.statements(H, bugs.mine(H)) if g["kind"] == "condition"]; r = random.Random(seed); seen = 0
    for g in W:
        L = run_moments.Life(H, g); T, days = L.moments(8, int(H.when[0]), int(H.when[-1]), np.random.default_rng(seed), least=2); assert len(T) in (0, 8)
        for t in T.tolist():
            w = r.choice((5, 60, 300, 1500)); shown = listing(g, bugs.state_at(H, t + 1), L.show); now = listing(g, bugs.state_at(H, t + w), L.show); assert len(shown) >= 2
            last = {}                                              # who changed the entry of a bug last
            for k in range(len(H.when)):
                if t < H.when[k] < t + w:
                    x, y = (listing(g, z[None, :], L.show).get(0) if g["kind"] == "condition" and z[0] >= 0 else None for z in (H.before[k], H.after[k]))
                    if x != y: last[int(H.bug[k])] = int(H.who[k])
            d = {b for b in shown.keys() | now.keys() if shown.get(b) != now.get(b)}; seen += len(d); assert L.look(t, w) == (bool(d), any(last[b] != g["who"] for b in d), len(d))
    assert seen or not W


def test_moments_are_uniform():
    L = run_moments.Life.__new__(run_moments.Life); L.t, L.n = np.array([0, 100, 200, 900]), np.array([12, 3, 11, 0]); T, days = L.moments(80000, 50, 5000, np.random.default_rng(3))
    assert abs(days * 86400 - 750) < 1e-6 and T.min() >= 50 and ((T < 100) | ((T >= 200) & (T < 900))).all() and abs((T < 100).mean() - 50 / 750) < 0.004
