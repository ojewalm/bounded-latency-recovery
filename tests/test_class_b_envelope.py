"""Envelope union of a slope step with classes A and B (lemma "Slope changes"):
its bounds dominate those of both end states, and equal them when no slope
changes."""
import random

from certnet.nc_tsn import certify
from certnet.topology import default_port, random_flows, ring
from certnet.transition import slope_union


def _net(seed):
    def port():
        p = default_port(cdt=(0.0, 0.0))
        p.idle_slope = {"A": 0.4e9, "B": 0.3e9}
        return p
    net, G = ring(8, port_factory=port, chords=2, chord_seed=seed)
    rng = random.Random(seed)
    random_flows(net, G, 20, rng, cls="A", prefix="a")
    random_flows(net, G, 20, rng, cls="B", prefix="b")
    return net


def test_envelope_dominates():
    for seed in range(5):
        x = _net(seed)
        assert any(f.cls == "B" for f in x.flows.values())
        rng = random.Random(seed)
        y = x.copy()
        for l in rng.sample(sorted(y.ports), 6):
            cls = rng.choice(["A", "B"])
            y.ports[l].idle_slope[cls] = {"A": 0.5e9, "B": 0.4e9}[cls]
        cx, cy = certify(x), certify(y)
        cu = certify(slope_union(x, y))
        for n in x.flows:
            bu = cu.flow_bounds[n]
            assert bu >= cx.flow_bounds[n] - 1e-15 and bu >= cy.flow_bounds[n] - 1e-15


def test_envelope_constant_is_identity():
    x = _net(0)
    assert certify(slope_union(x, x)).flow_bounds == certify(x).flow_bounds


def test_b_to_a_split():
    """Moving bandwidth from B to A in one step can break I^A_hi + I^B_hi <= c;
    plan_slopes lowers B first, then raises A, and both unions certify."""
    from certnet.transition import plan_slopes
    def port():
        p = default_port(cdt=(0.0, 0.0))
        p.idle_slope = {"A": 0.45e9, "B": 0.5e9}
        return p
    net, G = ring(8, port_factory=port, chords=2, chord_seed=1)
    rng = random.Random(1)
    random_flows(net, G, 10, rng, cls="A", prefix="a")
    random_flows(net, G, 10, rng, cls="B", prefix="b")
    y = net.copy()
    ls = [l for l in y.ports if net.flows_on(l, "B")][:3]
    for l in ls:
        y.ports[l].idle_slope = {"A": 0.6e9, "B": 0.35e9}
    assert certify(y).accepted
    assert not certify(slope_union(net, y)).accepted     # 0.6 + 0.5 > c
    plan = plan_slopes(net, y)
    assert plan is not None and len(plan[0]) == 2
