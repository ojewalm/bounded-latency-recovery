"""E44: a constructed fail-stop recovery in which restarting traffic too early
breaks the bound of the configuration it is admitted in.

Switches s0 - s1 - s2, s1 - s3, s2 - s3 (s3 is a zone reached directly from
s1 and, as a backup, through s2).
  g   h0_0 -> s0 -> s1 -> s2 -> h2_0         heavy periodic flow
  c_m h0_m -> s0 -> s1 -> s3 -> h3_0         cross flows, one burst of k frames each
  v   h1_0 -> s1 -> s3 -> h3_1               victim, backup s1 -> s2 -> s3
  z   h2_1 -> s2 -> s1 -> s3 -> h3_2         small flow, backup s2 -> s3
Shortly after the cross bursts, link s1 - s3 fails. The packets of g that
waited behind the bursts at s0 -> s1 are still draining when the controller
acts. The fallback and repair are those of the system (compute_fallback,
greedy_capped). The cross flows have tight deadlines and are shed; z moves to
s2 -> s3. In TAS+CBS, v is shed by the fallback and re-admitted by the repair,
which raises the idle slope of s1 -> s2 or s2 -> s3; the recovery plan is then
stop, start z, raise slopes, start v, and the union of v is no neighbour of
the pre-failure state. In TAS+SP, v is rerouted by the fallback with z.
Arms: certified (steps Delta apart), nosep (all steps at once), drain (steps
the largest end-to-end bound of a single configuration of the plan apart).
Per packet of v: delay against the bound of its union U(sigma), the bound of
the configuration it is admitted in, and its deadline."""
import argparse, copy, json, random, re, sys
from pathlib import Path
import networkx as nx
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from perpacket import per_packet, union_flow_bounds
from certnet.engine import _joint_ok, greedy_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import payload_bytes, snap_frames, wire_bits
from certnet.inet_transition import export_transition
from certnet.model import Flow, Network
from certnet.nc_tsn import certify, plan_certs
from certnet.scoped import PathCache
from certnet.topology import configure, default_port
from certnet.transition import certified_separation, separation_time_decrease

ap = argparse.ArgumentParser()
ap.add_argument("--arch", default="tas_cbs", choices=["tas_sp", "tas_cbs"])
ap.add_argument("--k", type=int, default=80, help="frames per cross burst")
ap.add_argument("--fanin", type=int, default=3)
ap.add_argument("--grate", type=float, default=300e6)
ap.add_argument("--vrate", type=float, default=50e6)
ap.add_argument("--vdl", type=float, default=None, help="deadline of v (s); default: between its fallback and repair bounds")
ap.add_argument("--tdet", type=float, default=1e-3)
ap.add_argument("--lead", type=float, default=0.5e-3, help="failure this long after the cross bursts start (s)")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--kraise", type=int, default=4)
ap.add_argument("--arms", default="certified,nosep,drain")
ap.add_argument("--wdroot", default="e44")
ap.add_argument("--out", default=None)
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()
out = a.out or str(ROOT / "results" / f"e44_failure_construct_{a.arch}.jsonl")
M = 1e6
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
G = nx.Graph()
for u, v in [("s0", "s1"), ("s1", "s2"), ("s1", "s3"), ("s2", "s3")]:
    G.add_edge(u, v)
F = a.fanin
hosts = ["h0_0", "h1_0", "h2_0", "h2_1", "h3_0", "h3_1", "h3_2"] + [f"h0_{m}" for m in range(1, F + 1)]
for h in hosts:
    G.add_edge(h, "s" + h[1])
ports = {}
for u, v in G.edges():
    ports[(u, v)] = port(); ports[(v, u)] = port()
net = Network(ports, hosts=frozenset(hosts))
configure(net, a.arch)
L = 12000.0                                              # 1500-byte frames (bits)
lv = 1600.0                                              # 200-byte frames of v
CF = [f"c{m}" for m in range(1, F + 1)]
net.flows["g"] = Flow("g", "A", ["h0_0", "s0", "s1", "s2", "h2_0"], a.grate, L, L, L, regulation="LB", deadline=1.0, priority=1)
net.flows["z"] = Flow("z", "A", ["h2_1", "s2", "s3", "h3_2"], 1 * M, L, L, L, regulation="LB", deadline=1.0, priority=3)
for m, c in enumerate(CF, start=1):
    net.flows[c] = Flow(c, "A", [f"h0_{m}", "s0", "s1", "s3", "h3_0"], 1 * M, a.k * L, L, L, regulation="LB", deadline=1.0, priority=1)
net.flows["v"] = Flow("v", "A", ["h1_0", "s1", "s3", "h3_1"], a.vrate, lv, lv, lv, regulation="LB", deadline=1.0, priority=2)
snap_frames(net)
c0 = certify(net); assert c0.accepted, "pre-failure state not admissible"
# deadlines: cross flows just above their pre-failure bound (no room on the
# longer backup path); v between its backup bound before and after a raise
for c in CF:
    net.flows[c].deadline = 1.001 * c0.flow_bounds[c]
e = ("s1", "s3")
if a.vdl is not None:
    net.flows["v"].deadline = a.vdl
