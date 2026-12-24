"""E22 (Q4): recovery in one step. After a failure, stopping the affected flows and
starting the re-placed flows in one step has as union the pre-failure state X
plus the new version of every re-placed flow. Where that union certifies, the
re-placed flows wait T_det + T_look + T_inst instead of also Delta + T_inst.
Arms: twostep (stop at t0, start Delta later) and onestep (both at t0), graded
rates eta per hop, link cut in INET at t0 - tdet. Per flow: max delay against
the largest bound over the unions that contain it; outage of re-placed flows."""
import argparse, copy, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import snap_frames
from certnet.inet_transition import export_transition
from certnet.nc_tsn import certify, plan_certs
from certnet.topology import ARCHS, configure, default_port, random_flows, ring
from certnet.transition import certified_separation, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--switches", type=int, default=8)
ap.add_argument("--flows", type=int, default=60)
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--headroom", type=float, default=0.1)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--regulator", default="per-flow", choices=["per-flow", "interleaved"])
ap.add_argument("--sync", action="store_true")
ap.add_argument("--tdet", type=float, default=1e-3)
ap.add_argument("--reuse", action="store_true")
ap.add_argument("--out", default=None)
ap.add_argument("--arch", default="cbs_ats", choices=ARCHS)
a = ap.parse_args()
sfx = "" if a.arch == "cbs_ats" else f"_{a.arch}"
a.out = a.out or str(ROOT / "results" / f"e22_onestep{sfx}.jsonl")
TFA = a.arch in ("tas_sp", "tas_cbs")
if TFA:
    a.regulator, a.eta_hop = "per-flow", 0.0
else:
    a.eta_hop = a.eta

port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(a.switches, port_factory=port, chords=3, chord_seed=a.seed)
configure(net, a.arch)
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=a.headroom)
snap_frames(net)
assert certify(net).accepted
for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
    fb = compute_fallback(net, G, e)
    affected = list(fb.affected); replaced = [k for k in affected if k not in fb.shed]
    if not replaced:
        continue
    X = net.copy()
    U0 = net.copy()
    for k in replaced:
        g = copy.copy(net.flows[k]); g.path = list(fb.paths[k]); g.name = k + "'"; U0.flows[g.name] = g
    if not certify(U0).accepted:
        continue
    st = apply_failure(net, e); Y = net.copy(); Y.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); Y.flows[k] = g
    assert certify(Y).accepted
    cur = {k: list(f.path) for k, f in net.flows.items()}
    tgt = {k: (list(Y.flows[k].path) if k in Y.flows else list(cur[k])) for k in net.flows}
    plans = {"twostep": [X, Y], "onestep": [U0, Y]}
    if TFA and any(certified_separation(u, a.eta) is None for u in plans.values()):
        continue      # not admissible as a joint fixed point over the plan
    tag = f"e22_s{a.switches}_seed{a.seed}_{e[0]}-{e[1]}_{'ir' if a.regulator == 'interleaved' else 'pf'}{'_sync' if a.sync else ''}{sfx}"
    for arm, unions in plans.items():
        Delta = separation_time_decrease(unions, a.eta)["Delta"]
        bound = {}
        for c_ in plan_certs([u.copy() for u in unions], radius=1):
            for n, v in c_.flow_bounds.items():
                k = n.rstrip("'"); bound[k] = max(bound.get(k, 0.0), v)
        t0 = 0.05
        steps = [("stop", affected), ("start", replaced)]
        times = [t0, t0 + Delta] if arm == "twostep" else [t0, t0]
        sim = times[-1] + Delta + 0.05
        wd = ROOT / "results" / "e22" / f"{tag}_{arm}"
        if a.reuse:
            if not list((wd / "results").glob("*.vec")):
                raise SystemExit(f"no INET output to reuse in {wd}")
            ini = (wd / "omnetpp.ini").read_text(); sca = next((wd / "results").glob("*.sca"))
        else:
            export_transition(net.copy(), cur, tgt, wd, "versioned", steps, t0, 0.0, sim, seed=a.seed, be_rate=100e6,
                              sync=a.sync, eta_hop=a.eta_hop, regulator=a.regulator, initially_stopped=[],
                              ir_grouping="port" if a.arch == "tas_ats" else "ijk",
                              fail=(t0 - a.tdet, e), times=times)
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
        rows = [(k, meas[k]["max"], f.deadline, bound[k]) for k, f in net.flows.items() if meas.get(k, {}).get("count")]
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
                arr.setdefault(vid[pp[0]], []).append(float(pp[2]))
        tf = t0 - a.tdet; outage = {}
        for k in replaced:   # largest gap between consecutive arrivals that ends after the failure
            ts = sorted(arr.get(k, []))
            gaps = [y - x for x, y in zip(ts, ts[1:]) if y > tf]
            if ts and ts[0] <= tf and gaps:
                outage[k] = max(gaps)
        res = {"arch": a.arch, "switches": a.switches, "seed": a.seed, "edge": list(e), "regulator": a.regulator, "sync": a.sync,
               "arm": arm, "Delta_ms": Delta * 1e3, "affected": len(affected), "replaced": len(replaced),
               "shed": len(fb.shed), "flows": len(rows), "misses": sum(m > d for _, m, d, _ in rows),
               "over_bound": sum(m > b * (1 + 1e-9) for _, m, _, b in rows),
               "max_over_bound": max(m / b for _, m, _, b in rows),
               "outage_median_ms": sorted(outage.values())[len(outage) // 2] * 1e3 if outage else None,
               "outage_max_ms": max(outage.values()) * 1e3 if outage else None}
        print(json.dumps(res), flush=True)
        with open(a.out, "a") as fh:
            fh.write(json.dumps(res) + "\n")
