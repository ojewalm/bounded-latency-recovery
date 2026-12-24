import copy
import random

from certnet.exact import bnb_repair, check_slope_monotone, exact_optimum
from certnet.fallback import apply_failure, compute_fallback
from certnet.scoped import PathCache, ceg_repair
from certnet.topology import random_flows, ring


def test_exact_dominates_heuristics():
    DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
    net, G = ring(8, hosts_per_switch=2, chords=3, chord_seed=0)
    random_flows(net, G, 60, random.Random(0), class_deadlines=DL)
    assert check_slope_monotone(net, list(net.ports), random.Random(0), trials=5)
    e = ("s2", "s3") if G.has_edge("s2", "s3") else next(x for x in G.edges() if x[0][0] == x[1][0] == "s")
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        if 1 <= len(fb.shed) <= 3:
            break
    st = apply_failure(net, e); st.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
    cat = {k: net.flows[k] for k in fb.shed}
    pc = PathCache(G, e)
    opt = exact_optimum(st, list(fb.shed), cat, pc)
    assert ceg_repair(st, list(fb.shed), cat, pc).gain <= opt.gain
    b = bnb_repair(st, list(fb.shed), cat, pc, max_raised=4)
    assert b.gain <= opt.gain and len(b.raised) <= 4
