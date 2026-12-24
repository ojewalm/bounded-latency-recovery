"""The Spring adversary of Thomas and Le Boudec [36, Sec. V-A, Table IV] and
an exact packet-level model of the minimal interleaved regulator (IR) with
leaky-bucket contracts ([35, Eq. 49]) and of a bank of per-flow regulators.

Spring: three flows with contract gamma_{r,b}, all packets of size b,
I = b/r, 0 < d < I, 0 < eps < min(I - d, d/3), tau = 3I + 3eps - d.
A (source) and B (output of the non-FIFO system S1) per period k:
  A: d, I+eps, I+d, 2I+eps, 2I+2eps, 3I+2eps          (+ k*tau)
  F_A: f1, f2, f1, f2, f3, f3
  B: 2d, I+d, I+eps+d, 2I+eps+d, 2I+2eps+d, 3I+2eps+d  (+ k*tau)
  F_B: f1, f1, f2, f2, f3, f3
S1 delays every packet by d except the second f1 packet (delay 0).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple


@dataclass(frozen=True)
class SpringParams:
    I: float
    d: float
    eps: float

    @property
    def tau(self) -> float:
        return 3 * self.I + 3 * self.eps - self.d

    def check(self) -> None:
        assert 0 < self.d < self.I, "need 0 < d < I"
        assert 0 < self.eps < min(self.I - self.d, self.d / 3), "need 0 < eps < min(I-d, d/3)"


# (offset in A, flow, delay through S1, tag) for one period; tag distinguishes
# the first and second packet of a flow in a period
def _period(p: SpringParams) -> List[Tuple[float, str, float, str]]:
    I, d, e = p.I, p.d, p.eps
    return [(d, "f1", d, "a"), (I + e, "f2", d, "a"), (I + d, "f1", 0.0, "b"),
            (2 * I + e, "f2", d, "b"), (2 * I + 2 * e, "f3", d, "a"), (3 * I + 2 * e, "f3", d, "b")]


def spring_sequence(p: SpringParams, periods: int) -> List[Tuple[float, float, str, str]]:
    """List of (A_n, B_n, flow, tag) in source order."""
    p.check()
    out = []
    for k in range(periods):
        for off, f, dl, tag in _period(p):
            a = off + k * p.tau
            out.append((a, a + dl, f, tag))
    return out


def leaky_bucket_regulator(arrivals: Sequence[Tuple[float, str, float]], r: Dict[str, float],
                           b: Dict[str, float], interleaved: bool) -> List[float]:
    """Minimal regulator with leaky-bucket contract gamma_{r_f, b_f}.
    arrivals: (time, flow, length) in input (FIFO) order.
    interleaved=True: one FIFO queue for the aggregate ([35, Eq. 49]),
    i.e. D_n >= D_{n-1}. interleaved=False: bank of per-flow regulators.
    Implemented with the 802.1Qcr / INET eligibility-time recursion:
    bucket_empty_time tracks the time the bucket would be empty."""
    empty = {f: -b[f] / r[f] for f in r}
    group = float("-inf")
    out = []
    for t, f, L in arrivals:
        sched = empty[f] + L / r[f]
        full = empty[f] + b[f] / r[f]
        e = max(t, sched, group if interleaved else float("-inf"))
        empty[f] = sched if e < full else sched + e - full
        if interleaved:
            group = e
        out.append(e)
    return out


def run_spring(p: SpringParams, periods: int, b: float = 1.0, mode: str = "ir",
               upstream: str = "spring") -> Dict[str, object]:
    """mode: 'ir' (unversioned interleaved regulator), 'pfr' (per-flow
    regulators), 'ir_versioned' (IR where the second f1 packet of each period
    is a distinct flow f1~1 with its own contract, as with versioned paths).
    upstream: 'spring' (S1 reorders), 'fifo' (every packet delayed by d)."""
    seq = spring_sequence(p, periods)
    r = b / p.I
    rows = []
    for a, bb, f, tag in seq:
        if upstream == "fifo":
            bb = a + p.d
        fl = f + "~1" if (mode == "ir_versioned" and f == "f1" and tag == "b") else f
        rows.append((bb, fl, a))
    rows.sort(key=lambda x: x[0])
    flows = sorted({x[1] for x in rows})
    D = leaky_bucket_regulator([(t, f, b) for t, f, _ in rows], {f: r for f in flows}, {f: b for f in flows},
                               interleaved=(mode != "pfr"))
    delay_ir = [e - t for e, (t, _, _) in zip(D, rows)]
    delay_tot = [e - a for e, (_, _, a) in zip(D, rows)]
    per_period = [max(delay_tot[6 * k:6 * k + 6]) for k in range(periods)]
    return {"max_delay_regulator": max(delay_ir), "max_delay_total": max(delay_tot),
            "per_period_max_total": per_period}


def run_spring_k(p: SpringParams, k_alt: int, tail: int = 50, b: float = 1.0, versioned: bool = False) -> float:
    """Spring for k_alt periods, then the same sources with a FIFO upstream
    (every packet delayed by d) for `tail` periods: the adversary can only
    alternate paths k_alt times. Returns the peak end-to-end delay."""
    seq = spring_sequence(p, k_alt + tail)
    r = b / p.I
    rows = []
    for i, (a, bb, f, tag) in enumerate(seq):
        if i >= 6 * k_alt:
            bb = a + p.d
        fl = f + "~1" if (versioned and f == "f1" and tag == "b") else f
        rows.append((bb, fl, a))
    rows.sort(key=lambda x: x[0])
    flows = sorted({x[1] for x in rows})
    D = leaky_bucket_regulator([(t, f, b) for t, f, _ in rows], {f: r for f in flows}, {f: b for f in flows}, True)
    return max(e - a for e, (_, _, a) in zip(D, rows))
