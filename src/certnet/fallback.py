"""Precomputed certified fallback configurations (contribution C4).

For each failure in the fault hypothesis (here: any single physical link),
compute offline a configuration that (i) avoids the failed link, (ii) is
certified, and (iii) keeps every unaffected flow on its path and greedily
re-places affected flows (see compute_fallback).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Tuple

import networkx as nx

from .model import Network
from .nc_tsn import Certificate, certify as _certify

Edge = FrozenSet[str]


@dataclass
class Fallback:
    failed: Edge
    paths: Dict[str, List[str]]
    shed: List[str]
    certificate: Certificate
    affected: List[str] = field(default_factory=list)


def apply_failure(net: Network, edge: Tuple[str, str]) -> Network:
    n = net.copy()
    u, v = edge
    n.ports.pop((u, v), None)
    n.ports.pop((v, u), None)
    return n


def _frame_floor(net: Network):
    return {link: {cls: max((f.max_packet for f in net.flows_on(link, cls)), default=0.0) for cls in ("A", "B")}
            for link in net.ports}


def compute_fallback(net: Network, G: nx.Graph, edge: Tuple[str, str], k_paths: int = 3) -> Fallback:
    """Greedy certified fallback. Start from the pre-failure configuration with
    every affected flow removed: unaffected flows keep their paths, and since
    removing flows never increases a bound, this state is certified. Then
    re-add affected flows in decreasing priority (larger rate first on ties),
    each on the first of its k shortest surviving paths that keeps the state
    certified; flows that fit nowhere are shed."""
    u, v = edge
    H = G.copy()
    H.remove_edge(u, v)
    n = apply_failure(net, edge)
    dead = {(u, v), (v, u)}
    affected = [f.name for f in net.flows.values() if dead & set(f.links())]
    specs = {name: n.flows.pop(name) for name in affected}
    # frame sizes of each class are taken over the pre-failure state too, as the
    # recovery plan has unions X and Y (lemma "CBS locality")
    prior = _frame_floor(net)

    def certify(m):
        m2 = m.copy()
        for link, p in m2.ports.items():
            fl = dict(prior.get(link, {}))
            for cls in ("A", "B"):
                fl[cls] = max(fl.get(cls, 0.0), max((f.max_packet for f in m2.flows_on(link, cls)), default=0.0))
            p.frame_floor = fl
        c = _certify(m2)
        if c.accepted and getattr(net, "arch", "cbs_ats") in ("tas_sp", "tas_cbs"):
            # without regulators the recovery plan (unions X and Y) is admitted
            # jointly: upstream delays are the largest per-hop bounds over both
            from .nc_tsn import plan_certs
            x = net.copy()
            for link, p in x.ports.items():
                p.frame_floor = dict(m2.ports[link].frame_floor) if link in m2.ports else dict(prior.get(link, {}))
            cx, cy = plan_certs([x, m2])
            if not (cx.accepted and cy.accepted):
                c.accepted = False
            else:
                c = cy
        return c
    cert = certify(n)
    if not cert.accepted:  # cannot happen if `net` was certified; keep the guard explicit
        raise RuntimeError("pre-failure configuration minus affected flows is not certified")
    shed: List[str] = []
    for name in sorted(affected, key=lambda x: (-specs[x].priority, -specs[x].rate)):
        f = specs[name]
        try:
            cands = list(itertools.islice(nx.shortest_simple_paths(H, f.path[0], f.path[-1]), k_paths))
        except nx.NetworkXNoPath:
            cands = []
        placed = False
        for p in cands:
            f.path = list(p)
            n.flows[name] = f
            c = certify(n)
            if c.accepted:
                cert, placed = c, True
                break
            del n.flows[name]
        if not placed:
            shed.append(name)
    return Fallback(frozenset(edge), {k: list(f.path) for k, f in n.flows.items()},
                    shed, cert, affected)


def fallback_table(net: Network, G: nx.Graph) -> Dict[Edge, Fallback]:
    return {frozenset(e): compute_fallback(net, G, e) for e in G.edges()}
