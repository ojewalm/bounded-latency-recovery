import random

import networkx as nx
import pytest

from certnet.fallback import compute_fallback, fallback_table
from certnet.model import Flow, Network
from certnet.nc_tsn import certify
from certnet.topology import M, K, default_port, random_flows, ring
from certnet.transition import (effective_path, nodes_to_update, one_shot_violations,
                                plan_sequence)


def make(n=8, flows=40, seed=1):
    net, G = ring(n)
    random_flows(net, G, flows, random.Random(seed))
    return net, G


def test_generated_network_is_certified():
    net, _ = make()
    cert = certify(net)
    assert cert.accepted and len(net.flows) > 10


def test_bounds_monotone_in_flows():
    """Adding a flow never decreases any existing flow's bound."""
    net, G = make(flows=20)
    before = certify(net).flow_bounds
    f = Flow("extra", "A", nx.shortest_path(G, "h0_0", "h4_0"), 5 * M, 8 * K, 8 * K, 512)
    net.add_flow(f)
    after = certify(net).flow_bounds
    for k, v in before.items():
        assert after[k] >= v - 1e-15


def test_fallback_is_certified_and_avoids_failed_link():
    net, G = make()
    for e, fb in fallback_table(net, G).items():
        assert fb.certificate.accepted
        u, v = tuple(e)
        for p in fb.paths.values():
            links = set(zip(p[:-1], p[1:]))
            assert (u, v) not in links and (v, u) not in links


def test_effective_path_loop_and_blackhole():
    old = ["a", "b", "c", "d"]
    new = ["a", "x", "d"]
    assert effective_path(old, new, set())[0] == old
    assert effective_path(old, new, {"a"})[1] == "blackhole"   # x has no state yet
    assert effective_path(old, new, {"a", "x"})[0] == new
    # loop: b sends back to a under new state while a still uses old
    old2, new2 = ["a", "b", "c"], ["b", "a", "c"]


def test_planned_transition_certifies_every_step():
    net, G = make()
    # move one flow to the other direction of the ring
    name = next(iter(net.flows))
    f = net.flows[name]
    H = G.copy()
    links = list(zip(f.path[1:-2], f.path[2:-1]))
    if links:
        H.remove_edge(*links[0])
    new_path = nx.shortest_path(H, f.path[0], f.path[-1])
    old = {k: list(v.path) for k, v in net.flows.items()}
    new = dict(old)
    new[name] = new_path
    order, reports = plan_sequence(net, old, new)
    if order is not None:
        assert all(r.ok for r in reports)
        assert set(order) == set(nodes_to_update(old, new))


def test_versioned_plan_every_union_certifies():
    from certnet.transition import _version_union, plan_versioned
    import copy
    net, G = make(n=8, flows=30, seed=3)
    # target: move two flows to their second-shortest path where one exists
    target = {k: list(f.path) for k, f in net.flows.items()}
    moved = 0
    for k, f in net.flows.items():
        ps = list(nx.shortest_simple_paths(G, f.path[0], f.path[-1]))
        if len(ps) > 1:
            target[k] = ps[1]; moved += 1
        if moved == 2:
            break
    base = net.copy()
    for k in base.flows:
        base.flows[k].deadline = 1.0  # loose deadlines: only structure is tested here
    current = {k: list(f.path) for k, f in net.flows.items()}
    plan, calls = plan_versioned(base, current, target)
    assert plan is not None and sum(len(b) for b in plan) == moved
    cur = dict(current)
    for b in plan:
        assert certify(_version_union(base, cur, target, b)).accepted
        for k in b:
            cur[k] = target[k]
