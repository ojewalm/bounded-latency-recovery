"""E53: a constructed TAS+CBS transition in which class B traffic and an
idle-slope step matter.

Line A0 -> B0 -> S3, all analysed flows in class B:
  x_m  C_m -> A0 -> B0 -> DC_m    cross flows, one burst of k frames each
  z    Z   -> A0 -> B0 -> S3 -> DZ   shares A0->B0 with the x_m, B0->S3 with v
  v    V   -> B0 -> S3 -> DV        class B victim, started by the last step
Optional class A load a: Q -> A0 -> B0 -> S3 -> DQ at rate ra (fraction of c).
Plan (--plan):
  stop,slope,start: step 1 stops the cross flows just after their bursts, step 2
      changes the idle slopes of A0->B0 and B0->S3 (class B lowered to blo,
      or class A raised to ahi), step 3 starts v.
  stop,slopestart: step 2 changes the slopes and starts v at the same instant.
  stop,start: no slope step (control).
z drains its backlog on A0->B0 at the class B slope minus its rate; lowering
that slope stretches the drain, and z then arrives at B0->S3 bunched at that
slope, where v queues behind it. Steps are the drain wait apart (largest
end-to-end bound of any single configuration of the plan) or Delta apart.
Reported: v's maximum observed delay over its bound in its configuration, in
the union of the last two regimes, and over its plan bound."""
import argparse, json, re, shutil, sys
from pathlib import Path
import networkx as nx
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from certnet.inet_export import payload_bytes, snap_frames, wire_bits
from certnet.inet_transition import export_transition
from certnet.model import Flow, Network
from certnet import nc_tsn as _nc
from certnet.nc_tsn import plan_certs
certify = lambda n: _nc.certify(n)
from certnet.topology import configure, default_port
from certnet.transition import separation_time, slope_union

ap = argparse.ArgumentParser()
ap.add_argument("--fanin", type=int, default=6)
ap.add_argument("--k", type=int, default=80)
ap.add_argument("--a0", type=float, default=0.25, help="initial class A idle slope (fraction of c)")
ap.add_argument("--b0", type=float, default=0.5, help="initial class B idle slope")
ap.add_argument("--blo", type=float, default=0.45, help="class B slope after the slope step")
ap.add_argument("--ahi", type=float, default=None, help="class A slope after the slope step (default: unchanged)")
ap.add_argument("--ra", type=float, default=0.0, help="class A flow rate (fraction of c), 0: none")
ap.add_argument("--rz", type=float, default=0.8, help="rate of z, fraction of b0")
ap.add_argument("--rv", type=float, default=0.05, help="rate of v, fraction of blo")
ap.add_argument("--lv", type=float, default=1600.0)
ap.add_argument("--plan", default="stop,slope,start", choices=["stop,slope,start", "stop,slopestart", "stopslope,start", "stop,start"])
ap.add_argument("--ports", default="both", choices=["both", "up", "down"], help="ports whose slope changes")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--arms", default="drain,certified")
ap.add_argument("--wdroot", default="e53")
ap.add_argument("--out", default=str(ROOT / "results" / "e53_classb_construct_tas_cbs.jsonl"))
ap.add_argument("--keep", action="store_true", help="keep the INET output (default: delete .vec/.sca after parsing)")
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()
ARCH = "tas_cbs"
C = 1e9
F = a.fanin
G = nx.Graph()
att = {"V": "B0", "DV": "S3", "Z": "A0", "DZ": "S3"}
if a.ra > 0:
    att.update({"Q": "A0", "DQ": "S3"})
G.add_edge("A0", "B0"); G.add_edge("B0", "S3")
att.update({f"C{m}": "A0" for m in range(F)}); att.update({f"DC{m}": "B0" for m in range(F)})
for h, s_ in att.items():
    G.add_edge(h, s_)
L = 12000.0
X = [f"x{m}" for m in range(F)]
CHG = {"both": [("A0", "B0"), ("B0", "S3")], "up": [("A0", "B0")], "down": [("B0", "S3")]}[a.ports]
SL0 = {"A": a.a0 * C, "B": a.b0 * C}
SL1 = {"A": (a.ahi if a.ahi is not None else a.a0) * C, "B": a.blo * C}
if a.plan == "stop,start":
    SL1 = dict(SL0)


