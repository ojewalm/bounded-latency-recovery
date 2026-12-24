"""Scoped certified search (hybrid role 1: the LLM chooses the scope).

Knobs: (i) path of a flow among its k shortest surviving paths, (ii) drop an
admitted flow, (iii) class-A idle slope of a port among discrete levels
(bounded by I_max, e.g. 75% of capacity). A Scope restricts which flows and
ports the search may touch; shed flows are always candidates for admission.

Search: hill climbing with compound moves (admit one shed flow + at most one
change on a scoped flow or port), first improvement, under a budget of
certifier calls. Value = sum of priorities of admitted flows; among equal
value, fewer idle-slope increases is preferred (not optimised, reported).
"""
from __future__ import annotations

import copy
import itertools
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

import networkx as nx

from .model import Flow, Network
from .nc_tsn import Certificate, certify

LEVELS = (0.5, 0.6, 0.7, 0.75)


@dataclass
class Scope:
    flows: Set[str]
    ports: Set[Tuple[str, str]]
    source: str = ""

    def size(self) -> int:
        return len(self.flows) + len(self.ports)


def value(net: Network) -> int:
    return sum(f.priority for f in net.flows.values())


class PathCache:
    def __init__(self, G: nx.Graph, failed, k: int = 3):
        self.H = G.copy()
        if failed is not None and self.H.has_edge(*failed):
            self.H.remove_edge(*failed)
        self.k = k
        self.cache: Dict[Tuple[str, str], List[List[str]]] = {}

    def __call__(self, a: str, b: str) -> List[List[str]]:
        if (a, b) not in self.cache:
            try:
                self.cache[(a, b)] = [list(p) for p in itertools.islice(nx.shortest_simple_paths(self.H, a, b), self.k)]
            except nx.NetworkXNoPath:
                self.cache[(a, b)] = []
        return self.cache[(a, b)]


def _next_level(net: Network, port) -> Optional[float]:
    p = net.ports[port]
    cur = p.idle_slope["A"] / p.capacity
    for lv in LEVELS:
        if lv > cur + 1e-9:
            return lv
    return None


def _set_level(net: Network, port, lv: float) -> None:
    p = net.ports[port]
    p.idle_slope = {**p.idle_slope, "A": lv * p.capacity}


def trial_counterexamples(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache):
    """For each shed flow, certify the state with that flow on its shortest
    path; return {flow: certificate} (used by the heuristic scope and as LLM input)."""
    out = {}
    for name in shed:
        f = catalogue[name]
        ps = paths(f.path[0], f.path[-1])
        if not ps:
            continue
        n = state.copy()
        g = copy.copy(f)
        g.path = ps[0]
        n.flows[name] = g
        out[name] = (ps[0], certify(n))
    return out


@dataclass
class SearchResult:
    state: Network
    gain: int
    calls: int
    wall_s: float
    slope_changes: int
    log: List[str] = field(default_factory=list)


def scoped_search(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
                  scope: Scope, budget: int) -> SearchResult:
    t0 = time.perf_counter()
    base_v = value(state)
    cur = state
    calls = 0
    log: List[str] = []
    pending = sorted(shed, key=lambda x: (-catalogue[x].priority, -catalogue[x].rate))
    improved = True
    while improved and calls < budget:
        improved = False
        for s in list(pending):
            f = catalogue[s]
            cands = paths(f.path[0], f.path[-1])
            scoped_flows = [x for x in sorted(scope.flows) if x in cur.flows]
            # move list: (description, mutate(net))
            moves = []
            for i, p in enumerate(cands):
                moves.append((f"admit {s}@{i}", [("admit", s, p)]))
            for i, p in enumerate(cands):
                for port in sorted(scope.ports):
                    if port in cur.ports and _next_level(cur, port) is not None:
                        moves.append((f"admit {s}@{i} + slope {port}", [("admit", s, p), ("slope", port, None)]))
                for x in scoped_flows:
                    g = cur.flows[x]
                    for j, q in enumerate(paths(g.path[0], g.path[-1])):
                        if q != g.path:
                            moves.append((f"admit {s}@{i} + move {x}@{j}", [("admit", s, p), ("move", x, q)]))
                    if g.priority < f.priority:
                        moves.append((f"admit {s}@{i} + drop {x}", [("admit", s, p), ("drop", x, None)]))
            for desc, ops in moves:
                if calls >= budget:
                    break
                n = cur.copy()
                for op, a, b in ops:
                    if op == "admit":
                        g = copy.copy(catalogue[a]); g.path = list(b); n.flows[a] = g
                    elif op == "move":
                        n.flows[a].path = list(b)
                    elif op == "drop":
                        del n.flows[a]
                    elif op == "slope":
                        _set_level(n, a, _next_level(n, a))
                calls += 1
                if value(n) > value(cur) and certify(n).accepted:
                    cur = n
                    pending.remove(s)
                    log.append(desc)
                    improved = True
                    break
            if calls >= budget:
                break
    slope_changes = sum(1 for k, p in cur.ports.items()
                        if abs(p.idle_slope.get("A", 0) - state.ports[k].idle_slope.get("A", 0)) > 1e-6)
    return SearchResult(cur, value(cur) - base_v, calls, time.perf_counter() - t0, slope_changes, log)


