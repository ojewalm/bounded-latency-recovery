"""Repair engine: fallback, then greedy, then exact capped search seeded with
the greedy value. Every state it returns has been certified."""
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from .exact import _build, exact_capped
from .intent import constrained_repair
from .model import Flow, Network
from .nc_tsn import certify
from .scoped import PathCache


@dataclass
class EngineResult:
    state: Network
    value: int            # priority re-admitted over the fallback
    source: str           # "fallback", "greedy" or "exact"
    optimal: bool         # proven optimal within the change budget
    greedy_value: int
    greedy_s: float
    exact_s: float
    exact_complete: bool


def readmitted_value(state: Network, shed: List[str], catalogue: Dict[str, Flow]) -> int:
    return sum(catalogue[s].priority for s in shed if s in state.flows)


def greedy_capped(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache, max_raised: int):
    """Greedy with the same action space as exact_capped: re-admit and raise
    at most max_raised ports, never drop an active flow."""
    names = list(state.flows) + list(catalogue)
    r = constrained_repair(state, list(shed), catalogue, paths,
                           {"max_raised_ports": max_raised, "protect_apps": ["*"]}, {}, {n: "*" for n in names})
    return r.state


def _joint_ok(state: Network, result: Network) -> bool:
    """Without regulators, a repair is kept only if the states before and
    after it pass the admission test jointly (plan bounds); the controller
    still checks every union of the plan before execution."""
    if getattr(state, "arch", "cbs_ats") not in ("tas_sp", "tas_cbs") or result is state:
        return True
    from .nc_tsn import plan_certs
    return all(c.accepted for c in plan_certs([state.copy(), result.copy()]))


def repair(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
           max_raised: int = 4, deadline_s: float = 30.0) -> EngineResult:
    t0 = time.perf_counter()
    g = greedy_capped(state, shed, catalogue, paths, max_raised)
    gv = readmitted_value(g, shed, catalogue)
    if gv > 0 and not _joint_ok(state, g):
        g, gv = state, 0
    tg = time.perf_counter() - t0
    best, src = (g, "greedy") if gv > 0 else (state, "fallback")
    left = deadline_s - tg
    if left <= 0:
        return EngineResult(best, gv, src, False, gv, tg, 0.0, False)
    ex = exact_capped(state, list(shed), catalogue, paths, max_raised=max_raised, time_limit_s=left, lower_bound=gv)
    te = time.perf_counter() - t0 - tg
    if not ex.complete:
        return EngineResult(best, gv, src, False, gv, tg, te, False)
    if ex.assignment:
        n = _build(state, catalogue, paths, ex.assignment, ex.raised)
        assert certify(n).accepted
        if not _joint_ok(state, n):
            return EngineResult(best, gv, src, False, gv, tg, te, True)
        return EngineResult(n, ex.gain, "exact", True, gv, tg, te, True)
    return EngineResult(best, gv, src, True, gv, tg, te, True)
