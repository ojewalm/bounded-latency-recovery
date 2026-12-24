"""E41: cross-flow memory of interleaved regulators (IR), in INET.

Line  G - X1 - X2 - X3 - X4 - D as in E10, with cross hosts C1@X1 -> D1@X2,
C2@X2 -> D2@X3, C3@X3 -> D3@X4.
- Host G sources two flows to D over the same path, so g and p share the
  IR (same input port, output port and class) at every switch X1..X4.
- g: periodic frames at exactly its regulated rate (no slack).
- p: periodic frames at (1 - eta_p) of its regulated rate (slack eta_p),
  offset by half a period from g.
- Regime i (i = 1, 2, 3): the state is {g, p, c_i}. c_i sends one burst of
  k frames at line rate through port X_i -> X_{i+1}. Bursts are Delta apart.
- Each regime is certified by certnet.certify. We report the bound of p per
  regime and the bound of p for the union of two consecutive regimes.
Arms: ir (GroupEligibilityTimeMeter, one IR per input port, output port and
class), per (EligibilityTimeMeter per flow), ir-graded (IR, every flow f
regulated at rate_f / (1 - eta_gr)^k at its k-th switch).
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
ap.add_argument("--arm", default="ir", choices=["ir", "per", "ir-graded"])
ap.add_argument("--eta-p", type=float, default=0.01, help="slack of p")
ap.add_argument("--eta-gr", type=float, default=0.01, help="per-hop rate step of the graded arm")
ap.add_argument("--k", type=int, default=20, help="frames per burst")
ap.add_argument("--delta", type=float, default=0.05, help="time between bursts (s)")
ap.add_argument("--offsets", default="0,0,0", help="burst phase offsets in us, one per hop")
ap.add_argument("--period", type=float, default=100e-6)
ap.add_argument("--payload", type=int, default=1000)
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
a = ap.parse_args()
REG = regulated(a.arch)
PORTG = a.arch == "tas_ats"     # 802.1Q 8.6.5.6: one scheduler group per reception port

C = 1e9; IDLE = 0.5 * C
T = a.period
bits = wire_bits(a.payload); cbits = wire_bits(1472)
src_rate = {"g": bits / T, "p": (1 - a.eta_p) * bits / T}
graded = a.arm == "ir-graded"


def reg_rate(f, hop):
    """Regulator rate of flow f at its hop-th switch (1..4)."""
    if graded:
        return src_rate[f] / (1 - a.eta_gr) ** hop
    return bits / T  # g: exactly its source rate; p: source rate / (1 - eta_p)


cert_rate = {f: reg_rate(f, 4) for f in ("g", "p")}
r_c = 1e6
t1 = 0.02
starts = [t1 + i * a.delta for i in range(3)]
offs = [float(x) * 1e-6 for x in a.offsets.split(",")]
sim = starts[-1] + a.delta

# ----- certified bounds of p (and g) per regime and per union of consecutive regimes -----
def model(regimes):
    nodes = ["G", "X1", "X2", "X3", "X4", "D"]
    links = list(zip(nodes[:-1], nodes[1:])) + [("C1", "X1"), ("X2", "D1"), ("C2", "X2"), ("X3", "D2"),
                                               ("C3", "X3"), ("X4", "D3")]
    ports = {l: Port(capacity=C, idle_slope={"A": IDLE}, be_max_packet=0.0) for l in links}
    n = Network(ports, {}, frozenset(["G", "D", "C1", "C2", "C3", "D1", "D2", "D3"]))
    configure(n, a.arch)
    for f in ("g", "p"):
        n.flows[f] = Flow(f, "A", nodes, cert_rate[f], bits, bits, bits, regulation="LB", deadline=1.0)
    for i in regimes:
        cp = [f"C{i}", f"X{i}", f"X{i+1}", f"D{i}"]
        n.flows[f"c{i}"] = Flow(f"c{i}", "A", cp, r_c, a.k * cbits, cbits, cbits, regulation="LB", deadline=1.0)
    return n


def bound(regimes):
    c = certify(model(regimes))
    assert c.accepted, f"regimes {regimes} not certified"
    return c.flow_bounds


bnd = {i: bound([i]) for i in (1, 2, 3)}
ubnd = {i: bound([i - 1, i]) for i in (2, 3)}
pc = plan_certs([model([1]), model([1, 2]), model([2]), model([2, 3]), model([3])])
pbound_p = max(c.flow_bounds["p"] for c in pc)

# ----- INET -----
tag = f"{a.arm}_etap{a.eta_p}_k{a.k}_d{a.delta}_o{a.offsets.replace(',', '-')}" + ("" if a.arch == "cbs_ats" else f"_{a.arch}")
wd = ROOT / "results" / "e41" / tag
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
# one GroupEligibilityTimeTable per output port; inside it INET keys the group by input port and PCP,
# so each IR is one (input port, output port, class) triple.
ned = ["import inet.networks.base.TsnNetworkBase;", "import inet.node.ethernet.EthernetLink;",
       "import inet.node.tsn.TsnDevice;", "import inet.node.tsn.TsnSwitch;",
       "import inet.protocolelement.shaper.GroupEligibilityTimeTable;", "",
       "network Mem extends TsnNetworkBase", "{", "    submodules:"]
ned += [f"        tbl{s}{'' if PORTG else f'_{o}'}: GroupEligibilityTimeTable;" for s in sw for o in ([0] if PORTG else range(len(eth[s])))]
ned += [f"        {h}: TsnDevice {{ gates: ethg[{len(eth[h])}]; }}" for h in hosts]
ned += [f"        {s}: TsnSwitch {{ gates: ethg[{len(eth[s])}]; }}" for s in sw]
ned += ["    connections:"]
ned += [f"        {u}.ethg[{eth[u][v]}] <--> EthernetLink {{ length = 0m; }} <--> {v}.ethg[{eth[v][u]}];" for u, v in wires]
ned += ["}"]
(wd / "Mem.ned").write_text("\n".join(ned) + "\n")

vl = {"g": 1, "c1": 2, "c2": 3, "c3": 4, "p": 5}
dport = {"g": 30000, "c1": 30001, "c2": 30002, "c3": 30003, "p": 30004}
dst = {"g": "D", "p": "D", "c1": "D1", "c2": "D2", "c3": "D3"}
ini = ["[General]", "network = Mem", f"sim-time-limit = {sim}s",
       "*.macForwardingTableConfigurator.typename = \"\"",
       "**.eth[*].bitrate = 1Gbps",
       "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector",
       "**.app[*].sink.packetLifeTime:vector.vector-recording = true",
       "**.vector-recording = false", "**.result-recording-modes = -",
       "*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [1, 2, 3, 4, 5]",
       f"*.*.eth[*].macLayer.queue.numTrafficClasses = {num_classes(a.arch)}",
       "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
       "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1"]
ini += egress(a.arch, sw + ["G"], sw, IDLE)
for s in sw + ["D", "D1", "D2", "D3"]:
    ini.append(f"*.{s}.hasIncomingStreams = true")
ini.append("*.*.bridging.streamFilter.ingress.classifier.mode = \"ind\"")
# sources: g and p from G
ini += ["*.G.numApps = 2", "*.G.hasOutgoingStreams = true"]
for j, f in enumerate(("g", "p")):
    ini += [f"*.G.app[{j}].typename = \"UdpSourceApp\"", f"*.G.app[{j}].io.destAddress = \"D\"",
            f"*.G.app[{j}].io.destPort = {dport[f]}", f"*.G.app[{j}].source.packetLength = {a.payload}B",
            f"*.G.app[{j}].source.productionInterval = {bits / src_rate[f] * 1e9:.3f}ns"]
ini += ["*.G.app[1].source.initialProductionOffset = %.0fns" % (T / 2 * 1e9),
        "*.G.bridging.streamIdentifier.identifier.mapping = [{stream: \"g\", packetFilter: expr(udp.destPort == 30000)}, "
        "{stream: \"p\", packetFilter: expr(udp.destPort == 30004)}]",
        "*.G.bridging.streamCoder.encoder.mapping = [{stream: \"g\", pcp: 4, vlan: 1}, {stream: \"p\", pcp: 4, vlan: 5}]"]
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
ini += ["*.D.numApps = 2"] + [f"*.D.app[{j}].typename = \"UdpSinkApp\"" for j in (0, 1)] + \
       ["*.D.app[0].io.localPort = 30000", "*.D.app[1].io.localPort = 30004"]
for d, f in (("D1", "c1"), ("D2", "c2"), ("D3", "c3")):
    ini += [f"*.{d}.numApps = 1", f"*.{d}.app[0].typename = \"UdpSinkApp\"", f"*.{d}.app[0].io.localPort = {dport[f]}"]
nxt = {"X1": {"g": "X2", "p": "X2", "c1": "X2"}, "X2": {"g": "X3", "p": "X3", "c1": "D1", "c2": "X3"},
       "X3": {"g": "X4", "p": "X4", "c2": "D2", "c3": "X4"}, "X4": {"g": "D", "p": "D", "c3": "D3"}}
meter = "EligibilityTimeMeter" if a.arm == "per" else "GroupEligibilityTimeMeter"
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
            f"*.{s}.bridging.streamFilter.ingress.meter[*].typename = \"{meter}\"",
            f"*.{s}.bridging.streamFilter.ingress.filter[*].typename = \"EligibilityTimeFilter\"",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].packetOverheadLength = {WIRE_EXTRA}b"]
    for j, f in enumerate(fl):
        if a.arm != "per":
            ini.append(f"*.{s}.bridging.streamFilter.ingress.meter[{j}].groupEligibilityTimeTableModule = \"^.^.^.^.^.tbl{s}{'' if PORTG else '_' + str(eth[s][nxt[s][f]])}\"")
        if f in ("g", "p"):
            cir, cbs = reg_rate(f, int(s[1:])), bits
        else:
            cir, cbs = r_c, a.k * cbits
        ini += [f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedInformationRate = {cir:.3f}bps",
                f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedBurstSize = {int(cbs)}b"]
(wd / "omnetpp.ini").write_text("\n".join(ini) + "\n")

sca = run_inet(wd, sim)
vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
vid = {}
for ln in vec:
    m = re.match(r'vector (\d+) Mem\.D\.app\[(\d)\]\.sink packetLifeTime:vector', ln)
    if m:
        vid[m.group(1)] = "gp"[int(m.group(2))]
pts = {"g": [], "p": []}
for p_ in (ln.split() for ln in vec):
    if len(p_) == 4 and p_[0] in vid:
        pts[vid[p_[0]]].append((float(p_[2]), float(p_[3])))
edges = [0.0] + starts + [sim + 1]
obs = {}
for f in ("g", "p"):
    per = []
    for i in range(4):
        v = [d for t, d in pts[f] if edges[i] <= t < edges[i + 1]]
        per.append(round(max(v) * 1e6, 1) if v else None)
    obs[f] = dict(zip(["before", "regime1", "regime2", "regime3"], per))
us = lambda x: round(x * 1e6, 1)
rows = []
for i in (1, 2, 3):
    o, b = obs["p"][f"regime{i}"], us(bnd[i]["p"])
    ub = us(ubnd[i]["p"]) if i > 1 else None
    rows.append({"regime": i, "obs_p_us": o, "obs_g_us": obs["g"][f"regime{i}"], "bound_p_us": b,
                 "bound_g_us": us(bnd[i]["g"]), "union_bound_p_us": ub,
                 "p_obs_over_bound": round(o / b, 3), "p_obs_over_union": round(o / ub, 3) if ub else None})
rcv = {d: sum(float(x) for x in re.findall(rf'scalar Mem\.{d}\.app\[\d\]\.sink packetLifeTime:count (\S+)', sca.read_text()))
       for d in ("D", "D1", "D2", "D3")}
res = {"tag": tag, "arm": a.arm, "eta_p": a.eta_p, "eta_gr": a.eta_gr if graded else None, "k": a.k,
       "delta_s": a.delta, "offsets_us": a.offsets,
       "rates_bps": {"g_src": src_rate["g"], "p_src": src_rate["p"],
                     "g_reg": [reg_rate("g", h) for h in (1, 2, 3, 4)], "p_reg": [reg_rate("p", h) for h in (1, 2, 3, 4)]},
       "before_us": {"g": obs["g"]["before"], "p": obs["p"]["before"]}, "rows": rows,
       "p_max_over_bound": max(r["p_obs_over_bound"] for r in rows), "received": rcv}
if a.arch != "cbs_ats":
    pmax = max(r["obs_p_us"] for r in rows)
    res.update(arch=a.arch, plan_bound_p_us=us(pbound_p), p_max_over_plan_bound=round(pmax / us(pbound_p), 3),
               p_max_over_union=max(r["p_obs_over_union"] for r in rows if r["p_obs_over_union"]))
print(json.dumps(res))
(wd / "summary.json").write_text(json.dumps(res, indent=1))
