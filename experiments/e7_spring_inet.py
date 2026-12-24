"""E7: the Spring adversary of [36] in INET.

Topology  H --X==(short 0 m | long, delay d)==M -- R -- D
- H sends three flows f1, f2, f3 with contract gamma_{r,b}, b = one frame,
  r = b/I, as six periodic UDP sources (two per flow) whose offsets follow
  Table IV of [36] (sequence A).
- X forwards the second f1 packet of each period on the short link and all
  other packets on the long link (propagation delay d): this realises S1.
- R holds the regulator under test on its port to D.

Variants (--variant):
  ir           R: interleaved regulator (INET GroupEligibilityTimeMeter,
               group = input port x PCP); both f1 paths decode to stream f1
  ir_versioned as ir, but the short-path f1 packets are stream f1~1
  pfr          R: per-stream regulator (INET EligibilityTimeMeter)
  ir_fifo      as ir, but every packet takes the long link (FIFO upstream)
--merge-ats: M also runs ATS (group meters). INET keeps one token bucket per
  stream per switch, shared across input ports.
Reports the max end-to-end delay per window of the run.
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
from certnet.spring import SpringParams  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--variant", default="ir", choices=["ir", "ir_versioned", "pfr", "ir_fifo"])
ap.add_argument("--merge-ats", action="store_true")
ap.add_argument("--max-residence", type=float, default=-1.0, help="MaxResidenceTime at R in seconds (-1: off)")
ap.add_argument("--merge-perport", action="store_true", help="M keeps separate regulator state per input port (as in [34], [35, Sec. V-D])")
ap.add_argument("--I", type=float, default=200e-6)
ap.add_argument("--d", type=float, default=100e-6)
ap.add_argument("--eps", type=float, default=20e-6)
ap.add_argument("--payload", type=int, default=1430)
ap.add_argument("--sim", type=float, default=0.3)
ap.add_argument("--bitrate", default="10Gbps")
a = ap.parse_args()

p = SpringParams(a.I, a.d, a.eps); p.check()
bits = wire_bits(a.payload)
rate = bits / p.I
tag = a.variant + ("_mats" if a.merge_ats else "") + ("_perport" if a.merge_perport else "") + (f"_mrt{a.max_residence*1e6:.0f}us" if a.max_residence > 0 else "")
wd = ROOT / "results" / f"e7_{tag}"
wd.mkdir(parents=True, exist_ok=True)

ned = """import inet.networks.base.TsnNetworkBase;
import inet.node.ethernet.EthernetLink;
import inet.node.tsn.TsnDevice;
import inet.node.tsn.TsnSwitch;
import inet.protocolelement.shaper.GroupEligibilityTimeTable;

