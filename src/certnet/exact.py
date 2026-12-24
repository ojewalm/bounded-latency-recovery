"""Exact optimum for small repair instances.

Space Omega: every shed flow is either left out or admitted on one of its k
shortest surviving paths; the class-A idle slope of any port may be raised to a level in LEVELS (capped at I_max = max(LEVELS));
admitted flows keep their paths. Value = sum of priorities of admitted flows.

Two facts make exhaustive search cheap:
- Lemma M: certification is closed under removing flows, so the family of
  certifiable assignments is downward closed (prune supersets of failures).
- Slope monotonicity: for class A, T^A does not depend on the idle slope and
  R^A = I_A (c - r) / c increases with it ([34, Eq. 1-2]), so every bound is
  nonincreasing in I_A (checked empirically by `check_slope_monotone`).
  Hence, without a cap on the number of raised ports, the optimum raises
  every candidate port to I_max; with a cap of m ports, it raises some m of
  them to I_max.
"""
from __future__ import annotations

import copy
import ast, itertools
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .model import Flow, Network
from .nc_tsn import certify
from .scoped import LEVELS, PathCache, _set_level, value

Assign = Tuple[Tuple[str, int], ...]   # ((flow, path index), ...)


def check_slope_monotone(net: Network, ports: Sequence, rng, trials: int = 20) -> bool:
    """Raise random ports one level at a time; every per-flow bound must not increase."""
    base = certify(net).flow_bounds
    for _ in range(trials):
        n = net.copy()
        for p in rng.sample(list(ports), min(3, len(ports))):
            _set_level(n, p, max(LEVELS))
        nb = certify(n).flow_bounds
        if any(nb[f] > base[f] + 1e-12 for f in base):
            return False
    return True


@dataclass
class ExactResult:
    gain: int
    assignment: Assign
    raised: Tuple
    calls: int
    wall_s: float
    complete: bool


def _build(state: Network, catalogue, paths: PathCache, assign: Assign, raised) -> Network:
    n = state.copy()
    for s, i in assign:
        f = catalogue[s]
        g = copy.copy(f); g.path = list(paths(f.path[0], f.path[-1])[i]); n.flows[s] = g
    for p in raised:
        _set_level(n, p, max(LEVELS))
    return n


def _class_of(v, n: Network) -> str:
    if v.kind == "deadline":
        return n.flows[v.subject].cls
    if v.kind == "stability":
        return v.subject.rsplit("/", 1)[1]
    return "?"


def relaxed_ok(state: Network, catalogue, paths: PathCache, assign: Assign, cports) -> bool:
    """Relaxation for superset pruning: True unless the assignment fails for
    every choice of raised ports. Class A bounds only improve when class A
    slopes rise (lemma slope), so they are tested with every port at I_max;
    class B bounds only worsen (class A interference), so they are tested at
    the current slopes. With class A alone this is the all-ports-at-I_max test."""
    hi_net = _build(state, catalogue, paths, assign, cports)
    hi = certify(hi_net)
    if not any(f.cls == "B" for f in hi_net.flows.values()):
        return hi.accepted
    lo_net = _build(state, catalogue, paths, assign, ())
    if any(_class_of(v, lo_net) == "B" for v in certify(lo_net).violations):
        return False
    return not any(_class_of(v, hi_net) in ("A", "?") for v in hi.violations)


def candidate_ports(state: Network, shed: List[str] = (), catalogue=None, paths=None) -> List:
    """Every port whose class-A idle slope is below I_max. Raising a port that
    no shed flow crosses can still help: it gives slack to an admitted flow
    whose bound is the binding constraint."""
    return sorted(x for x in state.ports
                  if state.ports[x].idle_slope["A"] / state.ports[x].capacity < max(LEVELS) - 1e-9)


