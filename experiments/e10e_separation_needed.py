"""E10e: the separation time is needed for the plan bounds (radius 1).
As E10d, with a neutral step between the stop and the start: step 2 starts
a flow z on a disjoint path (Z -> X3 -> DZ). The union of v is then no
neighbour of the union with the cross bursts, so its plan bound ignores
them. Steps eps apart: eps << Delta should exceed the plan bound, eps >= the
drain time should not.

Original E10d description:

Line X1 - X2 - X3. Flow g: G -> X1 -> X2 -> X3 -> DG (heavy, periodic).
Regime 1 {g, c}: cross flow c (C -> X1 -> X2 -> DC) sends one burst of k
frames, so g queues behind it at X1 -> X2.
Step 1 (stop c); regime 2 {g}.
Step 2 (start v), eps after step 1; regime 3 {g, v}: victim v (V -> X2 -> X3
-> DV) joins g at X2 -> X3.
The packets of g that waited behind c arrive at X2 -> X3 in a burst, larger
than the jitter of g in {g, v}. The union of regimes 2 and 3 is {g, v}; its
bound for v ignores that burst. The plan bound (nc_tsn.plan_certs, radius 1)
takes the delay of g at X1 -> X2 under the neighbouring union {g, c}.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet  # noqa: E402
from certnet.inet_export import wire_bits  # noqa: E402
from certnet.model import Flow, Network, Port  # noqa: E402
from certnet.nc_tsn import certify, plan_certs  # noqa: E402
from certnet.topology import configure  # noqa: E402
from certnet.transition import separation_time  # noqa: E402
from arch_probe import egress, num_classes  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--arch", default="tas_sp", choices=["tas_sp", "tas_cbs"])
ap.add_argument("--k", type=int, default=40, help="frames in the burst of each cross host")
ap.add_argument("--fanin", type=int, default=3, help="cross hosts C0.. at X1")
ap.add_argument("--grate", type=float, default=300e6, help="rate of g (b/s)")
ap.add_argument("--vrate", type=float, default=100e6, help="rate of v (b/s)")
ap.add_argument("--vpayload", type=int, default=200)
ap.add_argument("--eps", type=float, default=50e-6, help="time from step 1 to step 2 (s)")
ap.add_argument("--wdroot", default="e10e")
ap.add_argument("--out", default=None)
ap.add_argument("--dry", action="store_true", help="print the drain-time wait and exit")
ap.add_argument("--tag_arm", default="")
a = ap.parse_args()
out = a.out or str(ROOT / "results" / f"e10e_separation_needed_{a.arch}.jsonl")

C = 1e9; IDLE = 0.5 * C
zbits = wire_bits(100)
gpay = 1472; gbits = wire_bits(gpay); cbits = wire_bits(1472); vbits = wire_bits(a.vpayload)
Tg = gbits / a.grate; Tv = vbits / a.vrate
r_c = 1e6
t0 = 0.01                                  # burst of c
F = a.fanin
t_step1 = t0 + a.k * 1e-6 + 1e-6           # the cross hosts have sent their bursts; they stop
t_stepz = t_step1 + a.eps                  # z starts (neutral step)
t_step2 = t_stepz + a.eps                  # v starts
# v sends until the cross burst has drained at X1 -> X2 (at the idle slope in TAS+CBS) plus 2 ms
vdur = F * a.k * cbits / (C if a.arch == "tas_sp" else IDLE) + 2e-3
sim = t_step2 + vdur + 2e-3

CH = [f"C{m}" for m in range(F)]
hosts = ["G", "V", "Z", "DG", "DC", "DV", "DZ"] + CH
links = [("G", "X1")] + [(h, "X1") for h in CH] + [("X1", "X2"), ("V", "X2"), ("X2", "X3"), ("X2", "DC"), ("X3", "DG"), ("X3", "DV"), ("Z", "X3"), ("X3", "DZ")]


def model(flows):
    ports = {l: Port(capacity=C, idle_slope={"A": IDLE}, be_max_packet=0.0) for l in links}
    n = Network(ports, {}, frozenset(hosts))
    configure(n, a.arch)
    FL = {"g": Flow("g", "A", ["G", "X1", "X2", "X3", "DG"], a.grate, gbits, gbits, gbits, regulation="LB", deadline=1.0),
         **{f"c{m}": Flow(f"c{m}", "A", [f"C{m}", "X1", "X2", "DC"], r_c, a.k * cbits, cbits, cbits, regulation="LB", deadline=1.0)
            for m in range(F)},
         "v": Flow("v", "A", ["V", "X2", "X3", "DV"], a.vrate, vbits, vbits, vbits, regulation="LB", deadline=1.0),
         "z": Flow("z", "A", ["Z", "X3", "DZ"], 1e6, zbits, zbits, zbits, regulation="LB", deadline=1.0)}
    for f in flows:
        n.flows[f] = FL[f]
    return n


CF = [f"c{m}" for m in range(F)]
R1, R3 = model(["g"] + CF), model(["g", "z", "v"])
c3 = certify(R3); assert c3.accepted and certify(R1).accepted
union_bound_v = c3.flow_bounds["v"]                          # union of regimes 2 and 3 = {g, v}
seq = [model(["g"] + CF), model(["g"] + CF), model(["g", "z"]), model(["g", "z", "v"]), model(["g", "z", "v"])]   # Y0, stop, start z, start v, final
pc = plan_certs(seq, radius=1)
assert all(c.accepted for c in pc), "plan not admissible"
plan_bound_v = max(c.flow_bounds.get("v", 0.0) for c in pc)
Delta = separation_time([model(["g"] + CF), model(["g"] + CF), model(["g", "z"]), model(["g", "z", "v"])], 0.0)["Delta"]
# Kostrzewa-Ernst style wait: the largest end-to-end bound of any single configuration of the plan
ke_wait = max(max(certify(x).flow_bounds.values()) for x in seq)
if a.dry:
    print("ke_wait_us", round(ke_wait * 1e6, 2), "Delta_us", round(Delta * 1e6, 2)); raise SystemExit

tag = f"{a.arch}_F{F}_k{a.k}_g{a.grate/1e6:g}_v{a.vrate/1e6:g}_eps{a.eps*1e6:g}{a.tag_arm}"
wd = ROOT / "results" / a.wdroot / tag
wd.mkdir(parents=True, exist_ok=True)
eth = {}
for u, v in links:
    eth.setdefault(u, {}); eth.setdefault(v, {})
    eth[u][v] = len(eth[u]); eth[v][u] = len(eth[v])
sw = ["X1", "X2", "X3"]
ned = ["import inet.networks.base.TsnNetworkBase;", "import inet.node.ethernet.EthernetLink;",
       "import inet.node.tsn.TsnDevice;", "import inet.node.tsn.TsnSwitch;", "",
       "network Tfa extends TsnNetworkBase", "{", "    submodules:"]
ned += [f"        {h}: TsnDevice {{ gates: ethg[{len(eth[h])}]; }}" for h in hosts]
ned += [f"        {s}: TsnSwitch {{ gates: ethg[{len(eth[s])}]; }}" for s in sw]
ned += ["    connections:"]
ned += [f"        {u}.ethg[{eth[u][v]}] <--> EthernetLink {{ length = 0m; }} <--> {v}.ethg[{eth[v][u]}];" for u, v in links]
ned += ["}"]
(wd / "Tfa.ned").write_text("\n".join(ned) + "\n")

flows = ["g", "v", "z"] + CF
vl = {"g": 1, "v": 2, "z": 40, **{f: 3 + m for m, f in enumerate(CF)}}
dport = {"g": 30000, "v": 30001, "z": 30040, **{f: 30002 + m for m, f in enumerate(CF)}}
dst = {"g": "DG", "v": "DV", "z": "DZ", **{f: "DC" for f in CF}}
src = {"g": "G", "v": "V", "z": "Z", **{f: f"C{m}" for m, f in enumerate(CF)}}
ini = ["[General]", "network = Tfa", f"sim-time-limit = {sim}s",
       "*.macForwardingTableConfigurator.typename = \"\"",
       "**.eth[*].bitrate = 1Gbps",
       "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector",
       "**.app[*].sink.packetLifeTime:vector.vector-recording = true",
       "**.vector-recording = false", "**.result-recording-modes = -",
       f"*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [{', '.join(str(vl[f]) for f in flows)}]",
       f"*.*.eth[*].macLayer.queue.numTrafficClasses = {num_classes(a.arch)}",
       "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
       "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1"]
ini += egress(a.arch, sw + ["G", "V", "Z"] + CH, sw, IDLE)
for s in sw + ["DG", "DC", "DV", "DZ"]:
    ini.append(f"*.{s}.hasIncomingStreams = true")
ini.append("*.*.bridging.streamFilter.ingress.classifier.mode = \"ind\"")
ini += ["*.G.numApps = 1", "*.G.hasOutgoingStreams = true",
        "*.G.app[0].typename = \"UdpSourceApp\"", "*.G.app[0].io.destAddress = \"DG\"",
        f"*.G.app[0].io.destPort = {dport['g']}", f"*.G.app[0].source.packetLength = {gpay}B",
        f"*.G.app[0].source.productionInterval = {Tg * 1e9:.3f}ns"]
for f, h, start, stop, pay, iv in ([(f"c{m}", f"C{m}", t0, t0 + (a.k - 0.5) * 1e-6, 1472, 1e-6) for m in range(F)]
                                   + [("v", "V", t_step2, t_step2 + vdur, a.vpayload, Tv), ("z", "Z", t_stepz, t_step2 + vdur, 100, wire_bits(100) / 1e6)]):
    ini += [f"*.{h}.numApps = 1", f"*.{h}.hasOutgoingStreams = true",
            f"*.{h}.app[0].typename = \"UdpBasicApp\"", f"*.{h}.app[0].destAddresses = \"{dst[f]}\"",
            f"*.{h}.app[0].destPort = {dport[f]}", f"*.{h}.app[0].messageLength = {pay}B",
            f"*.{h}.app[0].sendInterval = {iv * 1e9:.3f}ns", f"*.{h}.app[0].startTime = {start * 1e9:.0f}ns",
            f"*.{h}.app[0].stopTime = {stop * 1e9:.0f}ns"]
for f in flows:
    h = src[f]
    ini += [f"*.{h}.bridging.streamIdentifier.identifier.mapping = [{{stream: \"{f}\", packetFilter: expr(udp.destPort == {dport[f]})}}]",
            f"*.{h}.bridging.streamCoder.encoder.mapping = [{{stream: \"{f}\", pcp: 4, vlan: {vl[f]}}}]"]
sinks = {}
for f in flows:
    sinks.setdefault(dst[f], []).append(f)
for d, fl in sinks.items():
    ini.append(f"*.{d}.numApps = {len(fl)}")
    for q, f in enumerate(fl):
        ini += [f"*.{d}.app[{q}].typename = \"UdpSinkApp\"", f"*.{d}.app[{q}].io.localPort = {dport[f]}"]
nxt = {"X1": {"g": "X2", **{f: "X2" for f in CF}}, "X2": {"g": "X3", "v": "X3", **{f: "DC" for f in CF}},
       "X3": {"g": "DG", "v": "DV", "z": "DZ"}}
for s in sw:
    fl = sorted(nxt[s])
    ini += [f"*.{s}.bridging.directionReverser.reverser.excludeEncapsulationProtocols = [\"ieee8021qctag\"]",
            f"*.{s}.bridging.streamCoder.decoder.mapping = [" + ", ".join(f"{{vlan: {vl[f]}, stream: \"{f}\"}}" for f in fl) + "]",
            f"*.{s}.bridging.streamCoder.encoder.mapping = [" + ", ".join(f"{{stream: \"{f}\", pcp: 4, vlan: {vl[f]}}}" for f in fl) + "]",
            f"*.{s}.macTable.forwardingTable = [" + ", ".join(
                f"{{address: \"{dst[f]}\", vlan: {vl[f]}, interface: \"eth{eth[s][nxt[s][f]]}\"}}" for f in fl) + "]"]
(wd / "omnetpp.ini").write_text("\n".join(ini) + "\n")

run_inet(wd, sim)
vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
vid = {}
for ln in vec:
    m = re.match(r'vector (\d+) Tfa\.(DG|DV)\.app\[0\]\.sink packetLifeTime:vector', ln)
    if m:
        vid[m.group(1)] = m.group(2)
    m = re.match(r'vector (\d+) Tfa\.DC\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
    if m:
        vid[m.group(1)] = "DC"
pts = {}
for ln in vec:
    p = ln.split()
    if len(p) == 4 and p[0] in vid:
        pts.setdefault(vid[p[0]], []).append((float(p[2]), float(p[3])))
vmax = max(d for _, d in pts.get("DV", [(0, 0)]))
res = {"tag": tag, "arch": a.arch, "k": a.k, "grate": a.grate, "vrate": a.vrate, "eps_us": a.eps * 1e6, "ke_wait_us": ke_wait * 1e6,
       "v_received": len(pts.get("DV", [])), "v_max_us": round(vmax * 1e6, 2),
       "v_union_bound_us": round(union_bound_v * 1e6, 2), "v_plan_bound_us": round(plan_bound_v * 1e6, 2),
       "over_union": round(vmax / union_bound_v, 3), "over_plan": round(vmax / plan_bound_v, 3),
       "g_max_us": round(max(d for _, d in pts["DG"]) * 1e6, 2), "Delta_us": round(Delta * 1e6, 1),
       # Stoehrmann-Ernst stop-service wait: until the last packet of the stopped cross flows has left
       "stoe_oracle_us": round((max(t for t, _ in pts["DC"]) - t_step1) * 1e6, 3),
       "stoe_formula_us": round((sum(1 for t, _ in pts["DC"] if t > t_step1) + 2) * cbits / C * 1e6, 3),
       "fanin": F, "tag_arm": a.tag_arm}
print(json.dumps(res), flush=True)
with open(out, "a") as fh:
    fh.write(json.dumps(res) + "\n")
