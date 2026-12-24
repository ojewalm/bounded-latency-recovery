"""E46: cost of the plan-bound check against union-only admission.

Networks as in E22 count (E16 rings without headroom, and with 10% headroom).
For every switch-to-switch link failure that affects a flow, two fallbacks:
  union-only: each candidate state Y is admitted alone (per-configuration check);
  plan:       as compute_fallback, Y is admitted jointly with X (plan bounds over [X, Y]).
Reports per failure: flows shed by each, whether the union-only fallback passes
the plan check over [X, Y_u], and for the plan fallback the ratio of each flow's
plan bound to its bound in the same union analysed alone.
Without regulators only; with ATS the plan bounds are the per-union bounds."""
import argparse, itertools, json, random, statistics as st, sys
from pathlib import Path
import networkx as nx
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.fallback import apply_failure, _frame_floor, compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify as _certify, plan_certs
from certnet.topology import configure, default_port, random_flows, ring

ap = argparse.ArgumentParser(); ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs"])
ap.add_argument("--flows12", type=int, default=100); ap.add_argument("--hr12seeds", type=int, default=1); ap.add_argument("--out", default=None); A = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
CFG = [(0.0, 8, 60, s) for s in range(4)] + [(0.0, 12, A.flows12, s) for s in range(2)] + \
      [(0.1, 8, 60, s) for s in range(4)] + [(0.1, 12, A.flows12, s) for s in range(A.hr12seeds)]


def fallback_union_only(net, G, edge, k_paths=3):
    """compute_fallback without the joint check over [X, Y]."""
    u, v = edge
    H = G.copy(); H.remove_edge(u, v)
    n = apply_failure(net, edge)
    dead = {(u, v), (v, u)}
    affected = [f.name for f in net.flows.values() if dead & set(f.links())]
    specs = {name: n.flows.pop(name) for name in affected}
    prior = _frame_floor(net)

    def ok(m):
        m2 = m.copy()
        for link, p in m2.ports.items():
            fl = dict(prior.get(link, {}))
            for cls in ("A", "B"):
                fl[cls] = max(fl.get(cls, 0.0), max((f.max_packet for f in m2.flows_on(link, cls)), default=0.0))
            p.frame_floor = fl
        return _certify(m2).accepted, m2
    shed = []
    for name in sorted(affected, key=lambda x: (-specs[x].priority, -specs[x].rate)):
        f = specs[name]
        try:
            cands = list(itertools.islice(nx.shortest_simple_paths(H, f.path[0], f.path[-1]), k_paths))
        except nx.NetworkXNoPath:
            cands = []
        placed = False
        for p in cands:
            f.path = list(p); n.flows[name] = f
            if ok(n)[0]:
                placed = True; break
            del n.flows[name]
        if not placed:
            shed.append(name)
    return n, shed, affected, prior


def joint(net, Y, prior):
    """Plan check over [X, Y] exactly as compute_fallback: X with Y's frame floors."""
    _, m2 = None, Y.copy()
    for link, p in m2.ports.items():
        fl = dict(prior.get(link, {}))
        for cls in ("A", "B"):
            fl[cls] = max(fl.get(cls, 0.0), max((f.max_packet for f in m2.flows_on(link, cls)), default=0.0))
        p.frame_floor = fl
    x = net.copy()
    for link, p in x.ports.items():
        p.frame_floor = dict(m2.ports[link].frame_floor) if link in m2.ports else dict(prior.get(link, {}))
    cx, cy = plan_certs([x, m2])
    return cx, cy, x, m2


out = open(A.out or (ROOT / "results" / f"e46_plan_check_{A.arch}.jsonl"), "w")
for hr, nsw, nf, seed in CFG:
    port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
    net, G = ring(nsw, port_factory=port, chords=3, chord_seed=seed)
    configure(net, A.arch)
    random_flows(net, G, nf, random.Random(seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=hr)
    snap_frames(net)
    assert _certify(net).accepted
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        Yu, shed_u, affected, prior = fallback_union_only(net, G, e)
        if not affected:
            continue
        cx, cy, _, _ = joint(net, Yu, prior)
        union_only_passes_plan = cx.accepted and cy.accepted
        fb = compute_fallback(net, G, e)
        Yp = apply_failure(net, e); Yp.flows = {}
        import copy
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); Yp.flows[k] = g
        px, py, x2, y2 = joint(net, Yp, prior)
        rat = []
        for c, u in ((px, x2), (py, y2)):
            alone = _certify(u.copy())
            for n_, b in c.flow_bounds.items():
                w = alone.flow_bounds.get(n_)
                if w and w != float("inf") and b != float("inf"):
                    rat.append(b / w)
        r = {"arch": A.arch, "headroom": hr, "switches": nsw, "flows": nf, "seed": seed, "edge": list(e),
             "affected": len(affected), "shed_union": len(shed_u), "shed_plan": len(fb.shed),
             "union_fb_passes_plan": union_only_passes_plan, "plan_fb_ok": px.accepted and py.accepted,
             "ratio_med": st.median(rat) if rat else None, "ratio_max": max(rat) if rat else None}
        out.write(json.dumps(r) + "\n"); out.flush()
        print(json.dumps(r), flush=True)
out.close()