def exact_optimum(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
                  max_raised: Optional[int] = None, time_limit_s: float = 600.0) -> ExactResult:
    """max_raised=None: no cap (all candidate ports at I_max). Otherwise at
    most max_raised ports raised. Enumerates assignments by decreasing value
    and returns the first certifiable one (optimal in Omega)."""
    t0 = time.perf_counter()
    cports = candidate_ports(state, shed, catalogue, paths)
    opts = {s: list(range(len(paths(catalogue[s].path[0], catalogue[s].path[-1])))) for s in shed}
    calls = 0
    infeasible_all: List[Set] = []        # assignments infeasible even with every port raised

    def feasible(assign: Assign) -> Tuple[bool, Tuple]:
        nonlocal calls
        aset = set(assign)
        if any(bad <= aset for bad in infeasible_all):
            return False, ()
        calls += 1
        if not certify(_build(state, catalogue, paths, assign, cports)).accepted:
            infeasible_all.append(aset)
            return False, ()
        if max_raised is None or len(cports) <= max_raised:
            return True, tuple(cports)
        # ports that matter: those on the new paths and on paths of flows sharing them
        newp = set()
        for s, i in assign:
            p = paths(catalogue[s].path[0], catalogue[s].path[-1])[i]
            newp.update(zip(p[:-1], p[1:]))
        rel = [p for p in cports if p in newp] or cports
        rel_all = [p for p in cports]
        for pool in (rel, rel_all):
            for U in itertools.combinations(pool, min(max_raised, len(pool))):
                calls += 1
                if certify(_build(state, catalogue, paths, assign, U)).accepted:
                    return True, U
                if time.perf_counter() - t0 > time_limit_s:
                    return False, ()
        return False, ()

    # enumerate subsets of shed flows by decreasing priority sum, then path choices
    subsets = []
    for r in range(len(shed), -1, -1):
        for sub in itertools.combinations(shed, r):
            subsets.append((sum(catalogue[s].priority for s in sub), sub))
    subsets.sort(key=lambda x: -x[0])
    for v, sub in subsets:
        for choice in itertools.product(*[opts[s] for s in sub]):
            assign = tuple(zip(sub, choice))
            ok, U = feasible(assign)
            if ok:
                return ExactResult(v, assign, U, calls, time.perf_counter() - t0, True)
            if time.perf_counter() - t0 > time_limit_s:
                return ExactResult(-1, (), (), calls, time.perf_counter() - t0, False)
    return ExactResult(0, (), (), calls, time.perf_counter() - t0, True)


def _ceg_raise(n: Network, max_ports: int, budget: int) -> Tuple[bool, int, Set]:
    """Counterexample-guided raises on n (in place): raise the dominant link of
    every deadline violation one level, touching at most max_ports distinct ports."""
    from .scoped import _next_level
    raised: Set = set()
    calls = 0
    while calls < budget:
        cert = certify(n); calls += 1
        if cert.accepted:
            return True, calls, raised
        targets = []
        for v in cert.violations:
            if v.kind != "deadline":
                return False, calls, raised
            l = tuple(v.detail["dominant_hop"]["link"])
            if _next_level(n, l) is not None and l not in targets:
                targets.append(l)
        if not targets or len(raised | set(targets)) > max_ports:
            return False, calls, raised
        for l in targets:
            _set_level(n, l, _next_level(n, l))
        raised |= set(targets)
    return False, calls, raised


def bnb_repair(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
               max_raised: int = 4, time_limit_s: float = 30.0) -> ExactResult:
    """Assignments by decreasing value (as exact_optimum), pruned by Lemma M
    with the all-ports-at-I_max relaxation; feasibility of a surviving
    assignment is tested by counterexample-guided raises within the cap.
    Sound (every returned state is certified and respects the cap), not
    guaranteed optimal under the cap. Stops at the time limit with the best
    found so far (assignments are visited best-first, so that is the first)."""
    t0 = time.perf_counter()
    cports = candidate_ports(state)
    opts = {s: list(range(len(paths(catalogue[s].path[0], catalogue[s].path[-1])))) for s in shed}
    calls = 0
    bad: List[Set] = []
    subsets = []
    for r in range(len(shed), -1, -1):
        for sub in itertools.combinations(shed, r):
            subsets.append((sum(catalogue[s].priority for s in sub), sub))
    subsets.sort(key=lambda x: -x[0])
    for v, sub in subsets:
        for choice in itertools.product(*[opts[s] for s in sub]):
            if time.perf_counter() - t0 > time_limit_s:
                return ExactResult(0, (), (), calls, time.perf_counter() - t0, False)
            assign = tuple(zip(sub, choice))
            aset = set(assign)
            if any(b <= aset for b in bad):
                continue
            calls += 1
            if not certify(_build(state, catalogue, paths, assign, cports)).accepted:
                bad.append(aset)
                continue
            n = _build(state, catalogue, paths, assign, ())
            ok, c, raised = _ceg_raise(n, max_raised, 50)
            calls += c
            if ok:
                return ExactResult(v, assign, tuple(sorted(raised)), calls, time.perf_counter() - t0, True)
    return ExactResult(0, (), (), calls, time.perf_counter() - t0, True)


