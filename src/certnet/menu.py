"""Menu-based action interface (v2) and a non-LLM search baseline.

The proposer chooses, for a set of movable flows, one of k precomputed
candidate paths or "drop". Proposals are well-formed by construction except
for unknown flow names / path ids, which are reported. Certification is
unchanged: the proposer still cannot cause an uncertified state (P4).
"""
from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx

from .model import Flow, Network
from .nc_tsn import Certificate, certify


@dataclass
class Menu:
    failed: Tuple[str, str]
    shed: List[str]
    movable: List[str]
    paths: Dict[str, List[List[str]]]
    current: Dict[str, Optional[int]]   # admitted flow -> current path id (None if not in menu)
    specs: Dict[str, Flow]


def build_menu(state: Network, G: nx.Graph, failed, shed: List[str], catalogue: Dict[str, Flow],
               k: int = 3, max_victims: int = 12) -> Menu:
    H = G.copy()
    if failed is not None and H.has_edge(*failed):
        H.remove_edge(*failed)

    def kpaths(f):
        try:
            return [list(p) for p in itertools.islice(nx.shortest_simple_paths(H, f.path[0], f.path[-1]), k)]
        except nx.NetworkXNoPath:
            return []

    paths, specs = {}, {}
    links = set()
    for name in shed:
        f = catalogue[name]
        specs[name] = f
        paths[name] = kpaths(f)
        for p in paths[name]:
            links |= set(zip(p[:-1], p[1:]))
    # admitted flows sharing a link with any candidate path of a shed flow, highest overlap first
    overlap = []
    for name, f in state.flows.items():
        o = len(links & set(f.links()))
        if o:
            overlap.append((-o, f.priority, name))
    victims = [n for _, _, n in sorted(overlap)[:max_victims]]
    current = {}
    for name in victims:
        f = state.flows[name]
        specs[name] = f
        ps = kpaths(f)
        if f.path not in ps:
            ps = [list(f.path)] + ps[:k - 1]
        paths[name] = ps
        current[name] = ps.index(list(f.path))
    return Menu(tuple(failed) if failed else None, list(shed), list(shed) + victims, paths, current, specs)


def menu_incident(menu: Menu, state: Network) -> Dict[str, Any]:
    flows = []
    for name in menu.movable:
        s = menu.specs[name]
        flows.append({"flow": name, "status": "shed" if name in menu.shed else "admitted",
                      "priority": s.priority, "deadline_us": round(s.deadline * 1e6),
                      "rate_mbps": round(s.rate / 1e6, 2), "frame_bits": int(s.max_packet),
                      "current_path_id": menu.current.get(name),
                      "paths": {str(i): p for i, p in enumerate(menu.paths[name])}})
    return {"failed_link": list(menu.failed) if menu.failed else None,
            "objective": "maximise the total priority of admitted flows; every admitted flow must meet its deadline",
            "flows": flows,
            "answer_format": {"assign": {"<flow>": "<path id as string> or \"drop\""}},
            "notes": "flows you do not mention keep their current status and path"}


class MenuError(ValueError):
    pass


def apply_assignment(state: Network, menu: Menu, prop: Dict[str, Any]) -> Network:
    assign = prop.get("assign")
    if not isinstance(assign, dict) or not assign:
        raise MenuError("proposal must contain a non-empty 'assign' object")
    n = state.copy()
    for name, choice in assign.items():
        if name not in menu.paths:
            raise MenuError(f"flow {name!r} is not in the menu")
        choice = str(choice).strip().lower()
        if choice == "drop":
            n.flows.pop(name, None)
            continue
        try:
            p = menu.paths[name][int(choice)]
        except (ValueError, IndexError):
            raise MenuError(f"flow {name!r} has no path id {choice!r}")
        f = n.flows.get(name) or copy.copy(menu.specs[name])
        f.path = list(p)
        n.flows[name] = f
    return n


def value(net: Network) -> int:
    return sum(f.priority for f in net.flows.values())


def menu_feedback(cert: Certificate, mode: str, menu: Menu, cand: Network) -> Dict[str, Any]:
    if cert.accepted:
        return {"accepted": True}
    if mode == "binary":
        return {"accepted": False}
    out = []
    for v in cert.violations[:8]:
        item = {"kind": v.kind, "flow_or_link": v.subject, "excess_us": round(v.excess * 1e6, 1)}
        if v.kind == "deadline":
            d = v.detail["dominant_hop"]
            link = tuple(d["link"])
            item["bottleneck_link"] = list(link)
            item["menu_flows_on_bottleneck"] = [m for m in menu.movable
                                                if m in cand.flows and link in set(cand.flows[m].links())]
        out.append(item)
    return {"accepted": False, "violations": out}


@dataclass
class MenuResult:
    best_state: Network
    best_value: int
    base_value: int
    certify_calls: int
    first_accept_call: Optional[int]
    history: List[Dict[str, Any]] = field(default_factory=list)


def run_menu_loop(state: Network, menu: Menu, proposer, mode: str, max_calls: int) -> MenuResult:
    """Keep the best certified state seen; all proposals are relative to the
    original (fallback) state."""
    base = value(state)
    best, best_v, first = state, base, None
    history: List[Dict[str, Any]] = []
    inc = menu_incident(menu, state)
    for it in range(1, max_calls + 1):
        prop = proposer.propose(inc, history)
        if prop is None:
            break
        try:
            cand = apply_assignment(state, menu, prop)
        except MenuError as e:
            history.append({"proposal": prop, "feedback": {"accepted": False, "malformed": str(e)}})
            continue
        cert = certify(cand)
        fb = menu_feedback(cert, mode, menu, cand)
        if cert.accepted:
            v = value(cand)
            fb["value_gain"] = v - base
            if first is None:
                first = it
            if v > best_v:
                best, best_v = cand, v
        history.append({"proposal": prop, "feedback": fb})
    return MenuResult(best, best_v, base, len(history), first, history)


class MenuSearch:
    """Non-LLM baseline over the same menu: first-improvement local search.
    Candidate moves, in order: admit a shed flow (priority desc) on path i;
    admit it and move one admitted menu flow to another path; admit it and drop
    one strictly lower-priority admitted menu flow. Uses the certifier feedback
    only through accept/reject plus the accumulated best assignment."""

    def __init__(self, menu: Menu, state: Network):
        self.menu = menu
        self.assign: Dict[str, str] = {}
        shed = sorted(menu.shed, key=lambda x: -menu.specs[x].priority)
        adm = [m for m in menu.movable if m not in menu.shed]
        moves = []
        for s in shed:
            for i in range(len(menu.paths[s])):
                moves.append({s: str(i)})
            for i in range(len(menu.paths[s])):
                for a in adm:
                    for j in range(len(menu.paths[a])):
                        if j != menu.current.get(a):
                            moves.append({s: str(i), a: str(j)})
            for i in range(len(menu.paths[s])):
                for a in adm:
                    if menu.specs[a].priority < menu.specs[s].priority:
                        moves.append({s: str(i), a: "drop"})
        self.moves = moves
        self.last = None

    def propose(self, incident, history):
        if history and self.last is not None and history[-1]["feedback"].get("accepted") \
                and history[-1]["feedback"].get("value_gain", 0) > 0:
            self.assign = dict(self.last)
        while self.moves:
            m = self.moves.pop(0)
            if any(k in self.assign for k in m):
                continue
            self.last = {**self.assign, **m}
            return {"assign": self.last}
        return None
