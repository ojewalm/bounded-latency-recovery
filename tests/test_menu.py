import copy, random
from certnet.fallback import apply_failure, compute_fallback
from certnet.menu import MenuSearch, build_menu, run_menu_loop
from certnet.nc_tsn import certify
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}

def setup(seed=0):
    net, G = ring(12, chords=3, chord_seed=seed)
    random_flows(net, G, 50, random.Random(seed), class_deadlines=DL)
    for e in sorted(G.edges()):
        if e[0][0] == "s" and e[1][0] == "s":
            fb = compute_fallback(net, G, e)
            if fb.shed:
                break
    st = apply_failure(net, e); st.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
    return net, G, e, fb, st

def test_menu_search_returns_certified_state_not_worse():
    net, G, e, fb, st = setup()
    menu = build_menu(st, G, e, fb.shed, {k: net.flows[k] for k in fb.shed})
    res = run_menu_loop(st, menu, MenuSearch(menu, st), "binary", 300)
    assert certify(res.best_state).accepted
    assert res.best_value >= res.base_value
