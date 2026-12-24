"""E51: randomized adversarial search over restoration / recovery / churn
transitions, in INET, without regulators (TAS+SP, TAS+CBS).

Question (reviewers): on random workloads even naive transitions never broke a
bound. How often does the hazard occur under stress?

Generator (scenario index i, architecture arch; rng = random.Random(i), so the
same i draws the same parameters for both architectures; the admitted flow set
differs because admission depends on the architecture):
  topology   ring8 / ring12 / line, each with probability 1/3.
             ring8:  8 switches, chords ~ U{0..3}, hosts/switch ~ U{1,2}, 40..80 requested flows
             ring12: 12 switches, chords ~ U{0..3}, hosts/switch ~ U{1,2}, 60..120 requested flows
             line:   n ~ U{4..8} switches in a line, 2 hosts/switch, 20..50 requested flows
  flows      random host pairs on shortest paths, class A, priority U{1,2,3};
             burst b frames per period, b in {4, 8, 16, 32, 80} uniformly;
             frame L ~ U(1000, 12000) bits; rate ~ U(1,10) or U(10,50) Mb/s (prob 1/2);
             class deadlines {3: 400, 2: 800, 1: 1600} us times max(1, b/4);
             admission (per configuration, nc_tsn.certify) with headroom 0 and
             up to 8 tries per flow: flows are added until admission refuses,
             so the network is at its admission limit.
  scenario   ring: restore / recovery / churn with probability 1/3 each; line: churn.
             restore:  a random switch-to-switch link e whose union-only fallback
                       moves flows; the fallback state Y (each affected flow on the
                       first of its 3 shortest surviving paths that keeps Y
                       admissible alone, else shed) is in force; plan_mixed returns
                       the flows to their original paths (mbb / stop / start).
             recovery: a random switch-to-switch link e fails at t0 - 1 ms (cut in
                       INET); step 1 stops the affected flows, step 2 starts the
                       rerouted ones on their union-only fallback paths.
             churn:    step 1 stops a random 10..40% subset S of the admitted flows;
                       step 2 starts 3..15 new flows N, admitted (per configuration)
                       into X minus S with the same generator parameters.
  phases     random (independent uniform offsets), sync (every source releases
             at t = 0), or step-aligned (prob 1/4, 1/4, 1/2): every source
             releases a full burst 2 us before the first step and every started
             flow releases a burst 1 us after its start step.
  spacing    arms naive (steps 50 us apart), drain (steps apart by the largest
             end-to-end bound of any single configuration or step union of the
             plan, as E15/E46) and delta (steps Delta apart, the separation of the
             plan, only if the plan passes our plan check).
Per packet (sending time s = arrival - delay; Y_k the configuration in force at s):
  (a) cfg:   bound of its flow in Y_k (admission per configuration); for flows
             moved by the plan the larger of that and their bound in the final
             configuration;
  (b) union: the larger of its bound in the two step unions U_k = Y_{k-1} u Y_k
             and U_{k+1} that contain Y_k, each admitted alone (certify);
  (c) plan:  the largest bound of its flow over the plan bounds
             (nc_tsn.plan_certs, radius 1) of all unions, and the per-packet
             bound of its own union (perpacket.py) in the delta arm.
INET raw vectors go to a scratch directory and are removed after parsing; the
.ini/.ned/scenario files stay in results/e51/runs/, and the parsed vectors of
any run with a packet over (a), (b) or (c) are kept gzipped there.
"""
import argparse, copy, gzip, itertools, json, os, random, re, shutil, subprocess, sys, time
from pathlib import Path
import networkx as nx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import OPP, INET, wire_be  # noqa: E402
from perpacket import per_packet, union_flow_bounds  # noqa: E402
from certnet.fallback import _frame_floor, apply_failure  # noqa: E402
from certnet.inet_export import payload_bytes, snap_frames, wire_bits  # noqa: E402
from certnet.inet_transition import export_transition  # noqa: E402
from certnet.model import Network  # noqa: E402
from certnet.nc_tsn import certify, plan_certs, _certify  # noqa: E402
from certnet.topology import configure, default_port, random_flows, ring  # noqa: E402
from certnet.transition import _version_union, certified_separation, plan_mixed, plan_unions  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--index", type=int, required=True)
ap.add_argument("--arch", default="tas_sp", choices=["tas_sp", "tas_cbs"])
ap.add_argument("--naive-us", type=float, default=50.0)
ap.add_argument("--max-sim", type=float, default=3.0, help="skip arms whose simulated time exceeds this (s)")
ap.add_argument("--scratch", default=os.environ.get("E51_SCRATCH", "/tmp/e51"))
ap.add_argument("--out", default=None)
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()
OUTD = ROOT / "results" / "e51"
OUTD.mkdir(parents=True, exist_ok=True)
out = a.out or str(OUTD / f"e51_{a.arch}.jsonl")
T0 = time.time()
rng = random.Random(a.index)