# ----------------------------------------------------------------- scope selectors

def full_scope(state: Network) -> Scope:
    sw = {l for l in state.ports if not (l[0].startswith("h") or l[1].startswith("h"))}
    return Scope(set(state.flows), set(state.ports), "full")


def counterexample_scope(state: Network, trials, max_flows: int = 12, max_ports: int = 6) -> Scope:
    """Non-LLM heuristic: bottleneck links named by the trial counterexamples;
    scope = those ports + the admitted flows crossing them (largest burst first)."""
    link_score: Dict[Tuple[str, str], float] = {}
    for name, (_, cert) in trials.items():
        for v in cert.violations:
            if v.kind == "deadline":
                l = tuple(v.detail["dominant_hop"]["link"])
                link_score[l] = link_score.get(l, 0.0) + v.excess
            elif v.kind == "stability":
                l = tuple(v.subject) if isinstance(v.subject, (tuple, list)) else None
                if l:
                    link_score[l] = link_score.get(l, 0.0) + 1.0
    ports = [l for l, _ in sorted(link_score.items(), key=lambda kv: -kv[1])][:max_ports]
    fl: Dict[str, float] = {}
    for l in ports:
        for f in state.flows_on(l, "A"):
            fl[f.name] = max(fl.get(f.name, 0.0), f.burst)
    flows = [n for n, _ in sorted(fl.items(), key=lambda kv: -kv[1])][:max_flows]
    return Scope(set(flows), set(ports), "counterexample")


def random_scope(state: Network, n_flows: int, n_ports: int, rng) -> Scope:
    fl = rng.sample(sorted(state.flows), min(n_flows, len(state.flows)))
    sw = sorted(l for l in state.ports if not (l[0].startswith("h") and l[1].startswith("h")))
    return Scope(set(fl), set(rng.sample(sw, min(n_ports, len(sw)))), "random")


def ceg_repair(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
               allowed_ports: Optional[Set[Tuple[str, str]]] = None, max_raises: int = 8,
               budget: int = 2000) -> SearchResult:
    """Counterexample-guided repair without an LLM: for each shed flow
    (priority desc) and each candidate path, admit it, then repeatedly raise the
    idle slope of the dominant link of every deadline violation (one level per
    round, only ports in allowed_ports if given) until certified, at most
    max_raises raises; keep the first certified result."""
    t0 = time.perf_counter()
    base_v = value(state)
    cur, calls, log = state, 0, []
    for s in sorted(shed, key=lambda x: (-catalogue[x].priority, -catalogue[x].rate)):
        f = catalogue[s]
        for i, p in enumerate(paths(f.path[0], f.path[-1])):
            n = cur.copy()
            g = copy.copy(f); g.path = list(p); n.flows[s] = g
            raises = 0
            while calls < budget:
                cert = certify(n); calls += 1
                if cert.accepted:
                    break
                targets = []
                for v in cert.violations:
                    if v.kind != "deadline":
                        targets = None
                        break
                    l = tuple(v.detail["dominant_hop"]["link"])
                    if (allowed_ports is None or l in allowed_ports) and _next_level(n, l) is not None and l not in targets:
                        targets.append(l)
                if not targets or raises + len(targets) > max_raises:
                    break
                for l in targets:
                    _set_level(n, l, _next_level(n, l))
                raises += len(targets)
            if cert.accepted:
                cur = n
                log.append(f"admit {s}@{i} with {raises} raises")
                break
        if calls >= budget:
            break
    slope_changes = sum(1 for k, p in cur.ports.items()
                        if abs(p.idle_slope.get("A", 0) - state.ports[k].idle_slope.get("A", 0)) > 1e-6)
    return SearchResult(cur, value(cur) - base_v, calls, time.perf_counter() - t0, slope_changes, log)