# z (unaffected, on the backup link s2 -> s3) has a deadline that leaves room
# for v but not for a cross burst: the fallback then sheds the cross flows
st0 = apply_failure(net, e); st0.flows = {k: copy.copy(f) for k, f in net.flows.items() if k not in CF}
st0.flows["v"].path = ["h1_0", "s1", "s2", "s3", "h3_1"]
zb = max(c.flow_bounds["z"] for c in plan_certs([net.copy(), st0], radius=1))
net.flows["z"].deadline = 1.05 * zb
assert certify(net).accepted

fb = compute_fallback(net, G, e)
st = apply_failure(net, e); st.flows = {}
for k, p in fb.paths.items():
    g_ = copy.copy(net.flows[k]); g_.path = list(p); st.flows[k] = g_
cat = {k: net.flows[k] for k in fb.shed}
rep = greedy_capped(st, list(fb.shed), cat, PathCache(G, e), a.kraise)
if not _joint_ok(st, rep):
    rep = st.copy()
readm = [k for k in fb.shed if k in rep.flows]
raised = [(l, rep.ports[l].idle_slope["A"]) for l in rep.ports if rep.ports[l].idle_slope["A"] > st.ports[l].idle_slope["A"] + 1e-6]
if a.arch == "tas_sp":
    raised = []
affected = list(fb.affected)
replaced = [k for k in affected if k not in fb.shed]
print("affected", affected, "shed", fb.shed, "replaced", replaced, "readmitted", readm, "raised", raised, flush=True)
cur = {k: list(f.path) for k, f in net.flows.items()}
tgt = {k: (list(rep.flows[k].path) if k in rep.flows else list(cur[k])) for k in net.flows}
X = net.copy()
Yfb = net.copy(); Yfb.flows = {k: copy.copy(f) for k, f in st.flows.items()}
Yrep = net.copy(); Yrep.flows = {k: copy.copy(f) for k, f in rep.flows.items()}
for l, s in raised:
    Yrep.ports[l].idle_slope["A"] = s
unions = [X, Yfb, Yfb, Yrep] if raised else ([X, Yfb, Yrep] if readm else [X, Yfb])
assert certified_separation(unions, 0.0) is not None, "plan not admissible"
Delta = separation_time_decrease(unions, 0.0)["Delta"]
pcerts = plan_certs([u.copy() for u in unions], radius=1)
useq = union_flow_bounds(pcerts)
single = [certify(u.copy()) for u in unions]
drain = max(max(c.flow_bounds.values()) for c in single)     # largest bound of a single configuration
steps = [("stop", affected), ("start", replaced)] + ([("slopes", raised)] if raised else []) + ([("start", readm)] if readm else [])
v_cfg = max(c.flow_bounds.get("v", 0.0) for c in single[1:])  # bound of v in the configuration it is admitted in
v_plan = max(b.get("v", 0.0) for b in useq[1:])
print("Delta ms", round(Delta * 1e3, 3), "drain ms", round(drain * 1e3, 3), "v deadline us", round(net.flows["v"].deadline * 1e6, 1),
      "v config bound us", round(v_cfg * 1e6, 1), "v plan bound us", round(v_plan * 1e6, 1), "steps", len(steps), flush=True)
if a.dry:
    raise SystemExit
t_burst = 0.02
t_fail = t_burst + a.lead
t0 = t_fail + a.tdet
arms = {"certified": Delta, "nosep": 0.0, "drain": drain}
for arm in a.arms.split(","):
    dt = arms[arm]
    times = [t0 + j * dt for j in range(len(steps))]
    sim = times[-1] + 0.03
    wd = ROOT / "results" / a.wdroot / f"{a.arch}_k{a.k}_g{a.grate/M:g}_v{a.vrate/M:g}_s{a.seed}_{arm}"
    phases = {}
    for c in CF:
        f = net.flows[c]
        interval = round(f.burst / f.max_packet) * wire_bits(payload_bytes(f.max_packet)) / f.rate
        phases[c] = t_burst / interval
    export_transition(net.copy(), cur, tgt, wd, "versioned", steps, t0, dt, sim, seed=a.seed, be_rate=0.0,
                      sync=False, eta_hop=0.0, regulator="per-flow", initially_stopped=[], fail=(t_fail, e),
                      times=times, phases=phases)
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
    vafter = [d for t, d in arr.get("v", []) if t - d >= t0]
    res = {"arch": a.arch, "arm": arm, "k": a.k, "grate": a.grate, "vrate": a.vrate, "seed": a.seed,
           "affected": affected, "shed": list(fb.shed), "readmitted": readm, "raised": len(raised), "steps": len(steps),
           "Delta_ms": Delta * 1e3, "drain_ms": drain * 1e3, "dt_ms": dt * 1e3,
           "v_deadline_us": net.flows["v"].deadline * 1e6, "v_config_bound_us": v_cfg * 1e6, "v_plan_bound_us": v_plan * 1e6,
           "v_received_after_recovery": len(vafter), "v_max_us": max(vafter, default=0.0) * 1e6,
           "v_over_config_bound": max(vafter, default=0.0) / v_cfg, "v_over_plan_bound": max(vafter, default=0.0) / v_plan, "v_over_deadline": max(vafter, default=0.0) / net.flows["v"].deadline}
    nst = len(steps)
    if arm == "certified":
        res.update(per_packet(arr, [useq[0]] + useq[:nst] + [useq[-1]], times, 0.0, Delta,
                              {k: f.deadline for k, f in net.flows.items()}))
    print(json.dumps(res), flush=True)
    with open(out, "a") as fh:
        fh.write(json.dumps(res) + "\n")
