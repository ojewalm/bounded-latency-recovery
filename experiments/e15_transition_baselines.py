"""E15: restore transitions in INET, certified plan against naive baselines.

Scenario: a link fails, the fallback moves flows, the link is repaired and
the flows return to their original paths (restore). Arms:
  certified    versioned mixed plan, graded regulators (eta per hop), steps Delta apart
  noslack      same plan and spacing, sources and regulators at the reserved rate
  nosep        same plan, graded, every step at the same instant
  oneshot      versioned, every moving flow switches at once, graded
  unversioned  per-switch forwarding updates in plan order, one path switch per flow,
               graded, Delta apart
Per flow: maximum delay against its deadline and against the largest bound of
the flow over the certified plan's step unions (the bound of Theorem 1)."""
import argparse, json, math, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from certnet.fallback import compute_fallback
from certnet.inet_export import snap_frames, wire_bits, payload_bytes
from certnet.inet_transition import export_transition
from perpacket import per_packet, union_flow_bounds
from certnet.nc_tsn import certify, plan_certs
from certnet.topology import ARCHS, configure, default_port, random_flows, ring, zonal
from certnet.transition import certified_separation, nodes_to_update, oneshot_versioned_ok, plan_mixed, plan_sequence, plan_unions, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--topo", default="ring12", choices=["ring12", "ring20", "zonal"])
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--regulator", default="per-flow", choices=["per-flow", "interleaved"])
ap.add_argument("--sync", action="store_true")
ap.add_argument("--ir-grouping", default="ijk", choices=["ijk", "port"])
ap.add_argument("--be-rate", type=float, default=100e6)
ap.add_argument("--wdroot", default="e15")
ap.add_argument("--out", default=None)
ap.add_argument("--arch", default="cbs_ats", choices=ARCHS)
ap.add_argument("--reuse", action="store_true", help="analyse existing INET output instead of simulating")
ap.add_argument("--arms", default=None, help="comma-separated subset of arms")
a = ap.parse_args()
sfx = "" if a.arch == "cbs_ats" else f"_{a.arch}"
a.out = a.out or str(ROOT / "results" / f"e15_baselines{sfx}.jsonl")
TFA = a.arch in ("tas_sp", "tas_cbs")
if TFA:
    a.regulator = "per-flow"          # no regulators: the exporter ignores it
if a.arch == "tas_ats" and a.regulator == "interleaved":
    a.ir_grouping = "port"            # 802.1Q 8.6.5.6

port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
if a.topo == "ring12":
    net, G = ring(12, port_factory=port, chords=3, chord_seed=a.seed); nflows = 60
elif a.topo == "ring20":
    net, G = ring(20, port_factory=port, chords=6, chord_seed=a.seed); nflows = 120
else:
    net, G = zonal(zones=6, hosts_per_zone=4, port_factory=port); nflows = 60
configure(net, a.arch)
if a.regulator == "interleaved" and a.ir_grouping == "port":
    net.ir_grouping = "port"   # certifier uses the 802.1Q-2022 grouping (8.6.5.6)
random_flows(net, G, nflows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.1)
snap_frames(net)
assert certify(net).accepted, "snapped set not certified"

cands = []
n_joint_fail = 0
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
        n_joint_fail += 1      # without regulators: plan_mixed checks each union alone, not the joint fixed point
        continue
    cands.append((not oneshot_versioned_ok(base, cur, tgt), len(intr) > 0, e, base, cur, tgt, steps, intr))
assert cands, "no restore scenario"
cands.sort(key=lambda c: (not c[0], not c[1]))          # prefer: one-shot unsafe, then with interruptions
oneshot_unsafe, _, e, base, cur, tgt, steps, intr = cands[0]
moving = [k for k in cur if cur[k] != tgt[k]]
unions = plan_unions(base, cur, tgt, steps)
sep = separation_time_decrease(unions, a.eta)
Delta = sep["Delta"]
drain = max(max(certify(u.copy()).flow_bounds.values()) for u in unions)   # largest bound of a single configuration
bound = {}
pcerts = plan_certs([u.copy() for u in unions], radius=1)
useq = union_flow_bounds(pcerts)
for c in pcerts:
    for n, v in c.flow_bounds.items():
        k = n.split("#")[0]
        bound[k] = max(bound.get(k, 0.0), v)
order = None
if len(nodes_to_update(cur, tgt)) <= 7:
    order = (plan_sequence(base, cur, tgt) or [None])[0]
order = order or sorted(nodes_to_update(cur, tgt))
print(a.topo, "seed", a.seed, "edge", e, "moving", len(moving), "interrupted", len(intr), "oneshot unsafe", oneshot_unsafe,
      "Delta ms", round(Delta * 1e3, 3), flush=True)

