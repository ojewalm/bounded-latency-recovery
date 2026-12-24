import random

from certnet.agent import apply_proposal, describe_incident, greedy_improve, run_loop
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify
from certnet.topology import random_flows, ring


def scenario(seed=0):
    net, G = ring(8)
    random_flows(net, G, 60, random.Random(seed), slack_range=(1.05, 1.5))
    edge = ("s0", "s1")
    fb = compute_fallback(net, G, edge)
    state = net.copy()
    for k in list(state.flows):
        if k in fb.shed:
            del state.flows[k]
        else:
            state.flows[k].path = fb.paths[k]
    state.ports.pop(edge, None); state.ports.pop(edge[::-1], None)
    catalogue = {k: net.flows[k] for k in fb.shed}
    return net, G, edge, fb, state, catalogue


def test_greedy_readmits_and_stays_certified():
    net, G, edge, fb, state, cat = scenario()
    inc = describe_incident(state, G, edge, fb.shed, cat)
    final = greedy_improve(state, G, cat, inc)
    assert certify(final).accepted
    assert len(final.flows) >= len(state.flows)


class Adversary:
    """Proposes random, often invalid or unsafe actions."""
    def __init__(self, G, cat, rng):
        self.G, self.cat, self.rng = G, cat, rng
        self.nodes = list(G.nodes())
    def propose(self, incident, history):
        acts = []
        for name in self.rng.sample(list(self.cat), min(3, len(self.cat))):
            f = self.cat[name]
            path = [f.path[0]] + self.rng.sample(self.nodes, 3) + [f.path[-1]]
            acts.append({"type": "admit", "flow": name, "path": path})
        return {"actions": acts}


def test_adversarial_proposer_never_yields_uncertified_state():
    """P4: whatever the proposer does, any returned state is certified."""
    net, G, edge, fb, state, cat = scenario(1)
    if not cat:
        return
    inc = describe_incident(state, G, edge, fb.shed, cat)
    for s in range(20):
        res = run_loop(state, G, cat, inc, Adversary(G, cat, random.Random(s)), max_iters=10)
        if res.accepted_state is not None:
            assert certify(res.accepted_state).accepted
