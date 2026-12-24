"""E46: a constructed restoration in which steps the drain wait apart break the
bound of the configuration that the victim is admitted in.

J chains j merge at S3 -> S4 (L3). Chain j has switches A_j, B_j:
  x_jm  C_jm -> A_j -> B_j -> DC_jm         cross flows, one burst of k frames each
  z_j   Z_j  -> A_j -> B_j -> S3 -> DZ_j    shares A_j->B_j with the x_jm and B_j->S3 with y_j
  y_j   Y_j  -> B_j -> S3 -> S4 -> DY_j     shares B_j->S3 with z_j and L3 with v
  v     V    -> S3 -> S4 -> DV              victim, started by the second step
Plan: step 1 stops the cross flows just after their bursts; step 2 starts v.
The bursts delay z_j; the bunched packets of z_j delay y_j; the bunched
packets of the y_j reach L3 together, from J input ports, later than the
largest single bound of the plan after step 1, because each flow covers only
its own part of this chain. With steps the drain wait apart (the largest
end-to-end bound of any single configuration of the plan), v meets these
bunches, which its bound in the final configuration ignores.
Arms: drain (steps the drain wait apart), certified (steps Delta apart)."""
import argparse, json, re, sys
from pathlib import Path
import networkx as nx
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from certnet.inet_export import snap_frames
from certnet.inet_transition import export_transition
from certnet.model import Flow, Network
from certnet.nc_tsn import certify, plan_certs
from certnet.topology import configure, default_port
from certnet.transition import separation_time, separation_time_decrease

