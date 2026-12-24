"""Network-calculus certifier for TSN with CBS and interleaved regulators.

Every formula below is taken from Mohammadpour, Stai, Mohiuddin, Le Boudec,
ITC 30, 2018 (arXiv:1804.10608), equation numbers as in the paper:

  Thm III.1  rate-latency service curve of the class-based FIFO system (CBFS)
             for class A (Eqs. 1-2) and class B (Eqs. 3-4), with CDT
             constrained by an LB arrival curve (r_ij, b_ij).
  Thm III.2  per-flow response-time bound in the CBFS (Eq. 5).
  Eq. 7      combined CBFS + downstream interleaved-regulator bound C(i,j,k,x).
  Thm III.3  interleaved-regulator response time H (Eq. 8).
  Eq. 9      end-to-end bound: sum of C over consecutive hop pairs + last S.
  Eq. 11     interleaved-regulator backlog bound.
  Eq. 12     CBFS backlog bound.

Validity conditions checked explicitly (a certificate is refused if any fails):
  * r_ij < c_ij (CDT must leave capacity);
  * sum of class-x rates on (i,j) <= R^x_ij (needed for a finite bound);
  * flows conform to their source regulation (an assumption, see the
    fault hypothesis; enforced in practice by 802.1Qci policing).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .model import AVB_CLASSES, Flow, Link, Network, Port


# --------------------------------------------------------------- Thm III.1

def class_max_packet(net: Network, link: Link, cls: str) -> float:
    fl = net.flows_on(link, cls)
    m = max((f.max_packet for f in fl), default=0.0)
    ff = net.ports[link].frame_floor
    return max(m, ff.get(cls, 0.0)) if ff else m


TFA_ARCHS = ("tas_sp", "tas_cbs")      # no regulators: arrival curves propagate
SP_ARCHS = ("tas_sp", "tas_ats")       # strict-priority queues, no credit
CBS_ARCHS = ("cbs_ats", "tas_cbs")     # CBS queues
REG_ARCHS = ("cbs_ats", "tas_ats")     # ATS regulators at every hop


def arch(net: Network) -> str:
    return getattr(net, "arch", "cbs_ats")


def flow_burst(net: Network, f: Flow, link: Link) -> float:
    """Burst of f at the input of the queue of `link`. With regulators it is
    the configured burst b_f; without them, b_f + r_f J, J the bound on the
    delay of f upstream of `link` (total flow analysis)."""
    jit = getattr(net, "_jit", None)
    if not jit:
        return f.burst
    return f.burst + f.rate * jit.get((f.name, link), 0.0)


def service_curve(net: Network, link: Link, cls: str) -> Tuple[float, float]:
    """Return (R^x_ij, T^x_ij) of the rate-latency service curve: Thm III.1 of
    Mohammadpour et al. for CBS queues; for strict-priority queues, the
    leftover service of a non-preemptive strict-priority server, with the
    gate-closed time of scheduled traffic counted as CDT (r_H, b_H)."""
    p = net.ports[link]
    if arch(net) in SP_ARCHS:
        c, r, b = p.capacity, p.cdt_rate, p.cdt_burst
        LA = class_max_packet(net, link, "A")
        LB = class_max_packet(net, link, "B")
        LE = p.be_max_packet
        if cls == "A":
            return c - r, (max(LB, LE) + b) / (c - r)
        if cls == "B":
            fa = net.flows_on(link, "A")
            ra = sum(f.rate for f in fa); ba = sum(flow_burst(net, f, link) for f in fa)
            Rb = c - r - ra
            return Rb, ((ba + b + LE) / Rb if Rb > 0 else float("inf"))
        raise ValueError(cls)
    c, r, b = p.capacity, p.cdt_rate, p.cdt_burst
    LA = class_max_packet(net, link, "A")
    LB = class_max_packet(net, link, "B")
    LE = p.be_max_packet
    Lbar = max(LA, LB, LE)
    IA, SA = p.idle_slope.get("A", 0.0), p.send_slope("A")
    if cls == "A":
        LbarA = max(LB, LE)
        T = (LbarA + b + r * Lbar / c) / (c - r)                       # Eq. 1
        R = IA * (c - r) / (IA - SA)                                   # Eq. 2
    elif cls == "B":
        IB, SB = p.idle_slope.get("B", 0.0), p.send_slope("B")
        LbarA = max(LB, LE)
        # Eq. 3 with a slope envelope (lemma "Slope changes", two classes):
        # class A interference at its highest slope, and the class B credit
        # accumulated at the highest B slope but recovered at the lowest.
        IAh, IBh = p.hi("A"), p.hi("B")
        if getattr(net, "tas", None) is None:
            T = ((IBh / IB) * (LE + LA + LbarA * IAh / (c - IAh)) + b + r * Lbar / c) / (c - r)   # Eq. 3
            R = IB * (c - r) / (IB - SB)                               # Eq. 4
        else:
            # 802.1Q 8.6.8.2: the credit also grows while a class waits in the
            # implicit guard band (gate open, frame does not fit). Class A then
            # reaches a credit of (Lbar + LA) IAh / c, and the guard time costs
            # class B up to kappa IBh per unit (lemma "Slope changes").
            # Only the guard-band part (rg, bg) of the gate envelope costs
            # kappa IBh; the closed part (r0, b0) costs IB as before.
            kappa = c / (c - IAh)
            theta = LE + LA + (LbarA + LA) * IAh / (c - IAh)
            cyc, win = net.tas
            r0, b0 = c * win / cyc, c * win
            rg, bg = r - r0, b - b0
            R = IB - (IB * r0 + kappa * IBh * rg) / c
            T = (IB * b0 + kappa * IBh * bg + IBh * theta) / (c * R) if R > 0 else float("inf")
    else:
        raise ValueError(cls)
    return R, T


# --------------------------------------------------------------- per hop

def _class_totals(net: Network, link: Link, cls: str) -> Tuple[float, float]:
    fl = net.flows_on(link, cls)
    return sum(f.rate for f in fl), sum(flow_burst(net, f, link) for f in fl)


def S_bound(net: Network, f: Flow, link: Link) -> float:
    """S(f,i,j,x), Eq. 5."""
    p = net.ports[link]
    R, T = service_curve(net, link, f.cls)
    _, btot = _class_totals(net, link, f.cls)
    return T + (btot - f.psi) / R + f.psi / p.capacity + p.t_var_max + p.t_proc_max


def C_bound(net: Network, i: str, j: str, k: str, cls: str) -> float:
    """C(i,j,k,x), Eq. 7."""
    link = (i, j)
    p = net.ports[link]
    R, T = service_curve(net, link, cls)
    _, btot = _class_totals(net, link, cls)
    group = net.flows_through(i, j, k, cls)
    sup = max(f.psi / p.capacity - f.psi / R for f in group)
    return T + btot / R + p.t_var_max + sup + p.t_proc_max


def H_bound(net: Network, f: Flow, i: str, j: str, k: str) -> float:
    """H(f,i,j,k,x), Eq. 8."""
    p = net.ports[(i, j)]
    return (C_bound(net, i, j, k, f.cls) - f.min_packet / p.capacity
            - p.t_var_min - p.t_proc_min)


# --------------------------------------------------------------- certificates

@dataclass
class HopTerm:
    hop: str          # e.g. "C(sw1,sw2,sw3)" or "S(sw3,h4)"
    link: Link
    value: float
    latency_T: float  # T^x term (blocking by CDT and lower-priority frames)
    queue: float      # btot/R term (same-class queueing)
    rate_sum: float
    service_rate: float
    top_bursts: List[Tuple[str, float]]


@dataclass
class Violation:
    kind: str                 # "deadline", "stability", "cdt_overload", "backlog"
    subject: str              # flow name or link
    bound: float
    limit: float
    excess: float
    detail: Dict = field(default_factory=dict)

    def explain(self) -> str:
        if self.kind == "deadline":
            dom = self.detail["dominant_hop"]
            return (f"flow {self.subject}: worst-case delay {self.bound*1e6:.1f} us exceeds deadline "
                    f"{self.limit*1e6:.1f} us by {self.excess*1e6:.1f} us; dominant hop {dom['hop']} "
                    f"contributes {dom['value']*1e6:.1f} us (blocking {dom['latency_T']*1e6:.1f} us, "
                    f"same-class queueing {dom['queue']*1e6:.1f} us; class rate {dom['rate_sum']/1e6:.1f} "
                    f"of {dom['service_rate']/1e6:.1f} Mb/s; largest bursts {dom['top_bursts']})")
        if self.kind == "stability":
            return (f"link {self.subject}: class rate sum {self.bound/1e6:.2f} Mb/s exceeds CBS service rate "
                    f"{self.limit/1e6:.2f} Mb/s; no finite bound")
        if self.kind == "cdt_overload":
            return f"link {self.subject}: CDT rate {self.bound/1e6:.2f} Mb/s >= capacity"
        return (f"{self.kind} at {self.subject}: {self.bound:.0f} > {self.limit:.0f} bits "
                f"(excess {self.excess:.0f})")


@dataclass
class Certificate:
    accepted: bool
    flow_bounds: Dict[str, float]
    hop_terms: Dict[str, List[HopTerm]]
    violations: List[Violation]
    backlogs: Dict[Tuple[Link, str], float]
    jitter: Dict[Tuple[str, Link], float] = field(default_factory=dict)

    def slack(self, net: Network) -> Dict[str, float]:
        return {n: net.flows[n].deadline - d for n, d in self.flow_bounds.items()
                if net.flows[n].deadline is not None}


def _hop_term(net: Network, label: str, link: Link, cls: str, value: float) -> HopTerm:
    R, T = service_curve(net, link, cls)
    rs, bs = _class_totals(net, link, cls)
    bursts = sorted(((f.name, flow_burst(net, f, link)) for f in net.flows_on(link, cls)), key=lambda x: -x[1])[:3]
    return HopTerm(label, link, value, T, bs / R, rs, R, bursts)


def certify(net: Network) -> Certificate:
    """Check all certified timing/backlog constraints. Sound only under the
    model's assumptions; returns structured counterexamples on failure."""
    net._idx_key = None
    net._index()
    net._frozen = True
    try:
        if arch(net) in TFA_ARCHS:
            return _certify_tfa(net, getattr(net, "_jit_override", None))
        net._jit = None
        return _certify(net)
    finally:
        net._frozen = False


