"""E49 step 2: fallback, recovery plan and separation for every single link
failure of the benchmark, on the admitted nominal configuration.

Per switch-to-switch link (the only links with a redundant path; every end
station is single-homed): affected, rerouted and shed SR flows of the
plan-checked fallback (compute_fallback: Y admitted jointly with X), the same
for the union-only fallback (each state admitted alone, as E46) and whether
that fallback passes the plan check over [X, Y]; Delta of the recovery plan
[X, Y] (stop affected at t1, start rerouted at t1 + Delta + T_inst), plan
bounds against single-configuration bounds; time to emergency-ready after the
recovery (E34 formula with the emergency plan of every second failure as the
later plan). Writes results/e49_benchmark/plan_<arch>.jsonl and a pickle per
link with the states for the INET runs."""
import argparse, copy, itertools, json, pickle, sys, time
from pathlib import Path
import networkx as nx
sys.path.insert(0, str(Path(__file__).resolve().parent))
from e49_model import ROOT, build, nc
from certnet.fallback import _frame_floor, apply_failure, compute_fallback
from certnet.transition import certified_separation, chain_settle, separation_time, separation_time_decrease
from perpacket import union_flow_bounds

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--IA", type=float, default=0.5)
ap.add_argument("--IB", type=float, default=0.25)
ap.add_argument("--edges", default=None, help="comma list U-V (default: all switch-to-switch links)")
ap.add_argument("--tdet", type=float, default=1e-3)
ap.add_argument("--no-settle", action="store_true")
ap.add_argument("--es-only", action="store_true", help="only list end-station links (no redundant path)")
a = ap.parse_args()
import os
IN = ROOT / "results" / "e49_benchmark"
OUT = ROOT / "results" / os.environ.get("E49_OUT", "e49_benchmark")
OUT.mkdir(exist_ok=True)
ETA = 0.0          # no regulators in TAS+SP / TAS+CBS
if a.arch == "tas_ats":
    ETA = 0.01     # graded regulator rates, eta per hop (as E16)

adm = [r for r in json.loads((IN / f"admit_{a.arch}.json").read_text()) if r["IA"] == a.IA and r["IB"] == a.IB][0]
net, G, cand, st = build(a.arch, a.IA, a.IB)
from certnet.inet_export import snap_frames
for f in cand:
    if f.name in adm["admitted_names"]:
        net.flows[f.name] = copy.copy(f)
snap_frames(net)
cX = nc.certify(net)
assert cX.accepted


def floors(m, prior):
    m2 = m.copy()
    for link, p in m2.ports.items():
        fl = dict(prior.get(link, {}))
        for cls in ("A", "B"):
            fl[cls] = max(fl.get(cls, 0.0), max((f.max_packet for f in m2.flows_on(link, cls)), default=0.0))
        p.frame_floor = fl
    return m2


def fallback_union_only(edge, k_paths=3):
    """compute_fallback without the joint check over [X, Y] (as E46)."""
    u, v = edge
    H = G.copy(); H.remove_edge(u, v)
    n = apply_failure(net, edge)
    dead = {(u, v), (v, u)}
    affected = [f.name for f in net.flows.values() if dead & set(f.links())]
    specs = {name: n.flows.pop(name) for name in affected}
    prior = _frame_floor(net)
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
            if nc.certify(floors(n, prior)).accepted:
                placed = True; break
            del n.flows[name]
        if not placed:
            shed.append(name)
    return n, shed, affected, prior


def joint_ok(Y, prior):
    m2 = floors(Y, prior)
    x = net.copy()
    for link, p in x.ports.items():
        p.frame_floor = dict(m2.ports[link].frame_floor) if link in m2.ports else dict(prior.get(link, {}))
    cx, cy = nc.plan_certs([x, m2])
    return cx.accepted and cy.accepted


def state_of(paths, edge):
    Y = apply_failure(net, edge); Y.flows = {}
    for k, p in paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); Y.flows[k] = g
    return Y


edges = sorted(tuple(sorted(e)) for e in G.edges())
sw = [e for e in edges if e[0].startswith("SW") and e[1].startswith("SW")]
if a.edges:
    sw = [tuple(x.split("-")) for x in a.edges.split(",")]
