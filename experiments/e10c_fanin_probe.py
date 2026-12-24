"""E10c: the probe of E10b with fan-in: in regime i, F cross hosts Ci_m at Xi
each send one burst of k frames through Xi -> X(i+1) at the same instant, so
that a queue builds under strict priority (a single line-rate burst entering
and leaving at the same link rate does not queue). Compared with the bounds
of each regime and of the union of two consecutive regimes.

Line G - X1 - ... - XN - D, cross host Ci at Xi to Di at X(i+1), i < N.
Regime i (i = 1 .. N-1) is {g, c_i}; c_i sends one burst of k frames through
Xi -> X(i+1). Without slack, g's lag grows by about one burst delay per
regime and is carried forward, so it can exceed the bound of
{g, c_i, c_(i+1)}, the step union of a plan that moves from regime i to i+1.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet  # noqa: E402
from certnet.inet_export import WIRE_EXTRA, wire_bits  # noqa: E402
from certnet.model import Flow, Network, Port  # noqa: E402
from certnet.nc_tsn import certify, plan_certs  # noqa: E402
from certnet.topology import configure  # noqa: E402
from arch_probe import egress, num_classes, regulated  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--switches", type=int, default=6)
ap.add_argument("--eta", type=float, default=0.0)
ap.add_argument("--regulator", default="per", choices=["per", "group"])
ap.add_argument("--k", type=int, default=20, help="frames per burst")
ap.add_argument("--delta", type=float, default=0.02, help="time between bursts (s)")
ap.add_argument("--period", type=float, default=100e-6)
ap.add_argument("--payload", type=int, default=1000)
ap.add_argument("--wdroot", default="e10c")
ap.add_argument("--out", default=str(ROOT / "results" / "e10c_fanin_probe.jsonl"))
ap.add_argument("--fanin", type=int, default=2, help="cross hosts per regime")
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
a = ap.parse_args()
a.ir_grouping = "port" if a.arch == "tas_ats" else "ijk"   # tas_ats: 802.1Q 8.6.5.6 scheduler groups
REG = regulated(a.arch)
F = a.fanin

N = a.switches
C = 1e9; IDLE = 0.5 * C
T = a.period
gbits = wire_bits(a.payload); cbits = wire_bits(1472)
rate_g = gbits / T                       # source rate
graded = a.eta > 0
cir_g = rate_g / (1 - a.eta) ** N        # certified rate (A7: source at (1-eta)^M r)
r_c = 1e6
t1 = 0.02
R = N - 1                                # number of regimes
starts = [t1 + i * a.delta for i in range(R)]
sim = starts[-1] + a.delta
sw = [f"X{i}" for i in range(1, N + 1)]
nodes = ["G"] + sw + ["D"]


def model(regs):
    links = list(zip(nodes[:-1], nodes[1:]))
    for i in range(1, N):
        links += [(f"C{i}_{m}", f"X{i}") for m in range(F)] + [(f"X{i+1}", f"D{i}")]
    ports = {l: Port(capacity=C, idle_slope={"A": IDLE}, be_max_packet=0.0) for l in links}
    hosts = ["G", "D"] + [f"C{i}_{m}" for i in range(1, N) for m in range(F)] + [f"D{i}" for i in range(1, N)]
    n = Network(ports, {}, frozenset(hosts))
    configure(n, a.arch)
    n.flows["g"] = Flow("g", "A", nodes, cir_g, gbits, gbits, gbits, regulation="LB", deadline=1.0)
    for i in regs:
        for m in range(F):
            n.flows[f"c{i}_{m}"] = Flow(f"c{i}_{m}", "A", [f"C{i}_{m}", f"X{i}", f"X{i+1}", f"D{i}"], r_c, a.k * cbits, cbits, cbits,
                                        regulation="LB", deadline=1.0)
    return n


bounds = {i: certify(model([i])).flow_bounds["g"] for i in range(1, R + 1)}
ubounds = {i: certify(model([i, i + 1])).flow_bounds["g"] for i in range(1, R)}
# joint bound over the plan regime 1, union 1+2, regime 2, ... (without regulators,
# a packet may cross upstream hops under earlier unions: nc_tsn.plan_certs)
seq = [model([1])]
for i in range(1, R):
    seq += [model([i, i + 1]), model([i + 1])]
pcerts = plan_certs(seq)
assert all(c.accepted for c in pcerts), "plan not admissible"
pbound = max(c.flow_bounds["g"] for c in pcerts)

tag = f"n{N}_F{F}_eta{a.eta}_{a.regulator}_k{a.k}_d{a.delta}" + ("" if a.arch == "cbs_ats" else f"_{a.arch}")
if a.arch != "cbs_ats" and a.out == str(ROOT / "results" / "e10c_fanin_probe.jsonl"):
    a.out = str(ROOT / "results" / f"e10c_fanin_probe_{a.arch}.jsonl")
wd = ROOT / "results" / a.wdroot / tag
wd.mkdir(parents=True, exist_ok=True)
eth = {}


def port(u, v):
    eth.setdefault(u, {}); eth.setdefault(v, {})
    eth[u][v] = len(eth[u]); eth[v][u] = len(eth[v])


wires = [("G", "X1")]
for i in range(1, N):
    wires += [(f"C{i}_{m}", f"X{i}") for m in range(F)] + [(f"X{i}", f"X{i+1}"), (f"X{i+1}", f"D{i}")]
wires += [(f"X{N}", "D")]
for u, v in wires:
    port(u, v)
hosts = ["G", "D"] + [f"C{i}_{m}" for i in range(1, N) for m in range(F)] + [f"D{i}" for i in range(1, N)]
ned = ["import inet.networks.base.TsnNetworkBase;", "import inet.node.ethernet.EthernetLink;",
       "import inet.node.tsn.TsnDevice;", "import inet.node.tsn.TsnSwitch;",
       "import inet.protocolelement.shaper.GroupEligibilityTimeTable;", "",
       "network Mem extends TsnNetworkBase", "{", "    submodules:"]
ned += [f"        tbl{s}{'' if a.ir_grouping == 'port' else f'_{o}'}: GroupEligibilityTimeTable;"
        for s in sw for o in ([0] if a.ir_grouping == "port" else range(len(eth[s])))]
ned += [f"        {h}: TsnDevice {{ gates: ethg[{len(eth[h])}]; }}" for h in hosts]
ned += [f"        {s}: TsnSwitch {{ gates: ethg[{len(eth[s])}]; }}" for s in sw]
ned += ["    connections:"]
ned += [f"        {u}.ethg[{eth[u][v]}] <--> EthernetLink {{ length = 0m; }} <--> {v}.ethg[{eth[v][u]}];" for u, v in wires]
ned += ["}"]
(wd / "Mem.ned").write_text("\n".join(ned) + "\n")

flows = ["g"] + [f"c{i}_{m}" for i in range(1, N) for m in range(F)]
vl = {f: j + 1 for j, f in enumerate(flows)}
dport = {f: 30000 + j for j, f in enumerate(flows)}
dst = {"g": "D", **{f"c{i}_{m}": f"D{i}" for i in range(1, N) for m in range(F)}}
ini = ["[General]", "network = Mem", f"sim-time-limit = {sim}s",
       "*.macForwardingTableConfigurator.typename = \"\"",
       "**.eth[*].bitrate = 1Gbps",
       "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector",
       "**.app[*].sink.packetLifeTime:vector.vector-recording = true",
       "**.vector-recording = false", "**.result-recording-modes = -",
       f"*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [{', '.join(str(vl[f]) for f in flows)}]",
       f"*.*.eth[*].macLayer.queue.numTrafficClasses = {num_classes(a.arch)}",
       "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
       "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1"]
ini += egress(a.arch, sw + ["G"], sw, IDLE)
for s in sw + ["D"] + [f"D{i}" for i in range(1, N)]:
    ini.append(f"*.{s}.hasIncomingStreams = true")
ini.append("*.*.bridging.streamFilter.ingress.classifier.mode = \"ind\"")
ini += ["*.G.numApps = 1", "*.G.hasOutgoingStreams = true",
        "*.G.app[0].typename = \"UdpSourceApp\"", "*.G.app[0].io.destAddress = \"D\"",
        f"*.G.app[0].io.destPort = {dport['g']}", f"*.G.app[0].source.packetLength = {a.payload}B",
        f"*.G.app[0].source.productionInterval = {T * 1e9:.3f}ns",
        "*.G.bridging.streamIdentifier.identifier.mapping = [{stream: \"g\", packetFilter: expr(udp.destPort == 30000)}]",
        "*.G.bridging.streamCoder.encoder.mapping = [{stream: \"g\", pcp: 4, vlan: 1}]"]
for i in range(1, N):
  for m in range(F):
    h, f = f"C{i}_{m}", f"c{i}_{m}"
    st = starts[i - 1]
    ini += [f"*.{h}.numApps = 1", f"*.{h}.hasOutgoingStreams = true",
            f"*.{h}.app[0].typename = \"UdpBasicApp\"", f"*.{h}.app[0].destAddresses = \"{dst[f]}\"",
            f"*.{h}.app[0].destPort = {dport[f]}", f"*.{h}.app[0].messageLength = 1472B",
            f"*.{h}.app[0].sendInterval = 1us", f"*.{h}.app[0].startTime = {st * 1e9:.0f}ns",
            f"*.{h}.app[0].stopTime = {(st + (a.k - 0.5) * 1e-6) * 1e9:.0f}ns",
            f"*.{h}.bridging.streamIdentifier.identifier.mapping = [{{stream: \"{f}\", packetFilter: expr(udp.destPort == {dport[f]})}}]",
            f"*.{h}.bridging.streamCoder.encoder.mapping = [{{stream: \"{f}\", pcp: 4, vlan: {vl[f]}}}]"]
sinks = {}
for f in flows:
    sinks.setdefault(dst[f], []).append(f)
for d, fl in sinks.items():
    ini.append(f"*.{d}.numApps = {len(fl)}")
    for q, f in enumerate(fl):
        ini += [f"*.{d}.app[{q}].typename = \"UdpSinkApp\"", f"*.{d}.app[{q}].io.localPort = {dport[f]}"]
nxt = {}
for j, s in enumerate(sw, start=1):
    nxt[s] = {"g": sw[j] if j < N else "D"}
    for m in range(F):
        if j < N:
            nxt[s][f"c{j}_{m}"] = sw[j]
        if j > 1:
            nxt[s][f"c{j-1}_{m}"] = f"D{j-1}"
for j, s in enumerate(sw, start=1):
    fl = sorted(nxt[s])
    ini += [f"*.{s}.bridging.directionReverser.reverser.excludeEncapsulationProtocols = [\"ieee8021qctag\"]",
            f"*.{s}.bridging.streamCoder.decoder.mapping = [" + ", ".join(f"{{vlan: {vl[f]}, stream: \"{f}\"}}" for f in fl) + "]",
            f"*.{s}.bridging.streamCoder.encoder.mapping = [" + ", ".join(f"{{stream: \"{f}\", pcp: 4, vlan: {vl[f]}}}" for f in fl) + "]",
            f"*.{s}.macTable.forwardingTable = [" + ", ".join(
                f"{{address: \"{dst[f]}\", vlan: {vl[f]}, interface: \"eth{eth[s][nxt[s][f]]}\"}}" for f in fl) + "]",
            ]
    if not REG:
        continue
    ini += [f"*.{s}.hasIngressTrafficFiltering = true",
            f"*.{s}.bridging.streamFilter.ingress.numStreams = {len(fl)}",
            f"*.{s}.bridging.streamFilter.ingress.classifier.mapping = {{" + ", ".join(f"\"{f}\": {q}" for q, f in enumerate(fl)) + "}",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].typename = \"{'GroupEligibilityTimeMeter' if a.regulator == 'group' else 'EligibilityTimeMeter'}\"",
            f"*.{s}.bridging.streamFilter.ingress.filter[*].typename = \"EligibilityTimeFilter\"",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].packetOverheadLength = {WIRE_EXTRA}b"]
    for q, f in enumerate(fl):
        if a.regulator == "group":
            ini.append(f"*.{s}.bridging.streamFilter.ingress.meter[{q}].groupEligibilityTimeTableModule = \"^.^.^.^.^.tbl{s}{'' if a.ir_grouping == 'port' else '_' + str(eth[s][nxt[s][f]])}\"")
        cir, cbs = (cir_g, gbits) if f == "g" else (r_c, a.k * cbits)
        if f == "g" and graded:
            cir = rate_g / (1 - a.eta) ** j
        ini += [f"*.{s}.bridging.streamFilter.ingress.meter[{q}].committedInformationRate = {cir:.3f}bps",
                f"*.{s}.bridging.streamFilter.ingress.meter[{q}].committedBurstSize = {int(cbs)}b"]
(wd / "omnetpp.ini").write_text("\n".join(ini) + "\n")

sca = run_inet(wd, sim)
vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
vid = None
for ln in vec:
    m = re.match(r'vector (\d+) Mem\.D\.app\[0\]\.sink packetLifeTime:vector', ln)
    if m:
        vid = m.group(1)
pts = [(float(p[2]), float(p[3])) for p in (ln.split() for ln in vec) if len(p) == 4 and p[0] == vid]
edges = [0.0] + starts + [sim + 1]
per = []
for i in range(R + 1):
    v = [d for t, d in pts if edges[i] <= t < edges[i + 1]]
    per.append(max(v) if v else 0.0)
# a packet received in regime i (i >= 2) is compared with the union of regimes i-1 and i
over_union = max(per[i] / ubounds[i - 1] for i in range(2, R + 1))
res = {"tag": tag, "switches": N, "eta": a.eta, "regulator": a.regulator, "k": a.k, "delta_s": a.delta,
       "bound_regime_us": round(max(bounds.values()) * 1e6, 1), "bound_union_us": round(max(ubounds.values()) * 1e6, 1),
       "max_delay_us": [round(x * 1e6, 1) for x in per],
       "max_over_regime_bound": round(max(per) / max(bounds.values()), 3),
       "max_over_union_bound": round(over_union, 3), "received": len(pts)}
if a.arch != "cbs_ats":
    res.update(arch=a.arch, bound_plan_us=round(pbound * 1e6, 1), max_over_plan_bound=round(max(per) / pbound, 3))
print(json.dumps(res), flush=True)
with open(a.out, "a") as fh:
    fh.write(json.dumps(res) + "\n")