def _guard_violations(net: Network) -> List[Violation]:
    g = getattr(net, "tas_guard", None)
    if g is None:
        return []
    out = [Violation("frame", f.name, f.max_packet, g, f.max_packet - g)
           for f in net.flows.values() if f.max_packet > g]
    if arch(net) in CBS_ARCHS:
        # class A credit gained in a guard band is spent in the next window:
        # (c - IAh)(cycle - w) >= IAh L / c at ports with class B
        cyc, win = net.tas
        for link, p in net.ports.items():
            if not net.flows_on(link, "B"):
                continue
            c, IAh = p.capacity, p.hi("A")
            need, have = IAh * g / c, (c - IAh) * (cyc - win - g / c)
            if need > have:
                out.append(Violation("guard", f"{link}", need, have, need - have))
    return out


def _certify(net: Network) -> Certificate:
    violations: List[Violation] = _guard_violations(net)
    # validity conditions per link and class
    bad_links = set()
    for link, p in net.ports.items():
        if p.cdt_rate >= p.capacity:
            violations.append(Violation("cdt_overload", f"{link}", p.cdt_rate, p.capacity,
                                        p.cdt_rate - p.capacity))
            bad_links.add(link)
            continue
        if net.flows_on(link, "B") and p.hi("A") + p.hi("B") > p.capacity * (1 + 1e-12):
            violations.append(Violation("stability", f"{link}/slopes", p.hi("A") + p.hi("B"), p.capacity,
                                        p.hi("A") + p.hi("B") - p.capacity))
            bad_links.add(link)
            continue
        for cls in AVB_CLASSES:
            fl = net.flows_on(link, cls)
            if not fl:
                continue
            R, _ = service_curve(net, link, cls)
            rs = sum(f.rate for f in fl)
            if (rs >= R) if net.strict_stability else (rs > R * (1 + 1e-12)):
                violations.append(Violation("stability", f"{link}/{cls}", rs, R, rs - R,
                                            {"flows": [f.name for f in fl]}))
                bad_links.add(link)

    flow_bounds: Dict[str, float] = {}
    hop_terms: Dict[str, List[HopTerm]] = {}
    for f in net.flows.values():
        if any(l in bad_links for l in f.links()):
            flow_bounds[f.name] = float("inf")
            continue
        p = f.path
        terms: List[HopTerm] = []
        total = 0.0
        for a in range(len(p) - 2):                                   # Eq. 9
            v = C_bound(net, p[a], p[a + 1], p[a + 2], f.cls)
            terms.append(_hop_term(net, f"C({p[a]},{p[a+1]},{p[a+2]})", (p[a], p[a + 1]), f.cls, v))
            total += v
        last = (p[-2], p[-1])
        v = S_bound(net, f, last)
        terms.append(_hop_term(net, f"S({p[-2]},{p[-1]})", last, f.cls, v))
        total += v
        flow_bounds[f.name] = total
        hop_terms[f.name] = terms
        if f.deadline is not None and total > f.deadline:
            dom = max(terms, key=lambda t: t.value)
            violations.append(Violation("deadline", f.name, total, f.deadline, total - f.deadline,
                                        {"dominant_hop": dom.__dict__,
                                         "hops": [t.__dict__ for t in terms]}))

    backlogs: Dict[Tuple[Link, str], float] = {}
    for link, p in net.ports.items():
        if link in bad_links:
            continue
        for cls in AVB_CLASSES:
            fl = net.flows_on(link, cls)
            if not fl:
                continue
            R, T = service_curve(net, link, cls)
            B = sum(flow_burst(net, f, link) for f in fl) + sum(f.rate for f in fl) * T            # Eq. 12
            B += class_max_packet(net, link, cls)   # frame held during its transmission (paper, admission test)
            backlogs[(link, cls)] = B
            if p.buffer is not None and B > p.buffer:
                violations.append(Violation("backlog", f"{link}/{cls}", B, p.buffer, B - p.buffer))

    return Certificate(not violations, flow_bounds, hop_terms, violations, backlogs)


