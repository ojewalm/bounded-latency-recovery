"""E54: every switch-to-switch link failure of the E16 networks (analysis only).

Networks as in E16: rings of 8 switches (seeds 0-3) and 12 switches (seeds 0-1),
3 chords, 1 host per switch, frames 1000-12000 b, no headroom; the number of
requested flows is a parameter (60 as in E16, 30 for a moderate load).
Per link: affected flows; flows shed by the fallback admitted state by state
(union-only, each candidate state certified alone) and by the fallback with
the plan check ([X, Y] jointly, compute_fallback); whether the union-only
fallback passes the plan check; Delta of the fallback plan [X, Y_fb]; and the
E16 selection: repair (greedy, K = 4), re-admitted flows, raised idle slopes,
and the check of the whole recovery plan [X, Y_fb, (Y_fb), Y_rep]
(certified_separation), exactly as experiments/e16_recovery_inet.py.
Also the link utilization (sum of reserved flow rates / link rate) per port."""
import argparse, copy, itertools, json, random, statistics as st, sys
from pathlib import Path
import networkx as nx
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.engine import _joint_ok, greedy_capped
from certnet.fallback import apply_failure, _frame_floor, compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify as _certify, plan_certs
from certnet.scoped import PathCache
from certnet.topology import ARCHS, configure, default_port, random_flows, ring
from certnet.transition import certified_separation, separation_time_decrease

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--flows", type=int, default=60, help="requested flows (8- and 12-switch rings)")
ap.add_argument("--flows12", type=int, default=None, help="requested flows on 12-switch rings (default --flows)")
ap.add_argument("--cfg", default="e16", choices=["e16", "e46"], help="e46: also 12-switch rings with 100 flows (E22/E46 nets)")
ap.add_argument("--k", type=int, default=4)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--out", required=True)
A = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
TFA = A.arch in ("tas_sp", "tas_cbs")
CBS = A.arch == "tas_cbs"
f12 = A.flows12 or A.flows
CFG = [(8, A.flows, s) for s in range(4)] + [(12, f12, s) for s in range(2)]


def fallback_union_only(net, G, edge, k_paths=3):
    """compute_fallback without the joint check over [X, Y] (as experiments/e46_plan_check_cost.py)."""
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
        return _certify(m2).accepted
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
            if ok(n):
                placed = True; break
            del n.flows[name]
        if not placed:
            shed.append(name)
    return n, shed, affected, prior


def joint(net, Y, prior):
    """Plan check over [X, Y] as compute_fallback (as experiments/e46_plan_check_cost.py)."""
    m2 = Y.copy()
    for link, p in m2.ports.items():
        fl = dict(prior.get(link, {}))
        for cls in ("A", "B"):
            fl[cls] = max(fl.get(cls, 0.0), max((f.max_packet for f in m2.flows_on(link, cls)), default=0.0))
        p.frame_floor = fl
    x = net.copy()
    for link, p in x.ports.items():
        p.frame_floor = dict(m2.ports[link].frame_floor) if link in m2.ports else dict(prior.get(link, {}))
    cx, cy = plan_certs([x, m2])
    return cx.accepted and cy.accepted


out = open(A.out, "w")
for nsw, nf, seed in CFG:
    port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
    net, G = ring(nsw, port_factory=port, chords=3, chord_seed=seed)
    configure(net, A.arch)
    if A.arch == "tas_ats":
        net.ir_grouping = "port"
    random_flows(net, G, nf, random.Random(seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
    snap_frames(net)
    assert _certify(net).accepted
    util = {}
    for l, p in net.ports.items():
        if l[0] in net.hosts or l[1] in net.hosts:
            continue
        util[l] = sum(f.rate for f in net.flows.values() if l in set(f.links())) / p.capacity
    out.write(json.dumps({"kind": "net", "arch": A.arch, "switches": nsw, "requested": nf, "seed": seed,
                          "admitted": len(net.flows), "ss_ports": len(util),
                          "util_mean": st.mean(util.values()), "util_max": max(util.values()),
                          "util_mean_used": st.mean([u for u in util.values() if u > 0] or [0.0])}) + "\n"); out.flush()
    done = 0
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        r = {"kind": "link", "arch": A.arch, "switches": nsw, "requested": nf, "seed": seed, "edge": list(e)}
        Yu, shed_u, affected, prior = fallback_union_only(net, G, e)
        r["affected"] = len(affected)
        if not affected:
            out.write(json.dumps(r) + "\n"); continue
        r["shed_union"] = len(shed_u)
        r["union_fb_passes_plan"] = joint(net, Yu, prior)
        fb = compute_fallback(net, G, e)
        r["shed"] = len(fb.shed)
        replaced = [k for k in fb.affected if k not in fb.shed]
        r["rerouted"] = len(replaced)
        st_ = apply_failure(net, e); st_.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st_.flows[k] = g
        X = net.copy()
        Yfb = net.copy(); Yfb.flows = {k: copy.copy(f) for k, f in st_.flows.items()}
        try:
            r["fb_Delta_ms"] = separation_time_decrease([X, Yfb], A.eta)["Delta"] * 1e3
        except ValueError:
            r["fb_Delta_ms"] = None
        # E16 selection
        if fb.shed:
            cat = {k: net.flows[k] for k in fb.shed}
            rep = greedy_capped(st_, list(fb.shed), cat, PathCache(G, e), A.k)
            if TFA and not _joint_ok(st_, rep):
                rep = st_.copy()
            readm = [k for k in fb.shed if k in rep.flows]
            raised = [(l, rep.ports[l].idle_slope["A"]) for l in rep.ports
                      if rep.ports[l].idle_slope["A"] > st_.ports[l].idle_slope["A"] + 1e-6] if CBS else []
            if not CBS:
                for l in rep.ports:
                    rep.ports[l].idle_slope = dict(st_.ports[l].idle_slope)
            r["readmitted"] = len(readm); r["raised"] = len(raised)
            Yrep = net.copy(); Yrep.flows = {k: copy.copy(f) for k, f in rep.flows.items()}
            for l, s in raised:
                Yrep.ports[l].idle_slope["A"] = s
            unions = [X, Yfb, Yfb, Yrep] if raised else [X, Yfb, Yrep]
            if TFA:
                r["plan_passes"] = certified_separation(unions, A.eta) is not None
            else:
                r["plan_passes"] = True       # with regulators E16 applies no joint check
            try:
                r["Delta_ms"] = separation_time_decrease(unions, A.eta)["Delta"] * 1e3 if r["plan_passes"] else None
            except ValueError:
                r["Delta_ms"] = None
            filt = r["plan_passes"] and (not CBS or (readm and raised))
            r["e16_eligible"] = bool(filt)
            r["e16_selected"] = bool(filt and done < 3)
            done += bool(filt)
        out.write(json.dumps(r) + "\n"); out.flush()
        print(json.dumps(r), flush=True)
out.close()
