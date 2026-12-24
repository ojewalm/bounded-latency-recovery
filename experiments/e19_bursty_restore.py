"""E19: restore transitions with bursty periodic streams under tight admission.

Flows send a burst of k frames per period at exactly their reserved rate
(leaky bucket (r, k L)), class A, admitted until the network is full
(headroom 0). A link fails, the fallback moves flows, and a restore plan
(plan_mixed) brings them back. Every packet is compared with
  - the bound of its flow in the configuration in force when it was sent,
    which per-configuration certification promises (a deadline set at that
    bound is the tightest admission an operator could use), and
  - the bound of its flow in the step union of that instant (Section III).
Arms: naive (no slack, steps 1 ms apart: every configuration certifies, memory
is ignored), noslack (no slack, steps Delta apart), certified (graded rates
eta per hop, steps Delta apart). Synchronised or random phases.
"""
import argparse, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be  # noqa: E402
from certnet.fallback import compute_fallback  # noqa: E402
from certnet.inet_export import snap_frames  # noqa: E402
from certnet.inet_transition import export_transition  # noqa: E402
from certnet.nc_tsn import certify, plan_certs  # noqa: E402
from certnet.topology import ARCHS, configure, default_port, random_flows, ring  # noqa: E402
from certnet.transition import certified_separation, _version_union, plan_mixed, plan_unions, separation_time_decrease  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--burst", type=int, default=4, help="frames per burst")
ap.add_argument("--flows", type=int, default=80)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--arm", default="naive", choices=["naive", "noslack", "certified", "oneshot"])
ap.add_argument("--chords", type=int, default=3)
ap.add_argument("--scenario", default="restore", choices=["restore", "rebalance"],
                help="rebalance: move as many flows as possible to other paths, both configurations certified")
ap.add_argument("--hosts", type=int, default=2)
ap.add_argument("--switches", type=int, default=12)
ap.add_argument("--regulator", default="per-flow", choices=["per-flow", "interleaved"])
ap.add_argument("--sync", action="store_true")
ap.add_argument("--dry", action="store_true")
ap.add_argument("--dl-scale", type=float, default=1.0, help="scale of the class deadlines used for admission")
ap.add_argument("--phases", default=None, help="JSON file: flow -> phase as a fraction of its period")
ap.add_argument("--dt-ms", type=float, default=None, help="override the step spacing (ms)")
ap.add_argument("--tag", default=None, help="override the run tag")
ap.add_argument("--out", default=None)
ap.add_argument("--arch", default="cbs_ats", choices=ARCHS)
a = ap.parse_args()
sfx = "" if a.arch == "cbs_ats" else f"_{a.arch}"
n_joint_fail = 0
a.out = a.out or str(ROOT / "results" / f"e19_bursty{sfx}.jsonl")
TFA = a.arch in ("tas_sp", "tas_cbs")
if TFA:
    a.regulator = "per-flow"     # no regulators; the exporter ignores it
    assert a.arm != "noslack", "no regulators: no slack arm"

DL = {p: v * a.dl_scale for p, v in {3: 400e-6, 2: 800e-6, 1: 1600e-6}.items()}
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(a.switches, hosts_per_switch=a.hosts, port_factory=port, chords=a.chords, chord_seed=a.seed)
configure(net, a.arch)
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL,
             headroom=0.0, burst_frames=a.burst)
snap_frames(net)
assert certify(net).accepted

if a.scenario == "rebalance":
    import itertools, networkx as nx
    rng = random.Random(500 + a.seed)
    trial = net.copy()
    order = sorted(trial.flows); rng.shuffle(order)
    for k in order:
        f = trial.flows[k]; old_p = list(f.path)
        for p in itertools.islice(nx.shortest_simple_paths(G, old_p[0], old_p[-1]), 1, 4):
            f.path = list(p)
            if certify(trial).accepted:
                break
        else:
            f.path = old_p
    cur = {k: list(net.flows[k].path) for k in net.flows}
    tgt = {k: list(trial.flows[k].path) for k in net.flows}
    base = net.copy()
    steps, intr, _ = plan_mixed(base, cur, tgt)
    if steps and TFA and certified_separation(plan_unions(base, cur, tgt, steps), a.eta) is None:
        n_joint_fail += 1; steps = None    # not admissible as a plan (neighbouring unions, radius 1)
    scen = (sum(cur[k] != tgt[k] for k in cur), ("rebalance", ""), base, cur, tgt, steps) if steps else None
else:
    # restore scenario: the switch-to-switch failure whose restore moves the most flows
    scen = None
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, intr, _ = plan_mixed(base, cur, tgt)
        if steps is None:
            continue
        if TFA and certified_separation(plan_unions(base, cur, tgt, steps), a.eta) is None:
            n_joint_fail += 1   # plan_mixed checks each union alone, not the joint fixed point
            continue
        nm = sum(cur[k] != tgt[k] for k in kept)
        if scen is None or nm > scen[0]:
            scen = (nm, e, base, cur, tgt, steps)
assert scen, "no restore scenario"
_, e, base, cur, tgt, steps = scen
unions = plan_unions(base, cur, tgt, steps)       # initial, one per step, final
Delta = separation_time_decrease(unions, a.eta)["Delta"]
if a.dry:
    print(json.dumps({"seed": a.seed, "flows": len(base.flows), "moving": sum(cur[k] != tgt[k] for k in cur), "steps": len(steps),
                      "stops": sum(1 for st in steps if st[0] == "stop"), "Delta_ms": Delta * 1e3,
                      "oneshot_union_certifies": certify(_version_union(base, cur, tgt, [k for k in cur if cur[k] != tgt[k]])).accepted}))
    sys.exit(0)