arms = [("certified", "versioned", steps, None, Delta, a.eta),
        *([] if TFA else [("noslack", "versioned", steps, None, Delta, 0.0),
                          ("noslack_samesrc", "versioned", steps, None, Delta, 0.0)]),
        ("nosep", "versioned", steps, None, 0.0, a.eta),
        ("drain", "versioned", steps, None, drain, a.eta),
        ("oneshot", "versioned", [("mbb", k) for k in moving], None, 0.0, a.eta),
        ("unversioned", "unversioned", [], order, Delta, a.eta)]
if TFA:
    arms = [(x[0], x[1], x[2], x[3], x[4], 0.0) for x in arms]   # no regulators, no graded rates
tag = f"e15_{a.topo}_s{a.seed}_{'ir' if a.regulator == 'interleaved' else 'pf'}{'_sync' if a.sync else ''}"
if a.regulator == "interleaved":
    tag += "_ijk" if a.ir_grouping == "ijk" else "_port"
tag += sfx
if a.arms:
    arms = [x for x in arms if x[0] in a.arms.split(",")]
for arm, mode, st, nodeord, dt, eta in arms:
    n_steps = len(st) if mode == "versioned" else len(nodeord)
    t0 = 0.05; sim = t0 + n_steps * dt + 0.05
    wd = ROOT / "results" / a.wdroot / f"{tag}_{arm}"
    for f in base.flows.values():
        f.path = list(cur[f.name])
    if a.reuse:
        ini = (wd / "omnetpp.ini").read_text()
        sca = next((wd / "results").glob("*.sca"))
    else:
        export_transition(base, cur, tgt, wd, mode, st, t0, dt, sim, seed=a.seed, be_rate=a.be_rate, node_order=nodeord,
                          sync=a.sync, eta_hop=eta, regulator=a.regulator, ir_grouping=a.ir_grouping,
                          src_eta=a.eta if arm == "noslack_samesrc" else None)
        ini = (wd / "omnetpp.ini").read_text()
        ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                          "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                          "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
        (wd / "omnetpp.ini").write_text(ini)
        sca = run_inet(wd, sim)
    names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    meas = {}
    for h, i, stat, v in re.findall(r'^scalar \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:(max|count) (\S+)', sca.read_text(), re.M):
        nm = names.get((h, int(i)))
        if nm:
            meas.setdefault(nm, {})[stat] = float(v)
    rows = [(k, meas.get(k, {}).get("max", float("nan")), f.deadline, bound[k]) for k, f in base.flows.items() if meas.get(k, {}).get("count")]
    # transition window: packets sent from the first step to the last step plus the certified Delta
    vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
    vid = {}
    for ln in vec:
        mm = re.match(r'vector (\d+) \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
        if mm and (mm.group(2), int(mm.group(3))) in names:
            vid[mm.group(1)] = names[(mm.group(2), int(mm.group(3)))]
    t_end = t0 + max(n_steps - 1, 0) * dt + Delta
    win = {}
    arr = {}
    for ln in vec:
        pp = ln.split()
        if len(pp) == 4 and pp[0] in vid:
            t, d = float(pp[2]), float(pp[3])
            arr.setdefault(vid[pp[0]], []).append((t, d))
            if t0 <= t - d <= t_end:
                k = vid[pp[0]]; win[k] = max(win.get(k, 0.0), d)
    wrows = [(k, m, base.flows[k].deadline, bound[k]) for k, m in win.items() if k in base.flows]
    res = {"arch": a.arch, "joint_inadmissible_skipped": n_joint_fail, "topo": a.topo, "seed": a.seed, "regulator": a.regulator, "ir_grouping": a.ir_grouping, "sync": a.sync, "eta": a.eta, "arm": arm,
           "edge": list(e), "moving": len(moving), "interrupted": len(intr), "oneshot_unsafe": oneshot_unsafe,
           "steps": n_steps, "Delta_ms": Delta * 1e3, "drain_ms": drain * 1e3, "dt_ms": dt * 1e3, "flows": len(rows),
           "misses": sum(m > d for _, m, d, _ in rows),
           "over_bound": sum(m > b * (1 + 1e-9) for _, m, _, b in rows),
           "max_over_deadline": max(m / d for _, m, d, _ in rows),
           "max_over_bound": max(m / b for _, m, _, b in rows),
           "moving_max_over_bound": max((m / b for k, m, _, b in rows if k in moving), default=0.0),
           "moving_max_over_deadline": max((m / d for k, m, d, _ in rows if k in moving), default=0.0),
           "window_s": [t0, t_end], "window_over_bound": sum(m > b * (1 + 1e-9) for _, m, _, b in wrows),
           "window_misses": sum(m > d for _, m, d, _ in wrows),
           "window_max_over_bound": max((m / b for _, m, _, b in wrows), default=None),
           "window_moving_max_over_bound": max((m / b for k, m, _, b in wrows if k in moving), default=None)}
    if arm == "certified":
        res.update(per_packet(arr, useq, [t0 + j * dt for j in range(n_steps)], 0.0, Delta,
                              {k: f.deadline for k, f in base.flows.items()}))
    print(json.dumps(res), flush=True)
    with open(a.out, "a") as fh:
        fh.write(json.dumps(res) + "\n")