ap = argparse.ArgumentParser()
ap.add_argument("--arch", default="tas_sp", choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--chains", type=int, default=2)
ap.add_argument("--victim", default="L3", choices=["L3", "L2"], help="L2: v joins z_0 at B_0 -> S3 (one generation, no y)")
ap.add_argument("--fanin", type=int, default=6)
ap.add_argument("--k", type=int, default=80, help="frames per cross burst")
ap.add_argument("--rz", type=float, default=0.45, help="rate of z, fraction of the link rate")
ap.add_argument("--ry", type=float, default=0.45)
ap.add_argument("--rv", type=float, default=0.4)
ap.add_argument("--lv", type=float, default=1600.0, help="frame of v (bits)")
ap.add_argument("--eta", type=float, default=0.01, help="TAS+ATS: rate slack per hop")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--arms", default="drain,certified")
ap.add_argument("--wdroot", default="e46")
ap.add_argument("--out", default=None)
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()
out = a.out or str(ROOT / "results" / f"e46_drain_cascade_{a.arch}.jsonl")
G = nx.Graph()
J, F = a.chains, a.fanin
att = {"V": "S3" if a.victim == "L3" else "B0", "DV": "S4" if a.victim == "L3" else "S3"}
G.add_edge("S3", "S4")
for j in range(J):
    G.add_edge(f"A{j}", f"B{j}"); G.add_edge(f"B{j}", "S3")
    att.update({f"C{j}_{m}": f"A{j}" for m in range(F)}); att.update({f"DC{j}_{m}": f"B{j}" for m in range(F)})
    att.update({f"Z{j}": f"A{j}", f"DZ{j}": "S3", f"Y{j}": f"B{j}", f"DY{j}": "S4"})
for h, s_ in att.items():
    G.add_edge(h, s_)
ports = {}
for u, v in G.edges():
    ports[(u, v)] = default_port(cdt=(0.0, 0.0), be=wire_be()); ports[(v, u)] = default_port(cdt=(0.0, 0.0), be=wire_be())
L = 12000.0
X = [f"x{j}_{m}" for j in range(J) for m in range(F)]
CH = [f"z{j}" for j in range(J)] + ([f"y{j}" for j in range(J)] if a.victim == "L3" else [])


def model(names):
    n = Network({l: p for l, p in ports.items()}, hosts=frozenset(att))
    configure(n, a.arch)
    c = next(iter(n.ports.values())).capacity
    serv = n.ports[("S3", "S4")].idle_slope["A"] if a.arch == "tas_cbs" else c
    vp = ["V", "S3", "S4", "DV"] if a.victim == "L3" else ["V", "B0", "S3", "DV"]
    fl = {"v": Flow("v", "A", vp, a.rv * serv, a.lv, a.lv, a.lv, regulation="LB", deadline=1.0)}
    for j in range(J):
        for m in range(F):
            fl[f"x{j}_{m}"] = Flow(f"x{j}_{m}", "A", [f"C{j}_{m}", f"A{j}", f"B{j}", f"DC{j}_{m}"], 1e6, a.k * L, L, L, regulation="LB", deadline=1.0)
        fl[f"z{j}"] = Flow(f"z{j}", "A", [f"Z{j}", f"A{j}", f"B{j}", "S3", f"DZ{j}"], a.rz * serv, L, L, L, regulation="LB", deadline=1.0)
        fl[f"y{j}"] = Flow(f"y{j}", "A", [f"Y{j}", f"B{j}", "S3", "S4", f"DY{j}"], a.ry * serv, L, L, L, regulation="LB", deadline=1.0)
    for k in names:
        n.flows[k] = fl[k]
    snap_frames(n)
    return n


Y0 = model(X + CH); Y2 = model(CH + ["v"])
full = model(X + CH + ["v"])
seq = [Y0, Y0, Y2, Y2]                    # Y0, stop union (= Y0), start union (Y1 u Y2 = Y2), final
eta = a.eta if a.arch == "tas_ats" else 0.0
cs = [certify(u.copy()) for u in seq]
assert all(c.accepted for c in cs), "a configuration of the plan is not admissible"
pc = plan_certs([u.copy() for u in seq], radius=1)
assert all(c.accepted for c in pc), "plan not admissible"
drain = max(max(c.flow_bounds.values()) for c in cs)
Delta = (separation_time_decrease if a.arch == "tas_ats" else separation_time)([u.copy() for u in seq], eta)["Delta"]
v_cfg = cs[2].flow_bounds["v"]            # bound of v in {z, y, v}: its configuration and the two-regime union
v_plan = max(c.flow_bounds.get("v", 0.0) for c in pc)
b0 = cs[0].flow_bounds
info = {"drain_ms": drain * 1e3, "Delta_ms": Delta * 1e3, "v_cfg_us": v_cfg * 1e6, "v_plan_us": v_plan * 1e6,
        "D_x_ms": b0["x0_0"] * 1e3, "D_z_ms": b0["z0"] * 1e3, "D_y_ms": b0.get("y0", 0.0) * 1e3,
        "D_z_Y2_us": cs[2].flow_bounds["z0"] * 1e6, "D_y_Y2_us": cs[2].flow_bounds.get("y0", 0.0) * 1e6}
print(json.dumps({k: round(v, 3) for k, v in info.items()}), flush=True)
if a.dry:
    raise SystemExit
xfr = next(iter(Y0.flows.values()))
t_burst = 0.02
t1 = t_burst + 1e-6                       # the cross hosts have produced their bursts; step 1 stops them
cur = {k: list(f.path) for k, f in full.flows.items()}


def wdir(arm):
    return ROOT / "results" / a.wdroot / f"{a.arch}_{a.victim}_J{J}_F{F}_k{a.k}_z{a.rz:g}_y{a.ry:g}_v{a.rv:g}_s{a.seed}_{arm}"


def arrivals(wd, ini):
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
    return arr


def stoehrmann_waits():
    """Stop-service wait of Stoehrmann & Ernst (OJCOMS 2025, Sec. IV-C2): the time for the
    packets of the stopped streams to leave the network, "calculated based on the number of
    remaining packets and the network transit time". Measured on the drain run, which is
    identical up to its second step: 'oracle' is the exact time the last packet of a stopped
    stream leaves; 'formula' is (remaining packets) x (frame time) + (no-load transit time)."""
    wd = wdir("drain")
    arr = arrivals(wd, (wd / "omnetpp.ini").read_text())
    xs = [(t, d) for m in X for (t, d) in arr.get(m, [])]
    assert xs and all(t - d < t1 for t, d in xs), "a stopped stream sent after the stop step"
    last = max(t for t, d in xs)
    n_rem = sum(1 for t, d in xs if t > t1)
    c = next(iter(full.ports.values())).capacity
    tf = wire_bits(payload_bytes(L)) / c
    hops = max(len(full.flows[m].path) - 1 for m in X)
    return {"oracle": last - t1, "formula": n_rem * tf + hops * tf, "n_rem": n_rem}


from certnet.inet_export import payload_bytes, wire_bits
stw = {}
for arm in a.arms.split(","):
    if arm.startswith("stoe") and not stw:
        stw = stoehrmann_waits()          # needs the drain run, identical up to its second step
    dt = {"drain": drain, "certified": Delta, "stoe_oracle": stw.get("oracle"), "stoe_formula": stw.get("formula")}[arm]
    t2 = t1 + dt
    sim = t2 + 4 * drain + 0.01
    steps = [("stop", X), ("start", "v")]
    phases = {}
    for m in X:
        f = full.flows[m]
        from certnet.inet_export import payload_bytes, wire_bits
        interval = round(f.burst / f.max_packet) * wire_bits(payload_bytes(f.max_packet)) / f.rate
        interval /= (1 - eta) ** max(len(q) - 2 for q in [f.path])   # graded source period (export_transition, A7)
        phases[m] = t_burst / interval
    wd = wdir(arm)
    export_transition(full.copy(), cur, cur, wd, "versioned", steps, t1, dt, sim, seed=a.seed, be_rate=0.0,
                      sync=False, eta_hop=eta, regulator="per-flow", initially_stopped=["v"],
                      times=[t1, t2], phases=phases)
    ini = (wd / "omnetpp.ini").read_text()
    ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                      "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                      "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
    (wd / "omnetpp.ini").write_text(ini)
    run_inet(wd, sim)
    arr = arrivals(wd, ini)
    vd = [d for t, d in arr.get("v", [])]
    mx = lambda k: max((d for _, d in arr.get(k, [])), default=0.0)
    res = {"arch": a.arch, "arm": arm, "victim": a.victim, "chains": J, "fanin": F, "k": a.k, "rz": a.rz, "ry": a.ry, "rv": a.rv, "seed": a.seed,
           **{k: round(v, 3) for k, v in info.items()}, "dt_ms": dt * 1e3, "stoe_n_rem": stw.get("n_rem"), "v_received": len(vd),
           "v_max_us": max(vd, default=0.0) * 1e6, "v_over_cfg": max(vd, default=0.0) / v_cfg,
           "v_over_plan": max(vd, default=0.0) / v_plan,
           "z_max_ms": mx("z0") * 1e3, "y_max_ms": max((mx(f"y{j}") for j in range(J)), default=0.0) * 1e3, "x_max_ms": max(mx(m) for m in X) * 1e3,
           "y_last_late_ms": (max((t for t, d in arr.get("y0", []) if d > 2 * cs[2].flow_bounds["y0"]), default=t1) - t1) * 1e3,
           "v_first_late_ms": (min((t for t, d in arr.get("v", []) if d > v_cfg), default=t1) - t1) * 1e3}
    print(json.dumps(res), flush=True)
    with open(out, "a") as fh:
        fh.write(json.dumps(res) + "\n")
