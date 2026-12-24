"""Counterexample-guided proposal loop (contribution C2).

The agent never touches the network. It receives an incident description and
returns a proposal (typed actions). The loop applies the proposal to a COPY of
the certified state, certifies it, and either accepts it or returns feedback:

  * feedback="counterexample": structured violations (flow, dominant hop,
    blocking vs queueing terms, excess delay; overloaded links)
  * feedback="binary": only accept/reject (ablation baseline)

Safety does not depend on the proposer: only certified states are returned.
"""
from __future__ import annotations

import itertools
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol

import networkx as nx

from .model import Flow, Network
from .nc_tsn import Certificate, certify

# ----------------------------------------------------------------- actions

ACTION_TYPES = {"reroute", "admit", "shed"}


class ProposalError(ValueError):
    pass


def apply_proposal(state: Network, G: nx.Graph, catalogue: Dict[str, Flow], proposal: Dict[str, Any]) -> Network:
    """Apply typed actions to a copy of `state`. `catalogue` holds the
    specification of every flow that may be (re)admitted. Raises
    ProposalError on malformed or ill-typed actions."""
    n = state.copy()
    acts = proposal.get("actions")
    if not isinstance(acts, list) or not acts:
        raise ProposalError("proposal must contain a non-empty 'actions' list")
    for a in acts:
        t = a.get("type")
        if t not in ACTION_TYPES:
            raise ProposalError(f"unknown action type {t!r}")
        name = a.get("flow")
        if t == "shed":
            if name not in n.flows:
                raise ProposalError(f"cannot shed unknown flow {name!r}")
            del n.flows[name]
            continue
        path = a.get("path")
        if not isinstance(path, list) or len(path) < 2:
            raise ProposalError(f"{t} of {name!r} needs a path")
        for u, v in zip(path[:-1], path[1:]):
            if (u, v) not in n.ports:
                raise ProposalError(f"path of {name!r} uses missing link ({u},{v})")
        if len(set(path)) != len(path):
            raise ProposalError(f"path of {name!r} has a loop")
        if t == "reroute":
            if name not in n.flows:
                raise ProposalError(f"cannot reroute unknown flow {name!r}")
            f = n.flows[name]
        else:  # admit
            if name in n.flows or name not in catalogue:
                raise ProposalError(f"cannot admit {name!r}")
            f = Flow(**{**catalogue[name].__dict__})
            n.flows[name] = f
        if path[0] != f.path[0] or path[-1] != f.path[-1]:
            raise ProposalError(f"path of {name!r} must keep endpoints {f.path[0]}->{f.path[-1]}")
        f.path = list(path)
    return n


# ----------------------------------------------------------------- feedback

def feedback(cert: Certificate, mode: str) -> Dict[str, Any]:
    if cert.accepted:
        return {"accepted": True}
    if mode == "binary":
        return {"accepted": False}
    out = []
    for v in cert.violations[:10]:
        item = {"kind": v.kind, "subject": v.subject, "excess": v.excess, "explanation": v.explain()}
        if v.kind == "deadline":
            d = v.detail["dominant_hop"]
            item["dominant_link"] = list(d["link"])
            item["largest_bursts_on_link"] = d["top_bursts"]
        out.append(item)
    return {"accepted": False, "violations": out}


# ----------------------------------------------------------------- loop

class Proposer(Protocol):
    def propose(self, incident: Dict[str, Any], history: List[Dict[str, Any]]) -> Dict[str, Any]: ...


@dataclass
class LoopResult:
    accepted_state: Optional[Network]
    accepted_proposal: Optional[Dict[str, Any]]
    iterations: int
    wall_s: float
    history: List[Dict[str, Any]] = field(default_factory=list)


