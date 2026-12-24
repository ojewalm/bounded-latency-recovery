"""E10: regulator memory across reconfigurations, in INET.

Line  G - X1 - X2 - X3 - X4 - D, with cross hosts C1@X1 -> D1@X2,
C2@X2 -> D2@X3, C3@X3 -> D3@X4.
- g: periodic frames at exactly its regulated rate (eta = 0) or at
  (1 - eta) of it.
- Regime i (i = 1, 2, 3): the state is {g, c_i}. c_i sends one burst of k
  frames at line rate through port X_i -> X_{i+1}; c_i is a certified flow
  with leaky bucket (r_c, k frames). Consecutive bursts are Delta apart.
- Each regime is certified by the analysis of [34] (certnet.certify). We
  report the measured worst-case end-to-end delay of g per regime and
  compare it with the certified bound of that regime.
Regulators: per-stream (INET EligibilityTimeMeter) or interleaved
(GroupEligibilityTimeMeter) at every switch ingress; CBS on switch ports.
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
ap.add_argument("--eta", type=float, default=0.0)
ap.add_argument("--regulator", default="per", choices=["per", "group"])
ap.add_argument("--k", type=int, default=20, help="frames per burst")
ap.add_argument("--delta", type=float, default=0.05, help="time between bursts (s)")
ap.add_argument("--offsets", default="0,0,0", help="burst phase offsets in us, one per hop")
ap.add_argument("--period", type=float, default=100e-6)
ap.add_argument("--payload", type=int, default=1000)
ap.add_argument("--tag", default="")
ap.add_argument("--json-only", action="store_true")
ap.add_argument("--ir-grouping", default="ijk", choices=["ijk", "port"],
                help="group regulators: one table per output port (ijk) or per switch (802.1Q-2022)")
ap.add_argument("--graded", action="store_true", help="A7: regulator at the k-th switch of g at rate_g / (1 - eta)^k")
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
a = ap.parse_args()
if a.arch == "tas_ats":
    a.ir_grouping = "port"          # 802.1Q 8.6.5.6 scheduler groups
REG = regulated(a.arch)

C = 1e9; IDLE = 0.5 * C
T = a.period
gbits = wire_bits(a.payload); cbits = wire_bits(1472)
rate_g = gbits / T                    # source rate
cir_g = rate_g / (1 - a.eta) ** (4 if a.graded else 1)   # regulated (certified) rate
r_c = 1e6
t1 = 0.02
starts = [t1 + i * a.delta for i in range(3)]
offs = [float(x) * 1e-6 for x in a.offsets.split(",")]
sim = starts[-1] + a.delta

# ----- certified bounds per regime (model of [34]) -----
def model(regime):
    nodes = ["G", "X1", "X2", "X3", "X4", "D"]
    links = list(zip(nodes[:-1], nodes[1:])) + [("C1", "X1"), ("X2", "D1"), ("C2", "X2"), ("X3", "D2"),
                                               ("C3", "X3"), ("X4", "D3")]
    ports = {l: Port(capacity=C, idle_slope={"A": IDLE}, be_max_packet=0.0) for l in links}
    n = Network(ports, {}, frozenset(["G", "D", "C1", "C2", "C3", "D1", "D2", "D3"]))
    configure(n, a.arch)
    n.flows["g"] = Flow("g", "A", nodes, cir_g, gbits, gbits, gbits, regulation="LB", deadline=1.0)
    i = regime
    cp = [f"C{i}", f"X{i}", f"X{i+1}", f"D{i}"]
    n.flows[f"c{i}"] = Flow(f"c{i}", "A", cp, r_c, a.k * cbits, cbits, cbits, regulation="LB", deadline=1.0)
    return n

bounds = {}
for i in (1, 2, 3):
    c = certify(model(i))
    assert c.accepted, f"regime {i} not stable"
    bounds[i] = c.flow_bounds["g"]
deadline = max(bounds.values())
pcerts = plan_certs([model(1), model(2), model(3)])     # joint bound over the regimes (no regulators: upstream delays of earlier regimes)
pbound = max(c.flow_bounds["g"] for c in pcerts)

# ----- INET -----
tag = f"eta{a.eta}_{a.regulator}_k{a.k}_d{a.delta}_o{a.offsets.replace(',', '-')}{'_graded' if a.graded else ''}{'_ijk' if a.regulator == 'group' and a.ir_grouping == 'ijk' else ''}{a.tag}" + ("" if a.arch == "cbs_ats" else f"_{a.arch}")
wd = ROOT / "results" / "e10" / tag
wd.mkdir(parents=True, exist_ok=True)
eth = {}
def port(u, v):
    eth.setdefault(u, {}); eth.setdefault(v, {})
    eth[u][v] = len(eth[u]); eth[v][u] = len(eth[v])
wires = [("G", "X1"), ("C1", "X1"), ("X1", "X2"), ("X2", "D1"), ("C2", "X2"), ("X2", "X3"), ("X3", "D2"),
         ("C3", "X3"), ("X3", "X4"), ("X4", "D3"), ("X4", "D")]
for u, v in wires:
    port(u, v)
sw = ["X1", "X2", "X3", "X4"]; hosts = ["G", "C1", "C2", "C3", "D", "D1", "D2", "D3"]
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

vl = {"g": 1, "c1": 2, "c2": 3, "c3": 4}
dport = {"g": 30000, "c1": 30001, "c2": 30002, "c3": 30003}
dst = {"g": "D", "c1": "D1", "c2": "D2", "c3": "D3"}
ini = ["[General]", "network = Mem", f"sim-time-limit = {sim}s",
       "*.macForwardingTableConfigurator.typename = \"\"",
       "**.eth[*].bitrate = 1Gbps",
       "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector",
       "**.app[*].sink.packetLifeTime:vector.vector-recording = true",
       "**.vector-recording = false", "**.result-recording-modes = -",
       "*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [1, 2, 3, 4]",
       f"*.*.eth[*].macLayer.queue.numTrafficClasses = {num_classes(a.arch)}",
       "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
       "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1"]
ini += egress(a.arch, sw + ["G"], sw, IDLE)
for s in sw + ["D", "D1", "D2", "D3"]:
    ini.append(f"*.{s}.hasIncomingStreams = true")
ini.append("*.*.bridging.streamFilter.ingress.classifier.mode = \"ind\"")
# sources
ini += ["*.G.numApps = 1", "*.G.hasOutgoingStreams = true",
        "*.G.app[0].typename = \"UdpSourceApp\"", "*.G.app[0].io.destAddress = \"D\"",
        f"*.G.app[0].io.destPort = {dport['g']}", f"*.G.app[0].source.packetLength = {a.payload}B",
        f"*.G.app[0].source.productionInterval = {T * 1e9:.3f}ns",
        "*.G.bridging.streamIdentifier.identifier.mapping = [{stream: \"g\", packetFilter: expr(udp.destPort == 30000)}]",
        "*.G.bridging.streamCoder.encoder.mapping = [{stream: \"g\", pcp: 4, vlan: 1}]"]
for i in (1, 2, 3):
    h, f = f"C{i}", f"c{i}"
    st = starts[i - 1] + offs[i - 1]
    ini += [f"*.{h}.numApps = 1", f"*.{h}.hasOutgoingStreams = true",
            f"*.{h}.app[0].typename = \"UdpBasicApp\"", f"*.{h}.app[0].destAddresses = \"{dst[f]}\"",
            f"*.{h}.app[0].destPort = {dport[f]}", f"*.{h}.app[0].messageLength = 1472B",
            f"*.{h}.app[0].sendInterval = 1us", f"*.{h}.app[0].startTime = {st * 1e9:.0f}ns",
            f"*.{h}.app[0].stopTime = {(st + (a.k - 0.5) * 1e-6) * 1e9:.0f}ns",
            f"*.{h}.bridging.streamIdentifier.identifier.mapping = [{{stream: \"{f}\", packetFilter: expr(udp.destPort == {dport[f]})}}]",
            f"*.{h}.bridging.streamCoder.encoder.mapping = [{{stream: \"{f}\", pcp: 4, vlan: {vl[f]}}}]"]
for d, f in (("D", "g"), ("D1", "c1"), ("D2", "c2"), ("D3", "c3")):
    ini += [f"*.{d}.numApps = 1", f"*.{d}.app[0].typename = \"UdpSinkApp\"", f"*.{d}.app[0].io.localPort = {dport[f]}"]
# switches: forwarding, coding, ATS
nxt = {"X1": {"g": "X2", "c1": "X2"}, "X2": {"g": "X3", "c1": "D1", "c2": "X3"},
       "X3": {"g": "X4", "c2": "D2", "c3": "X4"}, "X4": {"g": "D", "c3": "D3"}}
for s in sw:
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
            f"*.{s}.bridging.streamFilter.ingress.classifier.mapping = {{" + ", ".join(f"\"{f}\": {j}" for j, f in enumerate(fl)) + "}",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].typename = \"{'GroupEligibilityTimeMeter' if a.regulator == 'group' else 'EligibilityTimeMeter'}\"",
            f"*.{s}.bridging.streamFilter.ingress.filter[*].typename = \"EligibilityTimeFilter\"",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].packetOverheadLength = {WIRE_EXTRA}b"]
    for j, f in enumerate(fl):
        if a.regulator == "group":
            tb = f"tbl{s}" if a.ir_grouping == "port" else f"tbl{s}_{eth[s][nxt[s][f]]}"
            ini.append(f"*.{s}.bridging.streamFilter.ingress.meter[{j}].groupEligibilityTimeTableModule = \"^.^.^.^.^.{tb}\"")
        cir, cbs = (cir_g, gbits) if f == "g" else (r_c, a.k * cbits)
        if f == "g" and a.graded:
            cir = rate_g / (1 - a.eta) ** int(s[1:])
        ini += [f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedInformationRate = {cir:.3f}bps",
                f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedBurstSize = {int(cbs)}b"]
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
for i in range(4):
    v = [d for t, d in pts if edges[i] <= t < edges[i + 1]]
    per.append(round(max(v) * 1e6, 1) if v else None)
last = round(pts[-1][1] * 1e6, 1)
rcv = {d: sum(float(x) for x in re.findall(rf'scalar Mem\.{d}\.app\[0\]\.sink packetLifeTime:count (\S+)', sca.read_text()))
       for d in ("D", "D1", "D2", "D3")}
res = {"tag": tag, "eta": a.eta, "graded": a.graded, "regulator": a.regulator, "k": a.k, "delta_s": a.delta, "offsets_us": a.offsets,
       "bound_regime_us": {i: round(b * 1e6, 1) for i, b in bounds.items()},
       "max_delay_us": {"before": per[0], "regime1": per[1], "regime2": per[2], "regime3": per[3]},
       "last_packet_us": last, "max_over_bound": round(max(x for x in per if x) / (deadline * 1e6), 3),
       "received": rcv}
if a.arch != "cbs_ats":
    res.update(arch=a.arch, bound_plan_us=round(pbound * 1e6, 1), max_over_plan_bound=round(max(x for x in per if x) / (pbound * 1e6), 3))
print(json.dumps(res))
(wd / "summary.json").write_text(json.dumps(res, indent=1))