# configurations in force: initial, then after each step
paths = {k: list(v) for k, v in cur.items()}
stopped = set()
configs = []
def config():
    return _version_union(base, {k: v for k, v in paths.items() if k not in stopped}, tgt, [])
configs.append(config())
for act, k in steps:
    if act in ("mbb", "start"):
        paths[k] = list(tgt[k]); stopped.discard(k)
    else:
        stopped.add(k)
    configs.append(config())
moving = [k for k in cur if cur[k] != tgt[k]]
oneshot_union_ok = None
if a.arm == "oneshot":      # every moving flow switches at the same instant, no slack
    steps = [("mbb", k) for k in moving]
    configs = [configs[0], _version_union(base, tgt, tgt, [])]
    uo = certify(_version_union(base, cur, tgt, moving))
    oneshot_union_ok = uo.accepted
    unions = [unions[0], unions[-1]] if not uo.accepted else [unions[0], _version_union(base, cur, tgt, moving)]
cb = [certify(c).flow_bounds for c in configs]
ub = [c.flow_bounds for c in plan_certs([u.copy() for u in unions], radius=1)]
def fb_of(bounds, f):
    v = [b for n, b in bounds.items() if n.split("#")[0] == f]
    return max(v) if v else None

dt = 1e-3 if a.arm == "naive" else 0.0 if a.arm == "oneshot" else Delta
if a.dt_ms is not None:
    dt = a.dt_ms * 1e-3
eta = a.eta if (a.arm == "certified" and not TFA) else 0.0
t0 = 0.05
sim = t0 + len(steps) * dt + 0.1
topo = ("" if (a.switches, a.hosts, a.chords) == (12, 2, 3) else f"_n{a.switches}h{a.hosts}c{a.chords}") + ("_rebal" if a.scenario == "rebalance" else "") + (f"_dl{a.dl_scale:g}" if a.dl_scale != 1 else "")
tag = f"e19{topo}_seed{a.seed}_b{a.burst}_{a.arm}_{'ir' if a.regulator == 'interleaved' else 'pf'}" + ("_sync" if a.sync else "")
tag = (a.tag or tag) + ("" if a.tag else sfx)
wd = ROOT / "results" / "e19" / tag
for f in base.flows.values():
    f.path = list(cur[f.name])
export_transition(base, cur, tgt, wd, "versioned", steps, t0, dt, sim, seed=a.seed, be_rate=100e6,
                  sync=a.sync, eta_hop=eta, regulator=a.regulator,
                  ir_grouping="port" if a.arch == "tas_ats" else "ijk",
                  phases=json.loads(Path(a.phases).read_text()) if a.phases else None)
ini = (wd / "omnetpp.ini").read_text()
ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                  "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                  "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
(wd / "omnetpp.ini").write_text(ini)
run_inet(wd, sim)
disp = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
vid = {}
for ln in vec:
    m = re.match(r'vector (\d+) \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
    if m and (m.group(2), int(m.group(3))) in disp:
        vid[m.group(1)] = disp[(m.group(2), int(m.group(3)))]
n_pk = over_cfg = over_union = 0
worst_cfg = worst_union = 0.0
flows_over_cfg = set()
worst_flow = None
for ln in vec:
    p = ln.split()
    if len(p) != 4 or p[0] not in vid:
        continue
    f = vid[p[0]]; t, d = float(p[2]), float(p[3]); sigma = t - d
    k = 0 if sigma < t0 else 1 if dt == 0 else min(len(steps), int((sigma - t0) / dt) + 1)
    bc = fb_of(cb[k], f) or fb_of(cb[max(0, k - 1)], f)
    bu = fb_of(ub[k], f) or fb_of(ub[max(0, k - 1)], f)
    if bc is None or bu is None:
        continue
    n_pk += 1
    if d / bc > worst_cfg:
        worst_flow = f
    worst_cfg = max(worst_cfg, d / bc); worst_union = max(worst_union, d / bu)
    if d > bc * (1 + 1e-9):
        over_cfg += 1; flows_over_cfg.add(f)
    over_union += d > bu * (1 + 1e-9)
res = {"arch": a.arch, "joint_inadmissible_skipped": n_joint_fail, "tag": tag, "topo": topo or "n12h2c3", "oneshot_union_certifies": oneshot_union_ok, "seed": a.seed, "burst": a.burst, "arm": a.arm, "regulator": a.regulator, "sync": a.sync,
       "edge": list(e), "flows": len(base.flows), "moving": sum(cur[k] != tgt[k] for k in cur), "steps": len(steps),
       "Delta_ms": Delta * 1e3, "dt_ms": dt * 1e3, "packets": n_pk,
       "over_config_bound": over_cfg, "flows_over_config_bound": len(flows_over_cfg), "over_union_bound": over_union,
       "max_over_config_bound": round(worst_cfg, 3), "max_over_union_bound": round(worst_union, 3), "worst_flow_cfg": worst_flow}
print(json.dumps(res), flush=True)
with open(a.out, "a") as fh:
    fh.write(json.dumps(res) + "\n")