def run_loop(state: Network, G: nx.Graph, catalogue: Dict[str, Flow], incident: Dict[str, Any],
             proposer: Proposer, mode: str = "counterexample", max_iters: int = 8,
             time_budget_s: float = 60.0) -> LoopResult:
    """Propose-certify-repair until a proposal is accepted or the budget ends.
    The returned state, if any, is certified; otherwise the caller keeps the
    current (certified) state."""
    t0 = time.perf_counter()
    history: List[Dict[str, Any]] = []
    for it in range(1, max_iters + 1):
        if time.perf_counter() - t0 > time_budget_s:
            break
        prop = proposer.propose(incident, history)
        if prop is None:
            break
        try:
            cand = apply_proposal(state, G, catalogue, prop)
        except ProposalError as e:
            history.append({"proposal": prop, "feedback": {"accepted": False, "malformed": str(e)}})
            continue
        cert = certify(cand)
        fb = feedback(cert, mode)
        history.append({"proposal": prop, "feedback": fb})
        if cert.accepted:
            return LoopResult(cand, prop, it, time.perf_counter() - t0, history)
    return LoopResult(None, None, len(history), time.perf_counter() - t0, history)


# ----------------------------------------------------------------- incident

def describe_incident(state: Network, G: nx.Graph, failed_edge, shed: List[str],
                      catalogue: Dict[str, Flow], k_paths: int = 3) -> Dict[str, Any]:
    """Compact, model-readable incident description with candidate paths."""
    H = G.copy()
    if failed_edge is not None and H.has_edge(*failed_edge):
        H.remove_edge(*failed_edge)
    cert = certify(state)
    shed_info = []
    for name in shed:
        f = catalogue[name]
        try:
            cands = list(itertools.islice(nx.shortest_simple_paths(H, f.path[0], f.path[-1]), k_paths))
        except nx.NetworkXNoPath:
            cands = []
        shed_info.append({"flow": name, "priority": f.priority, "rate_mbps": f.rate / 1e6,
                          "deadline_us": f.deadline * 1e6 if f.deadline else None,
                          "candidate_paths": cands})
    tight = sorted(cert.slack(state).items(), key=lambda kv: kv[1])[:10]
    return {
        "failed_link": list(failed_edge) if failed_edge else None,
        "objective": "re-admit as many shed flows as possible, higher priority first, without violating any deadline",
        "shed_flows": shed_info,
        "tightest_admitted_flows": [{"flow": k, "slack_us": s * 1e6, "path": state.flows[k].path} for k, s in tight],
        "allowed_actions": ["admit(flow, path)", "reroute(flow, path)", "shed(flow)"],
    }


# ----------------------------------------------------------------- baseline proposer

class GreedyReadmit:
    """Non-FM heuristic baseline: re-admit shed flows one at a time, highest
    priority first, on the first candidate path; on rejection, try the next
    candidate path; skip a flow after its candidates are exhausted.
    Uses counterexamples only to decide what to try next (it does not reason
    about them), so it doubles as a test driver for the loop."""

    def __init__(self):
        self.queue = None
        self.admitted: List[Dict[str, Any]] = []

    def propose(self, incident, history):
        if self.queue is None:
            items = sorted(incident["shed_flows"], key=lambda x: -x["priority"])
            self.queue = [(s["flow"], p) for s in items for p in s["candidate_paths"]]
        while self.queue:
            flow, path = self.queue.pop(0)
            if any(a["flow"] == flow for a in self.admitted):
                continue
            prop = {"actions": self.admitted + [{"type": "admit", "flow": flow, "path": path}]}
            return prop
        return None


def greedy_improve(state: Network, G: nx.Graph, catalogue: Dict[str, Flow], incident, mode="counterexample",
                   max_iters: int = 200) -> Network:
    """Repeatedly run the loop with GreedyReadmit, keeping each accepted
    admission; returns the final certified state."""
    prop = GreedyReadmit()
    current = state
    iters = 0
    while iters < max_iters:
        res = run_loop(current, G, catalogue, incident, prop, mode, max_iters=1)
        iters += 1
        if res.accepted_state is not None:
            prop.admitted = []  # admitted flows are now part of the state
            current = res.accepted_state
            prop.queue = [(f, p) for f, p in prop.queue if f not in current.flows]
        if prop.queue is not None and not prop.queue:
            break
    return current
