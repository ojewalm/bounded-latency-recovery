"""E49 step 3: INET recovery runs for the benchmark link failures (E16/E47
machinery). Reads the states of e49_plan.py, cuts the link at t_fail, stops
the affected flows T_det after the cut and starts the rerouted flows
Delta + T_inst later (each device applies its part of a step at a uniform time
in [t_k, t_k + T_inst]). Every port gets its own TC7 window (one closed window
per 200 us cycle, left empty), as in the analysis. Best effort: 100 Mb/s per
host, as in the paper's evaluation.

Per run: largest max observed delay over plan bound (all packets, and in the
window from the cut to Delta after the last step), largest per-packet delay
over the bound of its own union (perpacket.py) and over its deadline, deadline
misses, largest outage (gap between consecutive arrivals) of the rerouted
flows. Writes results/e49_benchmark/inet_<arch>.jsonl."""
import argparse, json, pickle, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from e49_model import ROOT, CYCLE
from e1_bound_vs_inet import run_inet
from perpacket import per_packet
from certnet.inet_export import _ifaces
from certnet.inet_transition import export_transition

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--edge", required=True, help="U-V")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--sync", action="store_true", help="all sources release their first frame at t = 0")
ap.add_argument("--tinst", type=float, default=0.0)
ap.add_argument("--tdet", type=float, default=1e-3, help="T_det + T_look (s)")
ap.add_argument("--be-rate", type=float, default=100e6)
a = ap.parse_args()
OUT = ROOT / "results" / "e49_benchmark"
S = pickle.loads((OUT / f"plan_{a.arch}_{a.edge}.pkl").read_bytes())
X, edge, affected, replaced, Delta, useq = S["X"], S["edge"], S["affected"], S["replaced"], S["Delta"], S["useq"]
if Delta is None:
    raise SystemExit("plan not certified for this link: no run")
win = S["tas_win"]
cur = {k: list(f.path) for k, f in X.flows.items()}
tgt = {k: (list(S["fb_paths"][k]) if k in S["fb_paths"] else list(f.path)) for k, f in X.flows.items()}
t_fail = 0.02
t0 = t_fail + a.tdet
dt = Delta + a.tinst
steps = [("stop", affected)] + ([("start", replaced)] if replaced else [])
times = [t0 + k * dt for k in range(len(steps))]
t_end = times[-1] + a.tinst + Delta
sim = t_end + 0.02
tag = f"{a.arch}_{a.edge}_{'sync' if a.sync else f'seed{a.seed}'}_ti{a.tinst * 1e3:g}"
wd = OUT / "inet" / tag
# TAS+ATS: interleaved regulators, one group per reception port and class, graded rates (as E16)
ETA = 0.01 if a.arch == "tas_ats" else 0.0
REG = "interleaved" if a.arch == "tas_ats" else "per-flow"
export_transition(X.copy(), cur, tgt, wd, "versioned", steps, t0, dt, sim, seed=a.seed, be_rate=a.be_rate,
                  sync=a.sync, eta_hop=ETA, regulator=REG, ir_grouping="port", initially_stopped=[], fail=(t_fail, edge),
                  times=times, install=a.tinst)
ini = (wd / "omnetpp.ini").read_text()
# per-port TC7 windows (closed at the end of each cycle), before the generic entries (first match wins)
_, eth = _ifaces(X)
per = []
for (u, v), w in sorted(win.items()):
    val = f"[{CYCLE - w:.9f}s, {w:.9f}s]" if w > 0 else "[]"
    per += [f"*.{u}.eth[{eth[(u, v)]}].macLayer.queue.transmissionGate[*].durations = {val}",
            f"*.{u}.eth[{eth[(u, v)]}].macLayer.queue.transmissionGate[*].tas.durations = {val}"]
key = "*.*.eth[*].macLayer.queue.transmissionGate[*].durations"
assert key in ini
ini = ini.replace(key, "\n".join(per) + "\n" + key, 1)
ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                  "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                  "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
(wd / "omnetpp.ini").write_text(ini)
sca = run_inet(wd, sim)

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
bound = {k: max(u.get(k, 0.0) for u in useq) for k in X.flows}
alone_Y = S["single"][1]
dl = {k: f.deadline for k, f in X.flows.items()}
rows = [(k, max(d for _, d in v)) for k, v in arr.items() if k in X.flows]
wrows = [(k, max((d for t, d in v if t_fail <= t - d <= t_end), default=None)) for k, v in arr.items() if k in X.flows]
wrows = [(k, m) for k, m in wrows if m is not None]
outage = {}
for k in replaced:
    ts = sorted(t for t, _ in arr.get(k, []))
    gaps = [y - x for x, y in zip(ts, ts[1:]) if y > t_fail]
    if ts and ts[0] <= t_fail and gaps:
        outage[k] = max(gaps)
after = [(k, max((d for t, d in arr.get(k, []) if t - d >= times[-1]), default=None)) for k in replaced]
after = [(k, m) for k, m in after if m is not None]
bounds_seq = [useq[0], useq[0], useq[1]] + ([useq[1]] if len(steps) == 2 else [])
res = {"arch": a.arch, "eta": ETA, "regulator": REG if a.arch == "tas_ats" else None, "edge": list(edge), "seed": a.seed, "sync": a.sync, "tinst_ms": a.tinst * 1e3,
       "tdet_ms": a.tdet * 1e3, "Delta_ms": Delta * 1e3, "flows": len(X.flows), "affected": len(affected),
       "rerouted": len(replaced), "shed": len(S["shed"]), "flows_with_packets": len(rows),
       "max_over_plan_bound": max(m / bound[k] for k, m in rows),
       "over_plan_bound": sum(m > bound[k] * (1 + 1e-9) for k, m in rows),
       "window_max_over_plan_bound": max((m / bound[k] for k, m in wrows), default=None),
       "misses": sum(m > dl[k] for k, m in rows),
       "max_over_deadline": max(m / dl[k] for k, m in rows),
       "rerouted_after_restart_max_over_Y_alone": max((m / alone_Y[k] for k, m in after), default=None),
       "outage_max_ms": max(outage.values()) * 1e3 if outage else None,
       "outage_median_ms": sorted(outage.values())[len(outage) // 2] * 1e3 if outage else None,
       "interruption_analytic_ms": (a.tdet + Delta + 2 * a.tinst) * 1e3,
       "sim_s": sim}
res.update(per_packet(arr, bounds_seq, times, a.tinst, Delta, dl))
print(json.dumps(res), flush=True)
with open(OUT / f"inet_{a.arch}.jsonl", "a") as fh:
    fh.write(json.dumps(res) + "\n")
