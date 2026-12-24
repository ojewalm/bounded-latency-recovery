"""E13: E11 with class-A idle-slope changes mixed into the random steps
(needs the patched INET CreditBasedGate.rateSchedule). Each step either
toggles a flow or toggles one switch port's idle slope between the base level
and the raised level; slopes only ever go up from the base at which the full
flow set certifies, so every state certifies (Lemma M and slope
monotonicity). The bound of step k is that of the union: flows of both states,
each port at the lower of its two slopes.

Original E11 description:
E11: regulator memory under random (non-adversarial) reconfiguration.

12-switch meshed ring; a flow set F that certifies as a whole, at most one
flow per source host. Every subset of F certifies (Lemma M), so a random
sequence of start/stop toggles keeps every state, and every step union,
certified. Steps are dt apart (dt >= 2(D + W): queueing windows are covered,
regulator memory is not when slack = 0). Each packet's delay is compared with
the bound, in the step union active when it was sent, of its flow.
"""
import argparse, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be  # noqa: E402
from certnet.inet_export import snap_frames  # noqa: E402
from certnet.inet_transition import export_transition  # noqa: E402
from certnet.nc_tsn import certify, plan_certs  # noqa: E402
from certnet.topology import configure, default_port, random_flows, ring  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--slack", type=float, default=0.0)
ap.add_argument("--graded", action="store_true", help="slack as graded rates per hop (A7) instead of at the source")
ap.add_argument("--sync", action="store_true")
ap.add_argument("--steps", type=int, default=16)
ap.add_argument("--dt", type=float, default=0.02)
ap.add_argument("--flows", type=int, default=70)
ap.add_argument("--p-slope", type=float, default=0.5)
ap.add_argument("--raised", type=float, default=0.75)
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_cbs"], help="slope steps need CBS")
a = ap.parse_args()
assert not ((a.slack or a.graded) and a.arch == "tas_cbs"), "no regulators: no slack arm"

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(12, hosts_per_switch=6, port_factory=port, chords=3, chord_seed=a.seed)
configure(net, a.arch)
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.1)
seen = set()
for k in list(net.flows):
    h = net.flows[k].path[0]
    if h in seen:
        del net.flows[k]
    seen.add(h)
snap_frames(net)
full = certify(net)
assert full.accepted
rng = random.Random(1000 + a.seed)
names = sorted(net.flows)
base = {l: p.idle_slope["A"] for l, p in net.ports.items()}
sw_ports = sorted(l for l in net.ports if l[0] not in net.hosts and net.flows_on(l, "A"))
active = set(rng.sample(names, len(names) // 2))
slope = dict(base)
states = [(set(active), dict(slope))]
steps = []
for _ in range(a.steps):
    if rng.random() < a.p_slope:
        l = rng.choice(sw_ports)
        slope[l] = base[l] if slope[l] > base[l] + 1 else a.raised * net.ports[l].capacity
        steps.append(("slope", (l, slope[l])))
    else:
        f = rng.choice(names)
        if f in active:
            active.discard(f); steps.append(("stop", f))
        else:
            active.add(f); steps.append(("start", f))
    states.append((set(active), dict(slope)))

def bounds_of(fs, sl):
    n = net.copy(); n.flows = {k: net.flows[k] for k in fs}
    for l, v in sl.items():
        n.ports[l].idle_slope = {**n.ports[l].idle_slope, "A": v}
    c = certify(n); assert c.accepted
    return c.flow_bounds
def union(s1, s2):
    return s1[0] | s2[0], {l: min(s1[1][l], s2[1][l]) for l in s1[1]}
union_bounds = [bounds_of(*states[0])] + [bounds_of(*union(states[k - 1], states[k])) for k in range(1, len(states))]
def net_of(fs, sl):
    n = net.copy(); n.flows = {k: net.flows[k] for k in fs}
    for l, v in sl.items():
        n.ports[l].idle_slope = {**n.ports[l].idle_slope, "A": v}
    return n
_seq = [net_of(*states[0])] + [net_of(*union(states[k - 1], states[k])) for k in range(1, len(states))]
pcs = plan_certs(_seq)
assert all(c.accepted for c in pcs)
plan_bounds = [c.flow_bounds for c in pcs]
from certnet.transition import separation_time_decrease  # noqa: E402
DELTA_MS = separation_time_decrease(_seq, 0.01)["Delta"] * 1e3
n_slope = sum(1 for st in steps if st[0] == "slope")

t0 = 0.05
sim = t0 + a.steps * a.dt + 0.05
tag = f"e13_seed{a.seed}_slack{a.slack}" + ("_sync" if a.sync else "") + ("_graded" if a.graded else "") + ("" if a.arch == "cbs_ats" else f"_{a.arch}")
wd = ROOT / "results" / "e13" / tag
cur = {k: list(f.path) for k, f in net.flows.items()}
export_transition(net, cur, cur, wd, "versioned", steps, t0, a.dt, sim, seed=a.seed, sync=a.sync,
                  slack=0.0 if a.graded else a.slack, eta_hop=a.slack if a.graded else 0.0, initially_stopped=sorted(set(names) - states[0][0]))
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
worst, viol, misses, n_pk = 0.0, 0, 0, 0
pworst, pviol = 0.0, 0
late_worst = 0.0
by_regime = [0.0] * (a.steps + 1)
for ln in vec:
    p = ln.split()
    if len(p) != 4 or p[0] not in vid:
        continue
    f = vid[p[0]]; t, d = float(p[2]), float(p[3]); sigma = t - d
    k = 0 if sigma < t0 else min(a.steps, int((sigma - t0) / a.dt) + 1)
    b = union_bounds[k].get(f)
    pb = plan_bounds[k].get(f)
    if b is None:          # packet sent just before a stop, still in flight: use previous union
        b = union_bounds[max(0, k - 1)].get(f); pb = plan_bounds[max(0, k - 1)].get(f)
    if b is None:
        continue
    pworst = max(pworst, d / pb); pviol += d > pb * (1 + 1e-9)
    r = d / b; n_pk += 1
    worst = max(worst, r); by_regime[k] = max(by_regime[k], r)
    viol += d > b * (1 + 1e-9)
    misses += d > net.flows[f].deadline
res = {"tag": tag, "flows": len(names), "slope_steps": n_slope, "packets": n_pk, "violations_of_union_bound": viol, "deadline_misses": misses,
       "max_delay_over_bound": round(worst, 3), "max_ratio_by_regime": [round(x, 3) for x in by_regime]}
if a.arch != "cbs_ats":
    res.update(arch=a.arch, Delta_ms=round(DELTA_MS, 2), violations_of_plan_bound=pviol, max_delay_over_plan_bound=round(pworst, 3))
print(json.dumps(res))
(wd / "summary.json").write_text(json.dumps(res, indent=1))