def _violation_ports(n: Network, cert) -> Optional[List[Set]]:
    """For each violation, the set of ports whose raise could fix it: the ports
    on the violating flow's path (deadline) or the port itself (stability or
    backlog). Returns None if some violation cannot be fixed by raises."""
    sets = []
    for v in cert.violations:
        if _class_of(v, n) == "B":
            return None    # raising class A slopes only worsens class B
        if v.kind == "deadline":
            f = n.flows[v.subject]
            ps = {l for l in zip(f.path[:-1], f.path[1:]) if l in n.ports}
        elif v.kind == "stability":
            ps = {tuple(ast.literal_eval(v.subject.rsplit("/", 1)[0]))}
        else:  # backlog and CDT overload do not depend on the class A idle slope
            return None
        ps = {p for p in ps if n.ports[p].idle_slope["A"] / n.ports[p].capacity < max(LEVELS) - 1e-9}
        if not ps:
            return None
        sets.append(ps)
    return sets


def exact_capped(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
                 max_raised: int = 4, time_limit_s: float = 120.0, lower_bound: int = 0) -> ExactResult:
    """Exact optimum in Omega with at most max_raised raised ports.
    A flow's bound depends only on the ports of its own path (regulators remove
    upstream burstiness), and bounds are nonincreasing in the idle slope
    (Lemma slope), so: (1) raised ports go to I_max; (2) only ports on paths of
    flows violating without raises need raising; (3) the raised set must hit
    every violation's port set. Assignments are visited by decreasing value."""
    t0 = time.perf_counter()
    cports = candidate_ports(state)
    opts = {s: list(range(len(paths(catalogue[s].path[0], catalogue[s].path[-1])))) for s in shed}
    calls = 0
    bad: List[Set] = []
    subsets = []
    for r in range(len(shed), -1, -1):
        for sub in itertools.combinations(shed, r):
            subsets.append((sum(catalogue[s].priority for s in sub), sub))
    subsets.sort(key=lambda x: -x[0])
    for v, sub in subsets:
        if lower_bound > 0 and v <= lower_bound:
            # Nothing left can beat the incumbent: it is optimal (empty assignment).
            return ExactResult(lower_bound, (), (), calls, time.perf_counter() - t0, True)
        for choice in itertools.product(*[opts[s] for s in sub]):
            if time.perf_counter() - t0 > time_limit_s:
                return ExactResult(-1, (), (), calls, time.perf_counter() - t0, False)
            assign = tuple(zip(sub, choice))
            aset = set(assign)
            if any(b <= aset for b in bad):
                continue
            calls += 1
            if not relaxed_ok(state, catalogue, paths, assign, cports):
                bad.append(aset)
                continue
            n0 = _build(state, catalogue, paths, assign, ())
            c0 = certify(n0); calls += 1
            if c0.accepted:
                return ExactResult(v, assign, (), calls, time.perf_counter() - t0, True)
            vs = _violation_ports(n0, c0)
            if vs is None:
                continue
            # Flows crossing a link that fails the stability test get no
            # deadline verdict, so their path ports must also be candidates.
            bad_links = {tuple(ast.literal_eval(v.subject.rsplit("/", 1)[0])) for v in c0.violations if v.kind == "stability"}
            extra = {l for f in n0.flows.values() if set(f.links()) & bad_links for l in f.links()
                     if l in n0.ports and n0.ports[l].idle_slope["A"] / n0.ports[l].capacity < max(LEVELS) - 1e-9}
            pool = sorted(set().union(*vs) | extra)
            found = None
            for size in range(1, max_raised + 1):
                for U in itertools.combinations(pool, size):
                    Us = set(U)
                    if not all(Us & s for s in vs):
                        continue
                    calls += 1
                    if certify(_build(state, catalogue, paths, assign, U)).accepted:
                        found = U
                        break
                    if time.perf_counter() - t0 > time_limit_s:
                        return ExactResult(-1, (), (), calls, time.perf_counter() - t0, False)
                if found:
                    break
            if found:
                return ExactResult(v, assign, tuple(found), calls, time.perf_counter() - t0, True)
    return ExactResult(0, (), (), calls, time.perf_counter() - t0, True)
