"""E57: separation time against load on rings and the zonal topology (analysis only).

For each topology, architecture and load level, admit random class A flows with
loose deadlines (so that bandwidth, not deadlines, limits admission), then fail
every switch-to-switch link and compute the fallback with the plan check
(compute_fallback), its plan [X, Y_fb], the separation Delta of that plan, the
drain wait (largest end-to-end bound of X or Y_fb alone) and the shed flows.
Load levels scale the flow rates; requested flows are many, so admission fills
the links. No simulation: every number comes from the analysis."""
import argparse, copy, json, random, statistics as st, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify
from certnet.topology import configure, default_port, random_flows, ring, zonal
from certnet.transition import separation_time_decrease

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--topo", required=True, choices=["ring8", "ring12", "zonal"])
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--rate", type=float, required=True, help="max flow rate in Mb/s; rates uniform in [rate/10, rate]")
ap.add_argument("--flows", type=int, default=150)
ap.add_argument("--dl_ms", type=float, default=4.0, help="deadline of priority 1; priorities 2 and 3 get 1/2 and 1/4")
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--max_links", type=int, default=0, help="0 = every switch-to-switch link")
ap.add_argument("--out", required=True)
A = ap.parse_args()
M = 1e6
DL = {1: A.dl_ms * 1e-3, 2: A.dl_ms * 0.5e-3, 3: A.dl_ms * 0.25e-3}
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
if A.topo == "zonal":
    net, G = zonal(zones=6, hosts_per_zone=4, port_factory=port)
else:
    net, G = ring(int(A.topo[4:]), port_factory=port, chords=3, chord_seed=A.seed)
configure(net, A.arch)
if A.arch == "tas_ats":
    net.ir_grouping = "port"
t0 = time.time()
random_flows(net, G, A.flows, random.Random(A.seed), rate_range=(A.rate * M / 10, A.rate * M),
             frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
snap_frames(net)
assert certify(net).accepted
util = []
for l, p in net.ports.items():
    if l[0] in net.hosts or l[1] in net.hosts:
        continue
    util.append(sum(f.rate for f in net.flows.values() if l in set(f.links())) / p.capacity)
used = [u for u in util if u > 0]
head = {"kind": "net", "arch": A.arch, "topo": A.topo, "seed": A.seed, "rate": A.rate, "dl_ms": A.dl_ms,
        "requested": A.flows, "admitted": len(net.flows), "util_mean_used": st.mean(used) if used else 0.0,
        "util_max": max(util), "admit_s": round(time.time() - t0, 1)}
out = open(A.out, "a")
out.write(json.dumps(head) + "\n"); out.flush()
edges = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
if A.max_links:
    edges = edges[:A.max_links]
for e in edges:
    r = {"kind": "link", "arch": A.arch, "topo": A.topo, "seed": A.seed, "rate": A.rate, "edge": list(e),
         "util_mean_used": head["util_mean_used"]}
    t1 = time.time()
    fb = compute_fallback(net, G, e)
    r["affected"] = len(fb.affected); r["shed"] = len(fb.shed)
    if not fb.affected:
        out.write(json.dumps(r) + "\n"); out.flush(); continue
    st_ = apply_failure(net, e); st_.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st_.flows[k] = g
    X = net.copy()
    Y = net.copy(); Y.flows = dict(st_.flows)
    try:
        s = separation_time_decrease([X, Y], A.eta)
        r["Delta_ms"] = s["Delta"] * 1e3; r["D_ms"] = s["D"] * 1e3; r["W_max_ms"] = s["W_max"] * 1e3
    except ValueError as ex:
        r["Delta_ms"] = None; r["err"] = str(ex)
    cx, cy = certify(X), certify(Y)
    r["drain_ms"] = 1e3 * max(list(cx.flow_bounds.values()) + list(cy.flow_bounds.values()))
    r["s"] = round(time.time() - t1, 1)
    out.write(json.dumps(r) + "\n"); out.flush()