def _certify_tfa(net: Network, override=None, max_iter: int = 1000) -> Certificate:
    """Admission test without regulators (TAS+SP, TAS+CBS): total flow
    analysis. The burst of a flow at a queue grows by its rate times its
    delay bound upstream; per-hop bounds of a FIFO class queue with a
    rate-latency service curve are T + (sum of bursts)/R + theta. On cyclic
    dependencies the bounds are the least fixed point of this map, computed by
    iteration from zero; the test fails if it does not converge. `override`
    gives, per (flow, link), an upstream delay to use if larger (the maximum
    over the unions of a plan)."""
    override = override or {}
    jit: Dict[Tuple[str, Link], float] = {}
    net._jit = jit
    violations: List[Violation] = _guard_violations(net)
    bad_links = set()
    for link, p in net.ports.items():
        if p.cdt_rate >= p.capacity:
            violations.append(Violation("cdt_overload", f"{link}", p.cdt_rate, p.capacity, p.cdt_rate - p.capacity))
            bad_links.add(link)
            continue
        if arch(net) == "tas_cbs" and net.flows_on(link, "B") and p.hi("A") + p.hi("B") > p.capacity * (1 + 1e-12):
            violations.append(Violation("stability", f"{link}/slopes", p.hi("A") + p.hi("B"), p.capacity,
                                        p.hi("A") + p.hi("B") - p.capacity))
            bad_links.add(link)
            continue
        for cls in AVB_CLASSES:
            fl = net.flows_on(link, cls)
            if not fl:
                continue
            R, _ = service_curve(net, link, cls)       # R does not depend on bursts
            rs = sum(f.rate for f in fl)
            if (rs >= R) if net.strict_stability else (rs > R * (1 + 1e-12)):
                violations.append(Violation("stability", f"{link}/{cls}", rs, R, rs - R))
                bad_links.add(link)
    flows = [f for f in net.flows.values() if not any(l in bad_links for l in f.links())]
    keys = {(l, f.cls) for f in flows for l in f.links()}
    d = {k: 0.0 for k in keys}
    converged = False
    for _ in range(max_iter):
        for f in flows:
            acc = 0.0
            for l in f.links():
                jit[(f.name, l)] = max(acc, override.get((f.name, l), 0.0))
                acc += d[(l, f.cls)]
        nd = {}
        for (l, cls) in keys:
            p = net.ports[l]
            R, T = service_curve(net, l, cls)
            _, bt = _class_totals(net, l, cls)
            nd[(l, cls)] = T + bt / R + p.t_var_max + p.t_proc_max + 1e-12   # + 1 ps: see below
        diff = max((abs(nd[k] - d[k]) for k in keys), default=0.0)
        d = nd
        if diff <= 1e-15 or max(d.values(), default=0.0) > 10.0:
            converged = diff <= 1e-15
            break
    if converged:
        # Soundness of a floating-point limit: the iteration runs the map plus
        # 1 ps per port, so its limit d satisfies FF(d) <= d for the map FF
        # itself, which is checked below. Then the least fixed point of FF lies
        # below d (Tarski), and a finite fixed point is a valid bound for a
        # network that starts empty (Thomas, Le Boudec, Mifdaoui, RTSS 2019,
        # Theorem 2).
        for f in flows:
            acc = 0.0
            for l in f.links():
                jit[(f.name, l)] = max(acc, override.get((f.name, l), 0.0))
                acc += d[(l, f.cls)]
        for (l, cls) in keys:
            p = net.ports[l]
            R, T = service_curve(net, l, cls)
            _, bt = _class_totals(net, l, cls)
            converged &= T + bt / R + p.t_var_max + p.t_proc_max <= d[(l, cls)]
    if not converged:
        for f in flows:
            violations.append(Violation("stability", f"{f.name}/fixed-point", float("inf"), 0.0, float("inf")))
        flows = []
    for f in flows:                                           # final jitter from the fixed point
        acc = 0.0
        for l in f.links():
            jit[(f.name, l)] = max(acc, override.get((f.name, l), 0.0))
            acc += d[(l, f.cls)]
    flow_bounds: Dict[str, float] = {}
    hop_terms: Dict[str, List[HopTerm]] = {}
    for f in net.flows.values():
        if f not in flows:
            flow_bounds[f.name] = float("inf")
            continue
        terms = [_hop_term(net, f"S({l[0]},{l[1]})", l, f.cls, d[(l, f.cls)]) for l in f.links()]
        total = sum(t.value for t in terms)
        flow_bounds[f.name] = total
        hop_terms[f.name] = terms
        if f.deadline is not None and total > f.deadline:
            dom = max(terms, key=lambda t: t.value)
            violations.append(Violation("deadline", f.name, total, f.deadline, total - f.deadline,
                                        {"dominant_hop": dom.__dict__, "hops": [t.__dict__ for t in terms]}))
    backlogs: Dict[Tuple[Link, str], float] = {}
    for link, p in net.ports.items():
        if link in bad_links:
            continue
        for cls in AVB_CLASSES:
            fl = [f for f in net.flows_on(link, cls) if f in flows]
            if not fl:
                continue
            R, T = service_curve(net, link, cls)
            B = sum(flow_burst(net, f, link) for f in fl) + sum(f.rate for f in fl) * T
            B += class_max_packet(net, link, cls)   # frame held during its transmission
            backlogs[(link, cls)] = B
            if p.buffer is not None and B > p.buffer:
                violations.append(Violation("backlog", f"{link}/{cls}", B, p.buffer, B - p.buffer))
    own = {}
    for f in flows:                                           # upstream delays of this state alone
        acc = 0.0
        for l in f.links():
            own[(f.name, l)] = acc
            acc += d[(l, f.cls)]
    return Certificate(not violations, flow_bounds, hop_terms, violations, backlogs, own)