es = [e for e in edges if e not in sw and not (e[0].startswith("SW") and e[1].startswith("SW"))]
# end-station links: no redundant path, every flow of the station on that link is lost
for e in (es if a.es_only else []):
    dead = {e, e[::-1]}
    aff = [f.name for f in net.flows.values() if dead & set(f.links())]
    allaff = [s["name"] for s in st.values() if dead & set(zip(s["path"][:-1], s["path"][1:]))]
    r = {"arch": a.arch, "edge": list(e), "kind": "end-station", "redundant_path": False,
         "affected_admitted": len(aff), "affected_all_benchmark_streams": len(allaff)}
    print(json.dumps(r), flush=True)
    with open(OUT / f"plan_{a.arch}.jsonl", "a") as fh:
        fh.write(json.dumps(r) + "\n")

for e in ([] if a.es_only else sw):
    t = time.time()
    fb = compute_fallback(net, G, e)
    t_fb = time.time() - t
    Yu, shed_u, affected_u, prior = fallback_union_only(e)
    union_passes = joint_ok(Yu, prior)
    affected = list(fb.affected)
    replaced = [k for k in affected if k not in fb.shed]
    Y = state_of(fb.paths, e)
    X = net.copy()
    assert nc.certify(Y.copy()).accepted
    unions = [X, Y]
    D = certified_separation([u.copy() for u in unions], ETA)
    sep = separation_time_decrease([u.copy() for u in unions], ETA)
    s1 = separation_time([u.copy() for u in unions], ETA)
    pc = nc.plan_certs([u.copy() for u in unions], radius=1)
    useq = union_flow_bounds(pc)
    single = [nc.certify(u.copy()) for u in unions]
    drain = max(max(c.flow_bounds.values()) for c in single)
    ratio_plan_single = [useq[i][k] / single[i].flow_bounds[k] for i in range(2) for k in useq[i] if single[i].flow_bounds.get(k)]
    # time to emergency-ready after the recovery (E34 with the emergency plan of a second failure)
    settle = None
    if not a.no_settle and D is not None:
        worst = None
        G2 = G.copy(); G2.remove_edge(*e)
        for e2 in [x for x in sorted(G2.edges())]:
            dead = {e2, e2[::-1]}
            if not any(dead & set(f.links()) for f in Y.flows.values()):
                continue
            Y2 = apply_failure(Y, e2)
            Y2.flows = {k: copy.copy(f) for k, f in Y.flows.items() if not dead & set(f.links())}
            un2 = [Y, Y, Y2]                     # Corollary "Emergency protection": U = (X, X, X')
            cs = chain_settle([u.copy() for u in unions], [u.copy() for u in un2], ETA, a.tdet)   # corollary "Successive plans"
            if cs is None:
                continue
            if worst is None or cs["settle"] > worst[0]:
                worst = (cs["settle"], cs["Delta2"], cs["Q"], e2)
        settle = worst
    r = {"arch": a.arch, "IA": a.IA, "IB": a.IB, "edge": list(e), "kind": "switch-switch", "redundant_path": True,
         "flows": len(net.flows), "affected": len(affected), "rerouted": len(replaced), "shed": len(fb.shed),
         "shed_names": fb.shed, "affected_by_cls": {c: sum(net.flows[k].cls == c for k in affected) for c in "AB"},
         "shed_by_cls": {c: sum(net.flows[k].cls == c for k in fb.shed) for c in "AB"},
         "union_only_shed": len(shed_u), "union_only_fallback_passes_plan_check": union_passes,
         "plan_check_rejects_union_fallback": not union_passes and len(affected) > 0,
         "eta": ETA, "plan_ok": D is not None, "Delta_ms": None if D is None else D * 1e3,
         "D_ms": sep["D"] * 1e3, "W_max_ms": sep["W_max"] * 1e3, "drain_wait_ms": drain * 1e3,
         "plan_over_single_max": max(ratio_plan_single) if ratio_plan_single else None,
         "interruption_analytic_ms": None if D is None else (a.tdet + D) * 1e3,
         "settle_emergency_ms": None if settle is None else settle[0] * 1e3,
         "settle_second_failure": None if settle is None else list(settle[3]),
         "fallback_s": t_fb, "total_s": time.time() - t}
    print(json.dumps(r), flush=True)
    with open(OUT / f"plan_{a.arch}.jsonl", "a") as fh:
        fh.write(json.dumps(r) + "\n")
    with open(OUT / f"plan_{a.arch}_{e[0]}-{e[1]}.pkl", "wb") as fh:
        pickle.dump({"X": X, "Y": Y, "edge": e, "affected": affected, "replaced": replaced, "shed": fb.shed,
                     "fb_paths": fb.paths, "Delta": D, "useq": useq, "single": [c.flow_bounds for c in single],
                     "tas_win": net.tas_win}, fh)
