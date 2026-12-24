"""Forgetting lemma for leaky-bucket regulators (per-flow and interleaved).

Setting: packets enter a FIFO system S at A'_n; each flow's A' sequence is
leaky-bucket (rho_f, b_f) regular; S delays packet n by delta_n (FIFO for the
aggregate); a regulator configured (r_f, b_f), r_f >= rho_f, follows S.
Claim, with eta_f = 1 - rho_f / r_f:
  interleaved: D_n - A'_n <= max_{j <= n} [delta_j - eta_min (A'_n - A'_j)],
               eta_min = min over flows sharing the regulator;
  per-flow:    D_n - A'_n <= max_{j <= n, f(j) = f(n)} [delta_j - eta_{f(n)} (A'_n - A'_j)].
The interleaved claim with eta_{f(j)} in place of eta_min is false (checked).
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from certnet.spring import leaky_bucket_regulator  # noqa: E402


def _lb_source(rng, rho, b, n, lmin=0.2, lmax=1.0):
    """Random packet sequence conforming to (rho, b): greedy-ish with random gaps."""
    t, tokens, last, out = 0.0, b, 0.0, []
    for _ in range(n):
        L = rng.uniform(lmin, min(lmax, b))
        t += rng.choice([0.0, 0.0, rng.uniform(0, 3 * L / rho)])
        tokens = min(b, tokens + rho * (t - last)); last = t
        if tokens < L:                      # wait until conformant
            t += (L - tokens) / rho; tokens = L; last = t
        tokens -= L
        out.append((t, L))
    return out


def _scenario(rng, interleaved, nflows=4, npk=60):
    rho = {f"f{i}": rng.uniform(0.5, 2.0) for i in range(nflows)}
    eta = {f: rng.choice([0.0, 0.01, 0.05, 0.2]) for f in rho}
    r = {f: rho[f] / (1 - eta[f]) for f in rho}
    b = {f: rng.uniform(1.0, 3.0) for f in rho}
    pk = sorted((t, f, L) for f in rho for t, L in _lb_source(rng, rho[f], b[f], npk))
    # FIFO system S with regime-dependent delays (large early, small late, spikes)
    exits, prev = [], float("-inf")
    for k, (t, f, L) in enumerate(pk):
        d = rng.uniform(0, 5.0 if k < len(pk) // 3 else 0.5) + (8.0 if rng.random() < 0.02 else 0)
        prev = max(prev, t + d)
        exits.append(prev)
    D = leaky_bucket_regulator([(e, f, L) for e, (t, f, L) in zip(exits, pk)], r, b, interleaved)
    return pk, exits, D, eta


def _check(interleaved, trials=300):
    rng = random.Random(1 if interleaved else 2)
    worst = 0.0
    for _ in range(trials):
        pk, exits, D, eta = _scenario(rng, interleaved)
        delta = [e - t for e, (t, _, _) in zip(exits, pk)]
        emin = min(eta.values())
        for n, (tn, fn, _) in enumerate(pk):
            bound = max(delta[j] - (emin if interleaved else eta[fn]) * (tn - pk[j][0])
                        for j in range(n + 1) if interleaved or pk[j][1] == fn)
            worst = max(worst, (D[n] - tn) - bound)
    return worst


def test_forgetting_interleaved():
    assert _check(True) <= 1e-9


def test_forgetting_per_flow():
    assert _check(False) <= 1e-9


def _two_regimes(slack, n=400, switch=50):
    """Example (regulator memory) of proofs.tex: one flow at its regulated rate,
    two hops; per-regime worst case 0.6 end to end."""
    rate = 1.0 / (1 - slack)
    src = [float(k) for k in range(n)]
    d1 = [0.5 if k == 10 else 0.1 for k in range(n)]
    d2 = [0.5 if k == switch + 10 else 0.1 for k in range(n)]
    out1 = leaky_bucket_regulator([(t + d, "g", 1.0) for t, d in zip(src, d1)], {"g": rate}, {"g": 1.0}, True)
    out2 = leaky_bucket_regulator([(t + d, "g", 1.0) for t, d in zip(out1, d2)], {"g": rate}, {"g": 1.0}, True)
    return [o - s for o, s in zip(out2, src)]


def test_memory_without_slack_exceeds_both_regimes():
    e = _two_regimes(0.0)
    assert abs(max(e) - 1.0) < 1e-9 and abs(e[-1] - 1.0) < 1e-9


def test_slack_restores_per_regime_bound():
    e = _two_regimes(0.01)
    assert max(e) <= 0.6 + 1e-9
