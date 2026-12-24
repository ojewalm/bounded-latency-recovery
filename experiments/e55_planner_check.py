"""E55: how often the controller's final check of the whole plan
(certified_separation: every union admissible with the plan bounds, class B
conditions, finite Delta) rejects a restoration plan returned by the planner
(plan_mixed). Analysis only, every switch-to-switch link whose fallback moves a
flow, on the E15 networks (ring12 seeds 0-9 with 60 flows, ring20 seeds 0-3
with 120, zonal seeds 0-4 with 60; 10% headroom) and on the E9 networks
(12-switch rings, 80 flows, 10% headroom, seeds 0-4)."""
import argparse, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.fallback import compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify
from certnet.topology import configure, default_port, random_flows, ring, zonal
from certnet.transition import certified_separation, plan_mixed, plan_unions

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--set", required=True, choices=["e15", "e9"])
ap.add_argument("--out", required=True)
a = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
nets = ([("ring12", s) for s in range(10)] + [("ring20", s) for s in range(4)] + [("zonal", s) for s in range(5)]) \
    if a.set == "e15" else [("ring12_e9", s) for s in range(5)]
out = open(a.out, "w")
for topo, seed in nets:
    if topo == "ring12_e9":
        net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed); nflows = 80
        configure(net, a.arch)
        random_flows(net, G, nflows, random.Random(seed), class_deadlines=DL, headroom=0.1)
    else:
        port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
        if topo == "ring12":
            net, G = ring(12, port_factory=port, chords=3, chord_seed=seed); nflows = 60
        elif topo == "ring20":
            net, G = ring(20, port_factory=port, chords=6, chord_seed=seed); nflows = 120
        else:
            net, G = zonal(zones=6, hosts_per_zone=4, port_factory=port); nflows = 60
        configure(net, a.arch)
        random_flows(net, G, nflows, random.Random(seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.1)
        snap_frames(net)
    assert certify(net).accepted
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, intr, _ = plan_mixed(base, cur, tgt)
        r = {"arch": a.arch, "set": a.set, "topo": topo, "seed": seed, "edge": list(e), "plan": steps is not None}
        if steps is not None:
            d = certified_separation(plan_unions(base, cur, tgt, steps), 0.01)
            r.update(steps=len(steps), passes=d is not None, Delta_ms=None if d is None else d * 1e3)
        out.write(json.dumps(r) + "\n"); out.flush()
out.close()