# ------------------------------------------------------------------ generator
topo = rng.choice(["ring8", "ring12", "line"])
burst = rng.choice([4, 8, 16, 32, 80])
rate_range = rng.choice([(1e6, 10e6), (10e6, 50e6)])
dl_scale = max(1.0, burst / 4)
DL = {p: v * dl_scale for p, v in {3: 400e-6, 2: 800e-6, 1: 1600e-6}.items()}
phase_mode = rng.choices(["random", "sync", "step"], weights=[1, 1, 2])[0]
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
if topo == "line":
    nsw = rng.randint(4, 8); hps = 2; chords = 0; nreq = rng.randint(20, 50)
    G = nx.Graph()
    for i in range(nsw):
        if i:
            G.add_edge(f"s{i-1}", f"s{i}")
        for k in range(hps):
            G.add_edge(f"h{i}_{k}", f"s{i}")
    ports = {}
    for u, v in G.edges():
        ports[(u, v)] = port(); ports[(v, u)] = port()
    net = Network(ports, hosts=frozenset(n for n in G if n.startswith("h")))
    kind = "churn"
else:
    nsw = 8 if topo == "ring8" else 12
    chords = rng.randint(0, 3); hps = rng.randint(1, 2)
    nreq = rng.randint(40, 80) if topo == "ring8" else rng.randint(60, 120)
    net, G = ring(nsw, hosts_per_switch=hps, port_factory=port, chords=chords, chord_seed=a.index)
    kind = rng.choice(["restore", "recovery", "churn"])
churn_frac = rng.uniform(0.1, 0.4); churn_new = rng.randint(3, 15)
flow_seed = rng.randrange(1 << 30)
configure(net, a.arch)
frng = random.Random(flow_seed)
random_flows(net, G, nreq, frng, rate_range=rate_range, frame_range=(1000, 12000), class_deadlines=DL,
             headroom=0.0, burst_frames=burst, max_tries=8)
snap_frames(net)
assert certify(net).accepted
gen = {"index": a.index, "arch": a.arch, "topo": topo, "switches": nsw, "chords": chords, "hosts_per_switch": hps,
       "requested": nreq, "admitted": len(net.flows), "burst": burst, "rate_range_mbps": [r / 1e6 for r in rate_range],
       "dl_scale": dl_scale, "phase_mode": phase_mode, "kind": kind}


def emit(res):
    res["wall_s"] = round(time.time() - T0, 1)
    print(json.dumps(res), flush=True)
    with open(out, "a") as fh:
        fh.write(json.dumps(res) + "\n")


def union_only_fallback(edge, k_paths=3):
    """Fallback admitted per configuration (no joint check with X), as E46/E49."""
    u, v = edge
    H = G.copy(); H.remove_edge(u, v)
    n = apply_failure(net, edge)
    dead = {(u, v), (v, u)}
    affected = [f.name for f in net.flows.values() if dead & set(f.links())]
    specs = {k: n.flows.pop(k) for k in affected}
    prior = _frame_floor(net)

    def ok(m):
        m2 = m.copy()
        for link, p in m2.ports.items():
            fl = dict(prior.get(link, {}))
            fl["A"] = max(fl.get("A", 0.0), max((f.max_packet for f in m2.flows_on(link, "A")), default=0.0))
            p.frame_floor = fl
        return certify(m2).accepted
    shed = []
    for k in sorted(affected, key=lambda x: (-specs[x].priority, -specs[x].rate)):
        f = specs[k]
        try:
            cands = list(itertools.islice(nx.shortest_simple_paths(H, f.path[0], f.path[-1]), k_paths))
        except nx.NetworkXNoPath:
            cands = []
        for p in cands:
            f.path = list(p); n.flows[k] = f
            if ok(n):
                break
            del n.flows[k]
        else:
            shed.append(k)
    return {k: list(f.path) for k, f in n.flows.items()}, shed, affected


