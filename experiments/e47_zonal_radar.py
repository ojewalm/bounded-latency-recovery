"""E47: the zonal example of the Introduction.

Zonal topology as in E15 (six zone switches s0..s5 in a ring, each linked to
the central switches s6 and s7). A front radar streams from host h0_0 at the
front zone switch s0 to the central computer h6_0 on s6. 60 random class A
flows load the network (as in E15/E16, deadlines 200/400/800 us by importance).
The link s0 - s6 fails; the fallback moves the radar to a backup path. Chosen
radar parameters (not from a standard): 20 Mb/s, 1500-byte frames, one frame
of burst, highest importance, end-to-end deadline 1 ms, i.e., a small part of
a braking reaction budget of tens of milliseconds.
Reports: whether the radar is re-placed or shed, its bound in the fallback
state alone and its plan bound, Delta, the drain wait, the interruption
T_det + Delta (T_inst = 0), and, in INET (TAS+SP, TAS+CBS), the maximum
observed delay of the radar after its restart and of every packet against the
bound of its union."""
import argparse, copy, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from perpacket import per_packet, union_flow_bounds
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import snap_frames
from certnet.inet_transition import export_transition
from certnet.model import Flow
from certnet.nc_tsn import certify, plan_certs
from certnet.topology import configure, default_port, random_flows, zonal
from certnet.transition import certified_separation, separation_time_decrease

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--rdl", type=float, default=1e-3)
ap.add_argument("--rrate", type=float, default=20e6)
ap.add_argument("--tdet", type=float, default=1e-3)
ap.add_argument("--inet", action="store_true")
a = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ETA = 0.01 if a.arch == "tas_ats" else 0.0
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = zonal(zones=6, hosts_per_zone=4, port_factory=port)
configure(net, a.arch)
if a.arch == "tas_ats":
    net.ir_grouping = "port"
L = 12000.0
net.flows["radar"] = Flow("radar", "A", ["h0_0", "s0", "s6", "h6_0"], a.rrate, L, L, L, regulation="LRQ",
                          deadline=a.rdl, priority=3)
assert certify(net).accepted
random_flows(net, G, 60, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
snap_frames(net)
c0 = certify(net); assert c0.accepted
e = ("s0", "s6")
fb = compute_fallback(net, G, e)
affected = list(fb.affected); replaced = [k for k in affected if k not in fb.shed]
Y = apply_failure(net, e); Y.flows = {}
for k, p in fb.paths.items():
    g = copy.copy(net.flows[k]); g.path = list(p); Y.flows[k] = g
X = net.copy()
unions = [X, Y]
ok = certified_separation([u.copy() for u in unions], ETA) is not None
Delta = separation_time_decrease([u.copy() for u in unions], ETA)["Delta"]
pc = plan_certs([u.copy() for u in unions], radius=1)
useq = union_flow_bounds(pc)
single = [certify(u.copy()) for u in unions]
drain = max(max(c.flow_bounds.values()) for c in single)
res = {"arch": a.arch, "seed": a.seed, "flows": len(net.flows), "affected": len(affected), "shed": len(fb.shed),
       "radar_shed": "radar" in fb.shed, "radar_path_before": net.flows["radar"].path,
       "radar_path_after": fb.paths.get("radar"), "radar_deadline_us": a.rdl * 1e6,
       "radar_bound_X_us": c0.flow_bounds["radar"] * 1e6,
       "radar_bound_Y_alone_us": single[1].flow_bounds.get("radar", 0) * 1e6,
       "radar_plan_bound_us": max(b.get("radar", 0) for b in useq) * 1e6,
       "plan_ok": ok, "Delta_ms": Delta * 1e3, "drain_ms": drain * 1e3,
       "interruption_ms": (a.tdet + Delta) * 1e3}
print(json.dumps(res), flush=True)
if a.inet and a.arch != "tas_ats" and not res["radar_shed"]:
    t_fail = 0.03; t0 = t_fail + a.tdet
    steps = [("stop", affected), ("start", replaced)]
    times = [t0, t0 + Delta]
    sim = times[-1] + 0.03
    wd = ROOT / "results" / "e47" / f"{a.arch}_s{a.seed}"
    export_transition(net.copy(), {k: list(f.path) for k, f in net.flows.items()},
                      {k: (list(fb.paths[k]) if k in fb.paths else list(f.path)) for k, f in net.flows.items()},
                      wd, "versioned", steps, t0, Delta, sim, seed=a.seed, be_rate=100e6, sync=False,
                      eta_hop=0.0, regulator="per-flow", initially_stopped=[], fail=(t_fail, e), times=times)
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
            arr.setdefault(vid[pp[0]].split("#")[0].rstrip("'"), []).append((float(pp[2]), float(pp[3])))
    rafter = [d for t, d in arr.get("radar", []) if t - d >= times[-1]]
    rb = useq[-1]["radar"]
    res.update(inet=True, radar_received_after=len(rafter), radar_max_after_us=max(rafter, default=0) * 1e6,
               radar_over_plan_bound=max(rafter, default=0) / rb, radar_over_deadline=max(rafter, default=0) / a.rdl)
    # as E16: [Y0, U_1 (stop: X), U_2 (start: Y), final Y]
    res.update(per_packet(arr, [useq[0], useq[0], useq[1], useq[1]], times, 0.0, Delta,
                          {k: f.deadline for k, f in net.flows.items()}))
    print(json.dumps(res), flush=True)
with open(ROOT / "results" / "e47_zonal_radar.jsonl", "a") as fh:
    fh.write(json.dumps(res) + "\n")
