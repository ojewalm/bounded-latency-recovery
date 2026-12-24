"""E18: classes A and B with run-time idle-slope changes of both classes, in INET.

12-switch meshed ring, class A and class B flows (at most one flow per source
host). Random steps: start or stop a flow, or move the idle slope of one
switch port and one class between its base and a raised level. Raising the
class A slope lengthens the class B latency, so a candidate step is kept only
if its new state certifies and so does its step union: the flows of both
states, every port with the envelope of its slopes (lowest per class in
idle_slope, highest in slope_hi), as in the two-class lemma "Slope changes".
Steps are Delta apart (refined separation over the unions, slack eta per hop).
Arms: certified (graded rates, Delta), noslack (same spacing, no grading).
Each packet's delay is compared with the bound of its flow in the step union
active when it was sent; regime 0 is the static check of the initial state.
"""
import argparse, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be  # noqa: E402
from certnet.inet_export import snap_frames  # noqa: E402
from certnet.inet_transition import export_transition  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.topology import configure, default_port, random_flows, ring  # noqa: E402
from certnet.nc_tsn import plan_certs  # noqa: E402
from certnet.transition import separation_time_decrease, slope_union  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--arm", default="certified", choices=["certified", "noslack"])
ap.add_argument("--regulator", default="per-flow", choices=["per-flow", "interleaved"])
ap.add_argument("--sync", action="store_true")
ap.add_argument("--steps", type=int, default=12)
ap.add_argument("--flows", type=int, default=40, help="per class")
ap.add_argument("--out", default=None)
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
a = ap.parse_args()
SFX = "" if a.arch == "cbs_ats" else f"_{a.arch}"
a.out = a.out or str(ROOT / "results" / f"e18_classb{SFX}.jsonl")
HAS_SLOPES = a.arch in ("cbs_ats", "tas_cbs")      # strict priority has no idle slope
HAS_REG = a.arch in ("cbs_ats", "tas_ats")

C = 1e9
BASE = {"A": 0.4, "B": 0.3}
RAISED = {"A": 0.5, "B": 0.4}
DLA = {3: 200e-6, 2: 400e-6, 1: 800e-6}
DLB = {3: 800e-6, 2: 1600e-6, 1: 3200e-6}


def port():
    p = default_port(cdt=(0.0, 0.0), be=wire_be())
    p.idle_slope = {x: BASE[x] * C for x in BASE}
    return p


net, G = ring(12, hosts_per_switch=6, port_factory=port, chords=3, chord_seed=a.seed)
configure(net, a.arch)
rng0 = random.Random(a.seed)
random_flows(net, G, a.flows, rng0, frame_range=(1000, 12000), class_deadlines=DLA, headroom=0.1, cls="A", prefix="a")
random_flows(net, G, a.flows, rng0, frame_range=(1000, 12000), class_deadlines=DLB, headroom=0.1, cls="B", prefix="b")
seen = set()
for k in sorted(net.flows):
    h = net.flows[k].path[0]
    if h in seen:
        del net.flows[k]
    seen.add(h)
snap_frames(net)
assert certify(net).accepted
names = sorted(net.flows)
rng = random.Random(1000 + a.seed)
sw_ports = sorted(l for l in net.ports if l[0] not in net.hosts and (net.flows_on(l, "A") or net.flows_on(l, "B")))


def state_net(fs, sl):
    n = net.copy(); n.flows = {k: net.flows[k] for k in fs}
    for (l, x), v in sl.items():
        n.ports[l].idle_slope = {**n.ports[l].idle_slope, x: v}
    return n


active = set(rng.sample(names, len(names) // 2))
slope = {}
states = [state_net(active, slope)]
steps, unions = [], [states[0]]
tries = 0
while len(steps) < a.steps and tries < 500:
    tries += 1
    new_active, new_slope = set(active), dict(slope)
    if HAS_SLOPES and rng.random() < 0.5:
        l, x = rng.choice(sw_ports), rng.choice(["A", "B"])
        cur = new_slope.get((l, x), BASE[x] * C)
        new_slope[(l, x)] = BASE[x] * C if cur > BASE[x] * C + 1 else RAISED[x] * C
        st = ("slopes", [(l, new_slope[(l, x)], x)])
    else:
        f = rng.choice(names)
        if f in new_active:
            new_active.discard(f); st = ("stop", f)
        else:
            new_active.add(f); st = ("start", f)
    y = state_net(new_active, new_slope)
    if st[0] == "slopes":
        u = slope_union(states[-1], y)
    else:
        u = state_net(active | new_active, slope)
    if not (certify(y).accepted and certify(u).accepted):
        continue
    if not HAS_REG and not all(c.accepted for c in plan_certs(unions + [u, y], radius=1)):
        continue          # without regulators the unions must pass jointly
    steps.append(st); states.append(y); unions.append(u)
    active, slope = new_active, new_slope
unions.append(states[-1])
n_slope = {x: sum(1 for s in steps if s[0] == "slopes" and s[1][0][2] == x) for x in "AB"}
Delta = separation_time_decrease(unions, a.eta)["Delta"]
ub = [c.flow_bounds for c in plan_certs(unions, radius=1)[:-1]]   # TFA: joint fixed point over neighbouring unions (step sequence, Delta apart)

t0 = 0.05
sim = t0 + len(steps) * Delta + 0.05
eta = a.eta if (a.arm == "certified" and HAS_REG) else 0.0
tag = f"e18_seed{a.seed}_{a.arm}_{'ir' if a.regulator == 'interleaved' else 'pf'}" + ("_sync" if a.sync else "") + SFX
wd = ROOT / "results" / "e18" / tag
cur = {k: list(f.path) for k, f in net.flows.items()}
export_transition(net, cur, cur, wd, "versioned", steps, t0, Delta, sim, seed=a.seed, sync=a.sync, be_rate=100e6,
                  eta_hop=eta, regulator=a.regulator, ir_grouping=net.ir_grouping, initially_stopped=sorted(set(names) - {k for k in states[0].flows}))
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
worst = {"A": 0.0, "B": 0.0}
viol = {"A": 0, "B": 0}
misses, n_pk = 0, 0
static_worst = 0.0
for ln in vec:
    p = ln.split()
    if len(p) != 4 or p[0] not in vid:
        continue
    f = vid[p[0]]; t, d = float(p[2]), float(p[3]); sigma = t - d
    k = 0 if sigma < t0 else min(len(steps), int((sigma - t0) / Delta) + 1)
    b = ub[k].get(f)
    if b is None:          # sent just before a stop, still in flight: previous union
        b = ub[max(0, k - 1)].get(f)
    if b is None:
        continue
    x = net.flows[f].cls
    r = d / b; n_pk += 1
    worst[x] = max(worst[x], r)
    if k == 0:
        static_worst = max(static_worst, r)
    viol[x] += d > b * (1 + 1e-9)
    misses += d > net.flows[f].deadline
res = {"tag": tag, "arch": a.arch, "seed": a.seed, "arm": a.arm, "regulator": a.regulator, "sync": a.sync,
       "flows": {x: sum(1 for k in names if net.flows[k].cls == x) for x in "AB"},
       "steps": len(steps), "slope_steps": n_slope, "Delta_ms": Delta * 1e3, "packets": n_pk,
       "violations_of_union_bound": viol, "deadline_misses": misses,
       "max_delay_over_bound": {x: round(v, 3) for x, v in worst.items()}, "static_max_over_bound": round(static_worst, 3)}
print(json.dumps(res), flush=True)
with open(a.out, "a") as fh:
    fh.write(json.dumps(res) + "\n")