def state(flows_paths, base):
    """Network with the given flow -> path (no versions)."""
    n = base.copy(); n.flows = {}
    for k, p in flows_paths.items():
        g = copy.copy(base.flows[k]); g.path = list(p); n.flows[k] = g
    return n


# ------------------------------------------------------------------ scenario
srng = random.Random(a.index * 7 + 3)
sw_edges = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
initially_stopped, fail_edge = [], None
if kind == "restore":
    srng.shuffle(sw_edges)
    scen = None
    for e in sw_edges:
        fbp, shed, aff = union_only_fallback(e)
        kept = [k for k in net.flows if k not in shed]
        cur = {k: fbp[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: copy.copy(base.flows[k]) for k in kept}
        if not certify(state(cur, base)).accepted:
            continue
        steps, intr, _ = plan_mixed(base, cur, tgt)
        if steps is None:
            continue
        scen = (e, base, cur, tgt, steps); break
    if scen is None:
        emit({**gen, "status": "no_scenario"}); sys.exit(0)
    e, base, cur, tgt, steps = scen
    unions = plan_unions(base, cur, tgt, steps)
    paths = {k: list(v) for k, v in cur.items()}; stopped = set(); configs = [state(paths, base)]
    for act, k in steps:
        if act in ("mbb", "start"):
            paths[k] = list(tgt[k]); stopped.discard(k)
        else:
            stopped.add(k)
        configs.append(state({x: p for x, p in paths.items() if x not in stopped}, base))
    moved = [k for k in cur if cur[k] != tgt[k]]
    gen["edge"] = list(e)
elif kind == "recovery":
    srng.shuffle(sw_edges)
    scen = None
    for e in sw_edges:
        fbp, shed, aff = union_only_fallback(e)
        rer = [k for k in aff if k not in shed]
        if not rer:
            continue
        scen = (e, fbp, shed, aff, rer); break
    if scen is None:
        emit({**gen, "status": "no_scenario"}); sys.exit(0)
    e, fbp, shed, aff, rer = scen
    base = net.copy()
    cur = {k: list(f.path) for k, f in net.flows.items()}
    tgt = {k: (list(fbp[k]) if k in fbp else list(cur[k])) for k in net.flows}
    steps = [("stop", aff), ("start", rer)]
    X = state(cur, base)
    Y1 = state({k: p for k, p in cur.items() if k not in aff}, base)
    Y2 = state({k: tgt[k] for k in fbp}, base)
    configs = [X, Y1, Y2]
    unions = [X, X, Y2, Y2]
    moved = rer
    fail_edge = e
    gen.update({"edge": list(e), "affected": len(aff), "rerouted": len(rer), "shed": len(shed)})
else:   # churn
    names = sorted(net.flows)
    S = srng.sample(names, max(1, round(churn_frac * len(names))))
    netS = net.copy(); netS.flows = {k: copy.copy(f) for k, f in net.flows.items() if k not in S}
    N = random_flows(netS, G, churn_new, random.Random(flow_seed + 1), rate_range=rate_range, frame_range=(1000, 12000),
                     class_deadlines=DL, headroom=0.0, burst_frames=burst, prefix="n", max_tries=8)
    snap_frames(netS)
    if not N or not certify(netS).accepted:
        emit({**gen, "status": "no_new_flow"}); sys.exit(0)
    base = net.copy()
    for k in N:
        base.flows[k] = copy.copy(netS.flows[k])
    cur = {k: list(f.path) for k, f in base.flows.items()}; tgt = dict(cur)
    steps = [("stop", S), ("start", N)]
    X = state({k: cur[k] for k in net.flows}, base)
    Y1 = state({k: cur[k] for k in net.flows if k not in S}, base)
    Y2 = state({k: cur[k] for k in netS.flows}, base)
    configs = [X, Y1, Y2]
    unions = [X, X, Y2, Y2]
    moved = []
    initially_stopped = list(N)
    gen.update({"stopped": len(S), "started": len(N)})
nst = len(steps)
gen.update({"steps": nst, "moved": len(moved)})

# ------------------------------------------------------------------ bounds
def fb_of(bounds, f):
    v = [b for n, b in bounds.items() if n.split("#")[0].rstrip("'") == f]
    return max(v) if v else None


ccfg = [certify(c.copy()) for c in configs]
cuni = [certify(u.copy()) for u in unions]
gen["configs_admitted"] = all(c.accepted for c in ccfg)
gen["unions_admitted_alone"] = all(c.accepted for c in cuni)
cfgb = [c.flow_bounds for c in ccfg]
unib = [c.flow_bounds for c in cuni]
pc = plan_certs([u.copy() for u in unions], radius=1)
plan_ok = all(c.accepted for c in pc)
Delta = certified_separation([u.copy() for u in unions], 0.0) if plan_ok else None
gen["plan_ok"] = plan_ok and Delta is not None
planb, useq = {}, None
if gen["plan_ok"]:
    useq = union_flow_bounds(pc)
    for c in pc:
        for n_, v in c.flow_bounds.items():
            k = n_.split("#")[0].rstrip("'")
            planb[k] = max(planb.get(k, 0.0), v)
drain = max(max(c.flow_bounds.values(), default=0.0) for c in ccfg + cuni if c.accepted)
gen.update({"drain_ms": drain * 1e3, "Delta_ms": None if Delta is None else Delta * 1e3})
if not gen["configs_admitted"]:
    emit({**gen, "status": "config_not_admitted"}); sys.exit(0)
if a.dry:
    print(json.dumps(gen)); sys.exit(0)

# ------------------------------------------------------------------ INET arms
arms = [("naive", a.naive_us * 1e-6), ("drain", drain)] + ([("delta", Delta)] if gen["plan_ok"] else [])
t0 = 0.05
started_at = {}
for j, (act, k) in enumerate(steps):
    if act == "start":
        for x in ([k] if isinstance(k, str) else k):
            started_at[x] = j


def interval_of(f):
    nb = max(1, round(f.burst / f.max_packet))
    return nb * wire_bits(payload_bytes(f.max_packet)) / f.rate


def run(wd, sim):
    env = os.environ.copy()
    env["PATH"] = f"{OPP}/bin:{INET}/bin:" + env["PATH"]
    env["DYLD_LIBRARY_PATH"] = f"{OPP}/lib:{INET}/src:" + env.get("DYLD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{OPP}/lib:{INET}/src:" + env.get("LD_LIBRARY_PATH", "")
    rd = Path(a.scratch) / wd.name
    rd.mkdir(parents=True, exist_ok=True)
    cmd = ["opp_run", "-m", "-u", "Cmdenv", "-c", "General", "-l", str(INET / "src" / "INET"),
           "-n", f"{INET / 'src'}:{wd}", "--cmdenv-express-mode=true", "--result-dir", str(rd), "omnetpp.ini"]
    r = subprocess.run(cmd, cwd=wd, env=env, capture_output=True, text=True)
    (wd / "run.log").write_text(r.stdout[-5000:] + "\n" + r.stderr[-5000:])
    if r.returncode != 0:
        raise RuntimeError(f"INET failed in {wd}")
    return rd


for arm, dt in arms:
    times = [t0 + j * dt for j in range(nst)]
    sim = times[-1] + max(drain, Delta or 0.0, 0.01) + 0.02
    res = {**gen, "status": "ok", "arm": arm, "dt_ms": dt * 1e3, "sim_s": sim}
    if sim > a.max_sim:
        emit({**res, "status": "sim_too_long"}); continue
    phases = None
    if phase_mode == "step":
        phases = {}
        for k, f in base.flows.items():
            T = times[started_at[k]] + 1e-6 if k in started_at else t0 - 2e-6
            iv = interval_of(f)
            phases[k] = (T % iv) / iv
    tag = f"{a.arch}_i{a.index}_{arm}"
    wd = OUTD / "runs" / tag
    b2 = base.copy()
    for f in b2.flows.values():
        f.path = list(cur[f.name])
    export_transition(b2, cur, tgt, wd, "versioned", steps, t0, dt, sim, seed=a.index, be_rate=100e6,
                      sync=(phase_mode == "sync"), eta_hop=0.0, regulator="per-flow", initially_stopped=initially_stopped,
                      fail=(t0 - 1e-3, fail_edge) if fail_edge else None, times=times, phases=phases)
    ini = (wd / "omnetpp.ini").read_text()
    ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                      "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                      "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
    (wd / "omnetpp.ini").write_text(ini)
    rd = run(wd, sim)
    disp = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    vecf = next(rd.glob("*.vec"))
    vid, arr = {}, {}
    with open(vecf) as fh:
        for ln in fh:
            if ln.startswith("vector "):
                m = re.match(r'vector (\d+) \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
                if m and (m.group(2), int(m.group(3))) in disp:
                    vid[m.group(1)] = disp[(m.group(2), int(m.group(3)))]
                continue
            p = ln.split()
            if len(p) == 4 and p[0] in vid:
                arr.setdefault(vid[p[0]], []).append((float(p[2]), float(p[3])))
    worst = {"cfg": (0.0, None), "uni": (0.0, None), "plan": (0.0, None)}
    nviol = {"cfg": 0, "uni": 0, "plan": 0}
    vflows = {"cfg": set(), "uni": set(), "plan": set()}
    npk = 0
    for k, lst in arr.items():
        for t, d in lst:
            s_ = t - d
            j = sum(1 for x in times if x <= s_)          # configuration in force at s
            bc = fb_of(cfgb[j], k) or fb_of(cfgb[max(0, j - 1)], k) or (fb_of(cfgb[min(nst, j + 1)], k))
            if k in moved:
                bc = max(bc or 0.0, fb_of(cfgb[-1], k) or 0.0) or None
            bu = max([x for x in (fb_of(unib[j], k), fb_of(unib[j + 1], k)) if x is not None], default=None)
            bp = planb.get(k)
            npk += 1
            for key, bd in (("cfg", bc), ("uni", bu), ("plan", bp)):
                if not bd:
                    continue
                q = d / bd
                if q > worst[key][0]:
                    worst[key] = (q, k)
                if q > 1 + 1e-9:
                    nviol[key] += 1; vflows[key].add(k)
    res.update({"packets": npk, "flows_with_packets": len(arr),
                "worst_cfg": worst["cfg"][0], "worst_cfg_flow": worst["cfg"][1], "n_cfg_viol": nviol["cfg"], "flows_cfg_viol": len(vflows["cfg"]),
                "worst_uni": worst["uni"][0], "worst_uni_flow": worst["uni"][1], "n_uni_viol": nviol["uni"], "flows_uni_viol": len(vflows["uni"]),
                "worst_plan": worst["plan"][0] if planb else None, "n_plan_viol": nviol["plan"] if planb else None})
    if useq is not None:
        res.update(per_packet(arr, useq, times, 0.0, Delta, {k: f.deadline for k, f in base.flows.items()}))
    else:
        res["pp_max_over_deadline"] = max((d / base.flows[k].deadline for k, l in arr.items() if k in base.flows for _, d in l), default=None)
    if nviol["cfg"] or nviol["uni"] or (planb and nviol["plan"]):
        with gzip.open(wd / "arrivals.json.gz", "wt") as fh:
            json.dump({"times": times, "arr": arr}, fh)
    vecf.unlink()                                   # raw INET vector (scratch copy, parsed above)
    for x in rd.iterdir():
        x.unlink()
    rd.rmdir()
    emit(res)