network Spring extends TsnNetworkBase
{
    submodules:
        tblX: GroupEligibilityTimeTable;
        tblM: GroupEligibilityTimeTable;
        tblR: GroupEligibilityTimeTable;
        H: TsnDevice { gates: ethg[1]; }
        X: TsnSwitch { gates: ethg[3]; }
        M: TsnSwitch { gates: ethg[3]; }
        R: TsnSwitch { gates: ethg[2]; }
        D: TsnDevice { gates: ethg[1]; }
    connections:
        H.ethg[0] <--> EthernetLink { length = 0m; } <--> X.ethg[0];
        X.ethg[1] <--> EthernetLink { length = 0m; } <--> M.ethg[0];
        X.ethg[2] <--> EthernetLink { length = %dm; } <--> M.ethg[1];
        M.ethg[2] <--> EthernetLink { length = 0m; } <--> R.ethg[0];
        R.ethg[1] <--> EthernetLink { length = 0m; } <--> D.ethg[0];
}
""" % round(p.d * 2e8)
(wd / "Spring.ned").write_text(ned)

I, d, e, tau = p.I, p.d, p.eps, p.tau
short = a.variant != "ir_fifo"
# (app name, stream at H, vlan, port, offset)
apps = [("f1a", "s1a", 1, 20001, d), ("f2a", "s2", 3, 20003, I + e), ("f1b", "s1b", 2 if short else 1, 20002, I + d),
        ("f2b", "s2", 3, 20003, 2 * I + e), ("f3a", "s3", 4, 20004, 2 * I + 2 * e), ("f3b", "s3", 4, 20004, 3 * I + 2 * e)]
# the long-path offset d is added by the link; sources emit at A_n - (S1 delay of that packet)
# so that B = A + S1 delay; here S1 delay is the link: long link delay d, short 0.
# A_n are the offsets above; emit at A_n.
f1b_stream = "f1~1" if a.variant == "ir_versioned" else "f1"
# stream identity of the short-path f1 packets per switch: X keeps them apart
# (path selection only); from the merge point M on they are f1 (unversioned)
# or f1~1 (versioned)
dec_at = {"X": {1: "f1", 2: "f1x", 3: "f2", 4: "f3"},
          "M": {1: "f1", 2: "f1x" if a.merge_perport else f1b_stream, 3: "f2", 4: "f3"},
          "R": {1: "f1", 2: f1b_stream, 3: "f2", 4: "f3"}}
ini = ["[General]", "network = Spring", f"sim-time-limit = {a.sim}s",
       "*.macForwardingTableConfigurator.typename = \"\"",
       f"**.eth[*].bitrate = {a.bitrate}",
       "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector",
       "**.app[*].sink.packetLifeTime:vector.vector-recording = true",
       "**.vector-recording = false",
       "**.result-recording-modes = -",
       "*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [1, 2, 3, 4]",
       "*.*.hasEgressTrafficShaping = true",
       "*.*.eth[*].macLayer.queue.numTrafficClasses = 2",
       "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
       "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1",
       "*.X.hasIncomingStreams = true", "*.M.hasIncomingStreams = true", "*.R.hasIncomingStreams = true", "*.D.hasIncomingStreams = true",
       "*.*.bridging.streamFilter.ingress.classifier.mode = \"ind\"",
       "*.H.numApps = 6", "*.D.numApps = 4", "*.H.hasOutgoingStreams = true"]
for k, (nm, st, vl, port, off) in enumerate(apps):
    ini += [f"*.H.app[{k}].typename = \"UdpSourceApp\"", f"*.H.app[{k}].display-name = \"{nm}\"",
            f"*.H.app[{k}].io.destAddress = \"D\"", f"*.H.app[{k}].io.destPort = {port}",
            f"*.H.app[{k}].source.packetLength = {a.payload}B",
            f"*.H.app[{k}].source.productionInterval = {tau * 1e9:.3f}ns",
            f"*.H.app[{k}].source.initialProductionOffset = {off * 1e9:.3f}ns"]
ini.append("*.H.bridging.streamIdentifier.identifier.mapping = [" + ", ".join(
    f"{{stream: \"{s}\", packetFilter: expr(udp.destPort == {pt})}}" for s, pt in
    [("s1a", 20001), ("s1b", 20002), ("s2", 20003), ("s3", 20004)]) + "]")
ini.append("*.H.bridging.streamCoder.encoder.mapping = [" + ", ".join(
    f"{{stream: \"{s}\", pcp: 4, vlan: {v}}}" for s, v in
    [("s1a", 1), ("s1b", 2 if short else 1), ("s2", 3), ("s3", 4)]) + "]")
for k, (nm, port) in enumerate([("f1a", 20001), ("f1b", 20002), ("f2", 20003), ("f3", 20004)]):
    ini += [f"*.D.app[{k}].typename = \"UdpSinkApp\"", f"*.D.app[{k}].io.localPort = {port}",
            f"*.D.app[{k}].display-name = \"{nm}\""]

fwd = {"X": {1: 2, 2: 1, 3: 2, 4: 2}, "M": {v: 2 for v in (1, 2, 3, 4)}, "R": {v: 1 for v in (1, 2, 3, 4)}}
ats = {"X": "group", "M": "group" if a.merge_ats else None, "R": "per" if a.variant == "pfr" else "group"}
for s in ("X", "M", "R"):
    dec = dec_at[s]
    enc = {}
    for v in (1, 2, 3, 4):
        enc.setdefault(dec[v], v)
    streams = sorted(enc)
    ini += [f"*.{s}.bridging.directionReverser.reverser.excludeEncapsulationProtocols = [\"ieee8021qctag\"]",
            f"*.{s}.bridging.streamCoder.decoder.mapping = [" + ", ".join(f"{{vlan: {v}, stream: \"{dec[v]}\"}}" for v in (1, 2, 3, 4)) + "]",
            f"*.{s}.bridging.streamCoder.encoder.mapping = [" + ", ".join(f"{{stream: \"{st}\", pcp: 4, vlan: {v}}}" for st, v in enc.items()) + "]",
            f"*.{s}.macTable.forwardingTable = [" + ", ".join(
                f"{{address: \"D\", vlan: {v}, interface: \"eth{i}\"}}" for v, i in fwd[s].items()) + "]"]
    if ats[s] is None:
        continue
    ini += [f"*.{s}.eth[*].macLayer.queue.queue[1].typename = \"EligibilityTimeQueue\"",
            f"*.{s}.eth[*].macLayer.queue.transmissionSelectionAlgorithm[1].typename = \"Ieee8021qAsynchronousShaper\"",
            f"*.{s}.hasIngressTrafficFiltering = true",
            f"*.{s}.bridging.streamFilter.ingress.numStreams = {len(streams)}",
            f"*.{s}.bridging.streamFilter.ingress.classifier.mapping = {{" + ", ".join(f"\"{n}\": {j}" for j, n in enumerate(streams)) + "}",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].typename = \"{'GroupEligibilityTimeMeter' if ats[s] == 'group' else 'EligibilityTimeMeter'}\"",
            f"*.{s}.bridging.streamFilter.ingress.filter[*].typename = \"EligibilityTimeFilter\"",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].packetOverheadLength = {WIRE_EXTRA}b",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].committedInformationRate = {rate:.3f}bps",
            f"*.{s}.bridging.streamFilter.ingress.meter[*].committedBurstSize = {int(bits)}b"]
    if s == "R" and a.max_residence > 0:
        ini.append(f"*.R.bridging.streamFilter.ingress.meter[*].maxResidenceTime = {a.max_residence * 1e6:.3f}us")
    if ats[s] == "group":
        ini.append(f"*.{s}.bridging.streamFilter.ingress.meter[*].groupEligibilityTimeTableModule = \"^.^.^.^.^.tbl{s}\"")
(wd / "omnetpp.ini").write_text("\n".join(ini) + "\n")

sca = run_inet(wd, a.sim)
txt = sca.read_text()
names = {0: "f1a", 1: "f1b", 2: "f2", 3: "f3"}
mx = {names[int(i)]: float(v) for i, v in re.findall(r'scalar \S+D\.app\[(\d+)\]\.sink packetLifeTime:max (\S+)', txt)}
rcv = sum(float(v) for v in re.findall(r'scalar \S+D\.app\[\d+\]\.sink packetLifeTime:count (\S+)', txt))
sent = 6 * int(a.sim / tau)
# windowed max from the vector file
vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
vid = {}
for ln in vec:
    m = re.match(r'vector (\d+) \S+D\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
    if m:
        vid[m.group(1)] = int(m.group(2))
W = 10
win = [0.0] * W
for ln in vec:
    parts = ln.split()
    if len(parts) == 4 and parts[0] in vid:
        t, v = float(parts[2]), float(parts[3])
        k = min(W - 1, int(t / a.sim * W))
        win[k] = max(win[k], v)
pred = (p.d - 3 * p.eps) / tau
res = {"variant": tag, "params": {"I": I, "d": d, "eps": e, "tau": tau, "frame_bits": bits, "rate_bps": rate},
       "max_per_window_us": [round(w * 1e6, 1) for w in win],
       "max_by_app_us": {k: round(v * 1e6, 1) for k, v in mx.items()},
       "theory_growth_us_per_s": round(pred * 1e6, 1), "received": rcv, "sent_approx": sent}
print(json.dumps(res))
(wd / "summary.json").write_text(json.dumps(res, indent=1))