def _floor_first(certs, unions, hop_floor):
    """Corollary "Successive plans": the per-hop bounds of the initial state
    are at least those of the same state in the earlier plan (hop_floor,
    keyed by (flow, link)); end-to-end bounds and deadlines follow."""
    if not hop_floor or not certs:
        return
    c, net = certs[0], unions[0]
    for name, terms in c.hop_terms.items():
        for t in terms:
            v = hop_floor.get((name, t.link))
            if v is not None and v > t.value:
                t.value = v
        tot = sum(t.value for t in terms)
        c.flow_bounds[name] = tot
        dl = net.flows[name].deadline
        if dl is not None and tot > dl:
            c.accepted = False


def final_hop_bounds(certs):
    """Per-hop bounds (flow, link) -> value of the last union of a plan, the
    floor of the next plan (corollary "Successive plans")."""
    return {(name, t.link): t.value for name, terms in certs[-1].hop_terms.items() for t in terms}


def _plan_certs(unions, radius=None, hop_floor=None):
    """Certificates of the unions of a plan (in time order) without
    regulators. A packet meets, at every hop, the per-hop bounds of the union
    assigned to its sending time, and every packet that can delay a packet
    bounded with union k was sent under union k-1, k or k+1 (lemma "Regime
    separation", window of sigma). The upstream delay of a flow at a port, in
    union k, is therefore the sum over its earlier hops of the largest per-hop
    bound over unions k-radius .. k+radius (radius None: all unions). A joint
    fixed point over the plan, iterated from zero. The unions must be the
    step unions of the executed sequence in time order (initial state first);
    radius 1 needs steps at least the separation time apart, radius None
    (all unions) holds for any spacing."""
    if not unions or arch(unions[0]) not in TFA_ARCHS:
        certs = [certify(u) for u in unions]
        _floor_first(certs, unions, hop_floor)
        return certs
    K = len(unions)
    over = [dict() for _ in range(K)]
    certs = []
    for _ in range(200):
        certs = []
        for u, o in zip(unions, over):
            u._jit_override = o
            certs.append(certify(u))
        _floor_first(certs, unions, hop_floor)
        if not all(c.accepted for c in certs):
            return certs
        hop = []
        for c in certs:
            h = {}
            for name, terms in c.hop_terms.items():
                for t in terms:
                    h[(name, t.link)] = t.value
            hop.append(h)
        new = []
        for k, u in enumerate(unions):
            lo, hi = (0, K) if radius is None else (max(0, k - radius), min(K, k + radius + 1))
            o = {}
            for f in u.flows.values():
                acc = 0.0
                for l in f.links():
                    o[(f.name, l)] = acc
                    acc += max(hop[j].get((f.name, l), 0.0) for j in range(lo, hi))
            new.append(o)
        if all(abs(new[k].get(x, 0.0) - over[k].get(x, 0.0)) <= 1e-15
               for k in range(K) for x in set(new[k]) | set(over[k])):
            # Certify the limit: raise the upstream delays by a margin (1 ps per
            # hop and a relative 1e-9) and check that the bounds they produce
            # need no larger upstream delays, i.e. G(o) <= o for the monotone
            # map G of the plan. Each certify() is itself certified (F(d) <= d).
            # Then o dominates the least fixed point (Tarski), and the bounds
            # computed with o are valid plan bounds.
            # The iteration may stop below the least fixed point when it
            # converges slowly, so the margin grows until the check passes
            # (at most a relative 1e-3, i.e. bounds 0.1% above the limit).
            for rel in (1e-9, 1e-7, 1e-5, 1e-3):
                oc = [{x: v * (1 + rel) + 1e-12 for x, v in o.items()} for o in new]
                certs = []
                for u, o in zip(unions, oc):
                    u._jit_override = o
                    certs.append(certify(u))
                _floor_first(certs, unions, hop_floor)
                ok = all(c.accepted for c in certs)
                if ok:
                    hop = [{(name, t.link): t.value for name, terms in c.hop_terms.items() for t in terms} for c in certs]
                    for k, u in enumerate(unions):
                        lo, hi = (0, K) if radius is None else (max(0, k - radius), min(K, k + radius + 1))
                        for f in u.flows.values():
                            acc = 0.0
                            for l in f.links():
                                if acc > oc[k].get((f.name, l), 0.0):
                                    ok = False
                                acc += max(hop[j].get((f.name, l), 0.0) for j in range(lo, hi))
                if ok:
                    break
            if not ok:
                for c in certs:
                    c.accepted = False
            return certs
        over = new
    for c in certs:
        c.accepted = False
    return certs


def plan_certs(unions, radius=None, hop_floor=None):
    """See _plan_certs. Clears the upstream-delay override on exit, so that a
    later certify() of these networks, or of copies, analyses them alone; the
    per-union upstream delays of the last pass stay in net._jit (used by the
    busy-period bounds of transition._busy_periods)."""
    try:
        return _plan_certs(unions, radius, hop_floor)
    finally:
        for u in unions:
            u._jit_override = None


def ir_backlog(net: Network, i: str, j: str, k: str, cls: str) -> float:
    """Interleaved-regulator backlog at node j for link (j,k), Eq. 11."""
    link = (i, j)
    p = net.ports[link]
    R, T = service_curve(net, link, cls)
    group = net.flows_through(i, j, k, cls)
    names = {f.name for f in group}
    others = [f for f in net.flows_on(link, cls) if f.name not in names]
    rs, bs = sum(f.rate for f in group), sum(f.burst for f in group)
    bw = sum(f.burst for f in others)
    D = max(H_bound(net, f, i, j, k) for f in group)
    return min(p.capacity * D + max(f.max_packet for f in group),
               rs * D + bs + rs * (T + bw / R))