def port():
    p = default_port(cdt=(0.0, 0.0), be=wire_be())
    p.idle_slope = dict(SL0)
    return p


ports = {}
for u, v in G.edges():
    ports[(u, v)] = port(); ports[(v, u)] = port()


def model(names, slopes):
    n = Network({l: p for l, p in ports.items()}, hosts=frozenset(att))
    configure(n, ARCH)
    n = n.copy()
    if slopes is SL1:
        for l in CHG:
            n.ports[l].idle_slope = dict(SL1)
    fl = {"v": Flow("v", "B", ["V", "B0", "S3", "DV"], a.rv * a.blo * C, a.lv, a.lv, a.lv, regulation="LB", deadline=1.0),
          "z": Flow("z", "B", ["Z", "A0", "B0", "S3", "DZ"], a.rz * a.b0 * C, L, L, L, regulation="LB", deadline=1.0)}
    if a.ra > 0:
        fl["q"] = Flow("q", "A", ["Q", "A0", "B0", "S3", "DQ"], a.ra * C, L, L, L, regulation="LB", deadline=1.0)
    for m in range(F):
        fl[f"x{m}"] = Flow(f"x{m}", "B", [f"C{m}", "A0", "B0", f"DC{m}"], 1e6, a.k * L, L, L, regulation="LB", deadline=1.0)
    for k in names:
        n.flows[k] = fl[k]
    snap_frames(n)
    return n


Q_ = ["q"] if a.ra > 0 else []
Y0 = model(X + ["z"] + Q_, SL0)
Y1 = model(["z"] + Q_, SL0)
Y2 = model(["z"] + Q_, SL1)
Y3 = model(["z", "v"] + Q_, SL1)
if a.plan == "stop,slope,start":
    configs = [Y0, Y1, Y2, Y3]
    seq = [Y0, Y0, slope_union(Y1, Y2), Y3, Y3]
    steps = [("stop", X), ("slopes", [(l, SL1[x], x) for l in CHG for x in "AB" if SL1[x] != SL0[x]]), ("start", "v")]
elif a.plan == "stop,slopestart":
    configs = [Y0, Y1, Y3]
    seq = [Y0, Y0, slope_union(model(["z", "v"] + Q_, SL0), Y3), Y3]
    steps = [("stop", X), ("slopes", [(l, SL1[x], x) for l in CHG for x in "AB" if SL1[x] != SL0[x]]), ("start", "v")]
elif a.plan == "stopslope,start":
    configs = [Y0, Y2, Y3]
    seq = [Y0, slope_union(Y0, model(X + ["z"] + Q_, SL1)), Y3, Y3]
    steps = [("stop", X), ("slopes", [(l, SL1[x], x) for l in CHG for x in "AB" if SL1[x] != SL0[x]]), ("start", "v")]
else:
    configs = [Y0, Y1, Y3]
    seq = [Y0, Y0, Y3, Y3]
    steps = [("stop", X), ("start", "v")]
cs = [certify(u.copy()) for u in configs]
info = {"accepted_cfg": [c.accepted for c in cs]}
us = [certify(u.copy()) for u in seq]
info["accepted_unions"] = [c.accepted for c in us]
if not all(c.accepted for c in cs + us):
    print(json.dumps(info)); raise SystemExit("a configuration or union of the plan is not admissible")
pc = plan_certs([u.copy() for u in seq], radius=1)
if not all(c.accepted for c in pc):
    print(json.dumps(info)); raise SystemExit("plan not admissible")
drain = max(max(c.flow_bounds.values()) for c in cs)
SEP = separation_time([u.copy() for u in seq], 0.0); Delta = SEP["Delta"]
v_cfg = cs[-1].flow_bounds["v"]                       # v in its only configuration
v_two = us[-2].flow_bounds["v"]                       # v in the union of the last two regimes (start or slope+start step)
v_plan = max(c.flow_bounds.get("v", 0.0) for c in pc)
info.update({"drain_ms": drain * 1e3, "Delta_ms": Delta * 1e3, "v_cfg_us": v_cfg * 1e6, "v_two_us": v_two * 1e6,
             "v_plan_us": v_plan * 1e6, "plan_over_cfg": v_plan / v_cfg,
             "D_z_Y0_ms": cs[0].flow_bounds["z"] * 1e3, "D_x_Y0_ms": cs[0].flow_bounds["x0"] * 1e3,
             "D_z_Y3_us": cs[-1].flow_bounds["z"] * 1e6, "sep_D_ms": SEP["D"] * 1e3, "sep_W_ms": SEP["W_max"] * 1e3,
             "classB_conditions": SEP["classB_conditions"]})
