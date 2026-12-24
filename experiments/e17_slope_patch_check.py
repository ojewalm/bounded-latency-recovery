"""E17: check the INET idle-slope schedule against a hand computation.

G - X1 - D. G sends class A frames faster than the idle slope, so the CBS
queue of X1 -> D stays backlogged. The idle slope of that port changes from
I1 to I2 at t_c (credit kept). With a backlogged queue and no other traffic,
frame starts follow the CBS rules of 802.1Q 8.6.8.2: a frame starts when the
credit reaches 0, the credit falls at I - c during a frame and rises at I
between frames. We compute the start times from these rules with a
piecewise-constant I and compare the predicted inter-arrival times at D with
INET's, for several change instants within a frame and between frames.
The wire length per frame is calibrated from the steady gap before t_c.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--i1", type=float, default=500e6)
ap.add_argument("--i2", type=float, default=200e6)
ap.add_argument("--tc", type=float, default=0.001)
ap.add_argument("--out", default=str(ROOT / "results" / "e17_slope_check.jsonl"))
a = ap.parse_args()
C = 1e9
sim = 0.002
tag = f"i{a.i1/1e6:g}_{a.i2/1e6:g}_tc{a.tc*1e9:.0f}"
wd = ROOT / "results" / "e17" / tag
wd.mkdir(parents=True, exist_ok=True)
ned = ["import inet.networks.base.TsnNetworkBase;", "import inet.node.ethernet.EthernetLink;",
       "import inet.node.tsn.TsnDevice;", "import inet.node.tsn.TsnSwitch;", "",
       "network Chk extends TsnNetworkBase", "{", "    submodules:",
       "        G: TsnDevice { gates: ethg[1]; }", "        D: TsnDevice { gates: ethg[1]; }",
       "        X1: TsnSwitch { gates: ethg[2]; }", "    connections:",
       "        G.ethg[0] <--> EthernetLink { length = 0m; } <--> X1.ethg[0];",
       "        X1.ethg[1] <--> EthernetLink { length = 0m; } <--> D.ethg[0];", "}"]
(wd / "Chk.ned").write_text("\n".join(ned) + "\n")
ini = ["[General]", "network = Chk", f"sim-time-limit = {sim}s",
       "*.macForwardingTableConfigurator.typename = \"\"",
       "**.eth[*].bitrate = 1Gbps",
       "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector",
       "**.app[*].sink.packetLifeTime:vector.vector-recording = true",
       "**.vector-recording = false", "**.result-recording-modes = -",
       "*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [1]",
       "*.*.eth[*].macLayer.queue.numTrafficClasses = 2",
       "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
       "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1",
       "*.X1.hasEgressTrafficShaping = true",
       "*.X1.eth[*].macLayer.queue.transmissionGate[1].typename = \"Ieee8021qCreditBasedGate\"",
       f"*.X1.eth[*].macLayer.queue.transmissionGate[1].idleSlope = {a.i1 / 1e6:g}Mbps",
       f"*.X1.eth[1].macLayer.queue.transmissionGate[1].rateSchedule = \"{a.tc:.9f} {a.i2:.1f} {C - a.i2:.1f} 1e300\"",
       "*.X1.hasIncomingStreams = true", "*.D.hasIncomingStreams = true",
       "*.G.numApps = 1", "*.G.hasOutgoingStreams = true",
       "*.G.app[0].typename = \"UdpSourceApp\"", "*.G.app[0].io.destAddress = \"D\"",
       "*.G.app[0].io.destPort = 30000", "*.G.app[0].source.packetLength = 1000B",
       "*.G.app[0].source.productionInterval = 9us",
       "*.G.bridging.streamIdentifier.identifier.mapping = [{stream: \"g\", packetFilter: expr(udp.destPort == 30000)}]",
       "*.G.bridging.streamCoder.encoder.mapping = [{stream: \"g\", pcp: 4, vlan: 1}]",
       "*.D.numApps = 1", "*.D.app[0].typename = \"UdpSinkApp\"", "*.D.app[0].io.localPort = 30000",
       "*.X1.bridging.directionReverser.reverser.excludeEncapsulationProtocols = [\"ieee8021qctag\"]",
       "*.X1.bridging.streamCoder.decoder.mapping = [{vlan: 1, stream: \"g\"}]",
       "*.X1.bridging.streamCoder.encoder.mapping = [{stream: \"g\", pcp: 4, vlan: 1}]",
       "*.X1.macTable.forwardingTable = [{address: \"D\", vlan: 1, interface: \"eth1\"}]"]
(wd / "omnetpp.ini").write_text("\n".join(ini) + "\n")
run_inet(wd, sim)
vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
vid = next(m.group(1) for ln in vec for m in [re.match(r'vector (\d+) Chk\.D\.app\[0\]\.sink packetLifeTime:vector', ln)] if m)
arr = [float(p[2]) for p in (ln.split() for ln in vec) if len(p) == 4 and p[0] == vid]
gaps = [y - x for x, y in zip(arr, arr[1:])]

# calibrate: steady gap before the change is Lw / I1 (frame starts at credit 0)
pre = [g for x, g in zip(arr[1:], gaps) if 0.0003 < x < a.tc - 0.00005]
g1 = sorted(pre)[len(pre) // 2]
Lw = g1 * a.i1                       # bits charged per frame
tx = Lw / C                          # transmission time of one frame
# frame-start times: a frame is received at D one transmission time without the
# 12-byte inter-frame gap after it starts at X1 (zero-length links); the credit
# is charged for the transmission including the gap
k0 = max(i for i, x in enumerate(arr) if x < a.tc - 0.0001)
d_rx = (Lw - 96) / C
off = arr[k0] - d_rx
pred = [0.0]
t, credit = 0.0, 0.0  # relative to the start of frame k0, credit 0 at its start
while len(pred) < len(arr) - k0:
    # transmission: credit falls at I(u) - c for tx
    end = t + tx
    tc_rel = a.tc - off
    if t < tc_rel < end:
        credit += (a.i1 - C) * (tc_rel - t) + (a.i2 - C) * (end - tc_rel)
    else:
        credit += ((a.i1 if end <= tc_rel else a.i2) - C) * tx
    t = end
    # idle: credit rises at I until it reaches 0
    if credit < 0:
        if t < tc_rel:
            need = -credit / a.i1
            if t + need <= tc_rel:
                t += need
            else:
                credit += a.i1 * (tc_rel - t)
                t = tc_rel + (-credit) / a.i2
        else:
            t += -credit / a.i2
    credit = 0.0
    pred.append(t)
meas = [x - d_rx - off for x in arr[k0:]]
err = max(abs(p - m) for p, m in zip(pred, meas))
res = {"tag": tag, "i1": a.i1, "i2": a.i2, "tc": a.tc, "frames": len(meas), "wire_bits": round(Lw, 3),
       "gap_before_us": round(g1 * 1e6, 4), "gap_after_us": round(sorted(gaps[-20:])[10] * 1e6, 4),
       "max_abs_error_ns": round(err * 1e9, 3)}
print(json.dumps(res), flush=True)
with open(a.out, "a") as fh:
    fh.write(json.dumps(res) + "\n")