print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in info.items()}), flush=True)
if a.dry:
    raise SystemExit
full = model(X + ["z", "v"] + Q_, SL0)
t_burst = 0.02
t1 = t_burst + 1e-6
cur = {k: list(f.path) for k, f in full.flows.items()}
for arm in a.arms.split(","):
    dt = {"drain": drain, "certified": Delta}[arm]
    if a.plan == "stop,slopestart":
        times = [t1, t1 + dt, t1 + dt]
    elif a.plan == "stopslope,start":
        times = [t1, t1, t1 + dt]
    elif a.plan == "stop,slope,start":
        times = [t1, t1 + dt, t1 + 2 * dt]
    else:
        times = [t1, t1 + dt]
    sim = times[-1] + 4 * drain + 0.01
    phases = {}
    for m in X:
        f = full.flows[m]
        interval = round(f.burst / f.max_packet) * wire_bits(payload_bytes(f.max_packet)) / f.rate
        phases[m] = t_burst / interval
    tag = (f"F{F}_k{a.k}_a{a.a0:g}-{a.ahi if a.ahi is not None else a.a0:g}_b{a.b0:g}-{a.blo:g}_ra{a.ra:g}_z{a.rz:g}_v{a.rv:g}"
           f"_{a.plan.replace(',', '-')}_{a.ports}_s{a.seed}_{arm}")
    wd = ROOT / "results" / a.wdroot / tag
    export_transition(full.copy(), cur, cur, wd, "versioned", steps, t1, dt, sim, seed=a.seed, be_rate=0.0,
                      sync=False, eta_hop=0.0, regulator="per-flow", initially_stopped=["v"], times=times, phases=phases)
    ini = (wd / "omnetpp.ini").read_text()
    ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                      "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                      "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
    (wd / "omnetpp.ini").write_text(ini)
    run_inet(wd, sim)
    names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
    vid = {}
    for ln in vec:
        mm = re.match(r'vector (\d+) \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
        if mm and (mm.group(2), int(mm.group(3))) in names:
            vid[mm.group(1)] = names[(mm.group(2), int(mm.group(3)))]
    arr = {}
    for ln in vec:
        pp = ln.split()
        if len(pp) == 4 and pp[0] in vid:
            arr.setdefault(vid[pp[0]], []).append((float(pp[2]), float(pp[3])))
    vd = [d for t, d in arr.get("v", [])]
    mx = lambda k: max((d for _, d in arr.get(k, [])), default=0.0)
    # every flow against its plan bound (largest over the unions that contain it)
    pb = {}
    for c in pc:
        for n_, b in c.flow_bounds.items():
            pb[n_] = max(pb.get(n_, 0.0), b)
    worst_plan = max(((mx(k) / pb[k], k) for k in arr if k in pb), default=(0.0, None))
    res = {"arch": ARCH, "arm": arm, "plan": a.plan, "ports": a.ports, "fanin": F, "k": a.k, "a0": a.a0, "ahi": a.ahi,
           "b0": a.b0, "blo": a.blo, "ra": a.ra, "rz": a.rz, "rv": a.rv, "seed": a.seed,
           **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in info.items()}, "dt_ms": dt * 1e3,
           "v_received": len(vd), "v_max_us": max(vd, default=0.0) * 1e6,
           "v_over_cfg": max(vd, default=0.0) / v_cfg, "v_over_two": max(vd, default=0.0) / v_two,
           "v_over_plan": max(vd, default=0.0) / v_plan,
           "z_max_ms": mx("z") * 1e3, "x_max_ms": max(mx(m) for m in X) * 1e3,
           "worst_plan": worst_plan[0], "worst_plan_flow": worst_plan[1],
           "n_over_plan": sum(1 for k in arr if k in pb and mx(k) > pb[k] * (1 + 1e-9))}
    print(json.dumps(res), flush=True)
    with open(a.out, "a") as fh:
        fh.write(json.dumps(res) + "\n")
    if not a.keep:
        shutil.rmtree(wd / "results", ignore_errors=True)
