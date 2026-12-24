"""Export a certnet Network to an INET 4.7 simulation (NED + ini).

Mapping to INET:
  * switches -> TsnSwitch, hosts -> TsnDevice, links -> EthernetLink at port capacity
  * each flow f_i -> UdpSourceApp at its source (constant interval L_wire / r, random
    phase), UdpSinkApp at its destination, VLAN i+1, PCP 4 (class A);
    per-switch static forwarding entries (dest host, VLAN) -> egress interface,
    so every flow follows exactly its certnet path
  * ATS: per-stream EligibilityTimeMeter at switch ingress (CIR r, CBS = one frame),
    EligibilityTimeQueue + EligibilityTimeGate as class-A transmission selection
  * CBS: Ieee8021qCreditBasedGate as class-A transmission gate (after ATS), at
    switches and at source hosts
  * best effort (optional): one UDP stream per host with max-size frames, PCP 0

Modelling gaps w.r.t. the analysis of [34] (stated so the comparison is honest):
  * INET regulates per stream (per-flow regulator), not per input port and class
    (interleaved regulator). Both satisfy shaping-for-free; the per-flow
    regulator's delay is bounded by the same upstream delay-variation term, so
    the certnet bound remains an upper bound.
  * no CDT traffic is generated; export requires cdt_rate == cdt_burst == 0.
  * cable length is set to 0 m: the analysis has no propagation term.
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Dict, List, Tuple

from .model import Network

UDP_IP = 28 * 8           # bits counted by the ingress meter beyond payload
WIRE_EXTRA = 42 * 8       # MAC hdr 14 + Q-tag 4 + FCS 4 + preamble/SFD 8 + IFG 12
OVERHEAD = UDP_IP + WIRE_EXTRA


def payload_bytes(L_wire_bits: float) -> int:
    p = int(L_wire_bits // 8) - OVERHEAD // 8
    if p < 18:
        raise ValueError(f"frame of {L_wire_bits} b too small for UDP/IP/Ethernet")
    return p


def wire_bits(payload: int) -> int:
    return payload * 8 + OVERHEAD


def snap_frames(net: Network) -> None:
    """Round every flow's frame size to an exportable size (whole payload
    bytes), in place, so certnet analyses exactly the frames INET sends."""
    for f in net.flows.values():
        k = max(1, round(f.burst / f.max_packet))   # frames per burst
        L = wire_bits(payload_bytes(f.max_packet))
        f.max_packet = f.min_packet = float(L)
        f.burst = float(k * L)


def _ifaces(net: Network) -> Tuple[List[Tuple[str, str]], Dict[Tuple[str, str], int]]:
    """Undirected link list in a fixed order and (node, neighbour) -> eth index."""
    links = sorted({tuple(sorted(l)) for l in net.ports})
    idx: Dict[Tuple[str, str], int] = {}
    count: Dict[str, int] = {}
    for u, v in links:
        for a, b in ((u, v), (v, u)):
            idx[(a, b)] = count.get(a, 0)
            count[a] = count.get(a, 0) + 1
    return links, idx


def export(net: Network, outdir: Path, name: str = "CertNet", sim_time: float = 1.0,
           seed: int = 0, be_rate: float = 0.0, be_payload: int = 1472, sync: bool = False,
           regulator: str = "per-flow", slack: float = 0.0, ir_grouping: str = "ijk") -> Path:
    """sync=True: all flows release their first frame at t=0 (synchronised
    worst-case-style phasing) and best-effort sources send back to back at
    be_rate without randomness."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    arch = getattr(net, "arch", "cbs_ats")
    tas = getattr(net, "tas", None)
    if tas is None:
        for p in net.ports.values():
            if p.cdt_rate or p.cdt_burst:
                raise ValueError("export does not generate CDT; set cdt_rate = cdt_burst = 0 or use set_tas")
    if arch in ("tas_sp", "tas_cbs"):
        regulator = None
    if arch == "cbs_ats" and tas:
        raise ValueError("cbs_ats has CBS and ATS on one queue; gates are not modelled for it")
    caps = {p.capacity for p in net.ports.values()}
    slopes = {p.idle_slope.get("A") for p in net.ports.values()}
    if len(caps) != 1 or len(slopes) != 1:
        raise ValueError("export supports one capacity and one class-A idle slope")
    cap, idle = caps.pop(), slopes.pop()
    links, eth = _ifaces(net)
    nodes = sorted({n for l in links for n in l})
    switches = [n for n in nodes if n not in net.hosts]
    hosts = [n for n in nodes if n in net.hosts]
    rng = random.Random(seed)

    deg: Dict[str, int] = {}
    for (a, _), i in eth.items():
        deg[a] = max(deg.get(a, 0), i + 1)
    assert regulator in ("per-flow", "interleaved", None)
    ned = ["import inet.networks.base.TsnNetworkBase;",
           "import inet.protocolelement.shaper.GroupEligibilityTimeTable;",
           "import inet.node.ethernet.EthernetLink;",
           "import inet.node.tsn.TsnDevice;",
           "import inet.node.tsn.TsnSwitch;", "",
           f"network {name} extends TsnNetworkBase", "{", "    submodules:"]
    ned += [f"        {s}: TsnSwitch {{ gates: ethg[{deg[s]}]; }}" for s in switches]
    if regulator == "interleaved":
        ned += [f"        tbl_{s}{'' if ir_grouping == 'port' else f'_{o}'}: GroupEligibilityTimeTable;"
                for s in switches for o in (range(1) if ir_grouping == "port" else range(deg[s]))]
    ned += [f"        {h}: TsnDevice {{ gates: ethg[{deg[h]}]; }}" for h in hosts]
    ned.append("    connections:")
    for u, v in links:
        ned.append(f"        {u}.ethg[{eth[(u, v)]}] <--> EthernetLink {{ length = 0m; }} <--> {v}.ethg[{eth[(v, u)]}];")
    ned.append("}")
    (outdir / f"{name}.ned").write_text("\n".join(ned) + "\n")

    flows = list(net.flows.values())
    vlan = {f.name: i + 1 for i, f in enumerate(flows)}
    all_vlans = list(vlan.values()) + ([4000] if be_rate > 0 else [])
    ini = ["[General]", f"network = {name}", f"sim-time-limit = {sim_time}s", f"seed-set = {seed}",
           "*.macForwardingTableConfigurator.typename = \"\"",
           f"**.eth[*].bitrate = {cap / 1e6:g}Mbps",
           "**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
           "**.result-recording-modes = -",
           f"*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [{', '.join(map(str, all_vlans))}]",
           "*.*.hasEgressTrafficShaping = true",
           f"*.*.eth[*].macLayer.queue.numTrafficClasses = {3 if tas else 2}",
           "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
           "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1",
           ]
    if tas:
        # 802.1Q 8.6.8.4: gates of AVB (1) and best effort (0) closed for the
        # window at the start of each cycle, scheduled-traffic gate (2) open
        # only then; implicit guard band (INET default).
        cyc, win = tas
        ini += [f"*.*.eth[*].macLayer.queue.transmissionGate[{g}].initiallyOpen = false" for g in (0, 1)]
        ini += [f"*.*.eth[*].macLayer.queue.transmissionGate[{g}].durations = [{win * 1e9:.0f}ns, {(cyc - win) * 1e9:.0f}ns]"
                for g in (0, 1, 2)]
        ini += ["*.*.eth[*].macLayer.queue.transmissionGate[2].initiallyOpen = true"]
    if arch in ("cbs_ats", "tas_cbs"):
        # 8.6.8.2: CBS as the transmission selection algorithm of the AVB queue;
        # with gates, credit is frozen while the gate is closed and grows in the
        # implicit guard band, where the gate is open (8.6.8.2)
        where = "transmissionSelectionAlgorithm" if tas else "transmissionGate"
        ini += [f"*.*.eth[*].macLayer.queue.{where}[1].typename = \"Ieee8021qCreditBasedGate\"",
                f"*.*.eth[*].macLayer.queue.{where}[1].accumulateCreditInGuardBand = true",
                f"*.*.eth[*].macLayer.queue.{where}[1].idleSlope = {idle / 1e6:g}Mbps"]
    if arch in ("cbs_ats", "tas_ats"):
        # ATS at switches (8.6.8.5); with "cbs_ats" on the same queue as CBS
        # (Mohammadpour et al.; not a standard configuration)
        ini += [f"*.{s}.eth[*].macLayer.queue.queue[1].typename = \"EligibilityTimeQueue\"" for s in switches]
        ini += [f"*.{s}.eth[*].macLayer.queue.transmissionSelectionAlgorithm[1].typename = \"Ieee8021qAsynchronousShaper\"" for s in switches]

    apps_src: Dict[str, List[str]] = {h: [] for h in hosts}
    apps_dst: Dict[str, List[str]] = {h: [] for h in hosts}
    for f in flows:
        apps_src[f.path[0]].append(f.name)
        apps_dst[f.path[-1]].append(f.name)
    port_of = {f.name: 20000 + i for i, f in enumerate(flows)}
    be_dst = {}
    if be_rate > 0:
        for h in hosts:
            others = [x for x in hosts if x != h]
            be_dst[h] = rng.choice(others)
    for h in hosts:
        src, dst = apps_src[h], apps_dst[h]
        has_be_src = h in be_dst
        has_be_dst = be_rate > 0 and h in be_dst.values()
        n_apps = len(src) + len(dst) + int(has_be_src) + int(has_be_dst)
        ini.append(f"*.{h}.numApps = {n_apps}")
        k = 0
        ident, enc = [], []
        for fn in src:
            f = net.flows[fn]
            pl = payload_bytes(f.max_packet)
            interval = wire_bits(pl) / (f.rate * (1 - slack))  # sources at (1 - slack) of the regulated rate (A7)
            ini += [f"*.{h}.app[{k}].typename = \"UdpSourceApp\"",
                    f"*.{h}.app[{k}].io.destAddress = \"{f.path[-1]}\"",
                    f"*.{h}.app[{k}].io.destPort = {port_of[fn]}",
                    f"*.{h}.app[{k}].source.packetLength = {pl}B",
                    f"*.{h}.app[{k}].source.productionInterval = {interval * 1e9:.3f}ns",
                    f"*.{h}.app[{k}].source.initialProductionOffset = {0.0 if sync else rng.uniform(0, interval) * 1e9:.3f}ns"]
            ident.append(f"{{stream: \"{fn}\", packetFilter: expr(udp.destPort == {port_of[fn]})}}")
            enc.append(f"{{stream: \"{fn}\", pcp: 4, vlan: {vlan[fn]}}}")
            k += 1
        if has_be_src:
            pl = be_payload
            ini += [f"*.{h}.app[{k}].typename = \"UdpSourceApp\"",
                    f"*.{h}.app[{k}].io.destAddress = \"{be_dst[h]}\"",
                    f"*.{h}.app[{k}].io.destPort = 19999",
                    f"*.{h}.app[{k}].source.packetLength = {pl}B",
                    (f"*.{h}.app[{k}].source.productionInterval = {wire_bits(pl) / be_rate * 1e9:.3f}ns" if sync else
                     f"*.{h}.app[{k}].source.productionInterval = exponential({wire_bits(pl) / be_rate * 1e9:.3f}ns)")]
            ident.append("{stream: \"be\", packetFilter: expr(udp.destPort == 19999)}")
            enc.append("{stream: \"be\", pcp: 0, vlan: 4000}")
            k += 1
        for fn in dst:
            ini += [f"*.{h}.app[{k}].typename = \"UdpSinkApp\"",
                    f"*.{h}.app[{k}].io.localPort = {port_of[fn]}",
                    f"*.{h}.app[{k}].display-name = \"{fn}\""]
            k += 1
        if has_be_dst:
            ini += [f"*.{h}.app[{k}].typename = \"UdpSinkApp\"", f"*.{h}.app[{k}].io.localPort = 19999"]
            k += 1
        if dst:
            ini.append(f"*.{h}.hasIncomingStreams = true")
        if ident:
            ini += [f"*.{h}.hasOutgoingStreams = true",
                    f"*.{h}.bridging.streamIdentifier.identifier.mapping = [{', '.join(ident)}]",
                    f"*.{h}.bridging.streamCoder.encoder.mapping = [{', '.join(enc)}]"]

    # switches: decode VLAN -> stream, per-stream ATS meter, re-encode, static forwarding
    import networkx as nx
    G = nx.Graph()
    G.add_edges_from(links)
    for s in switches:
        dec, enc, fwd, meters = [], [], [], []
        for f in flows:
            p = f.path
            if s not in p:
                continue
            nxt = p[p.index(s) + 1]
            dec.append(f"{{vlan: {vlan[f.name]}, stream: \"{f.name}\"}}")
            enc.append(f"{{stream: \"{f.name}\", pcp: 4, vlan: {vlan[f.name]}}}")
            fwd.append(f"{{address: \"{p[-1]}\", vlan: {vlan[f.name]}, interface: \"eth{eth[(s, nxt)]}\"}}")
            meters.append((f, eth[(s, nxt)]))
        if be_rate > 0:
            for d in sorted(set(be_dst.values())):
                tree = nx.single_source_shortest_path(G, d)  # one next hop per (switch, destination)
                if s in tree and any(s in tree[h] for h in be_dst if be_dst[h] == d):
                    nxt = tree[s][-2]
                    fwd.append(f"{{address: \"{d}\", vlan: 4000, interface: \"eth{eth[(s, nxt)]}\"}}")
            dec.append("{vlan: 4000, stream: \"be\"}")
            enc.append("{stream: \"be\", pcp: 0, vlan: 4000}")
        if not dec:
            continue
        ini += [f"*.{s}.hasIncomingStreams = true",   # stream decoder and no MAC learning, also without 802.1Qci filtering
                f"*.{s}.bridging.directionReverser.reverser.excludeEncapsulationProtocols = [\"ieee8021qctag\"]",
                f"*.{s}.bridging.streamCoder.decoder.mapping = [{', '.join(dec)}]",
                f"*.{s}.bridging.streamCoder.encoder.mapping = [{', '.join(enc)}]",
                f"*.{s}.macTable.forwardingTable = [{', '.join(fwd)}]"]
        if meters and regulator is not None:
            ini += [f"*.{s}.hasIngressTrafficFiltering = true",
                    f"*.{s}.bridging.streamFilter.ingress.numStreams = {len(meters)}",
                    f"*.{s}.bridging.streamFilter.ingress.classifier.mapping = {{{', '.join(f'{m.name}: {j}' for j, (m, _) in enumerate(meters))}}}",
                    f"*.{s}.bridging.streamFilter.ingress.meter[*].typename = \"{'GroupEligibilityTimeMeter' if regulator == 'interleaved' else 'EligibilityTimeMeter'}\"",
                    f"*.{s}.bridging.streamFilter.ingress.classifier.mode = \"ind\"",
                    f"*.{s}.bridging.streamFilter.ingress.filter[*].typename = \"EligibilityTimeFilter\"",
                    f"*.{s}.bridging.streamFilter.ingress.meter[*].packetOverheadLength = {WIRE_EXTRA}b"]
            for j, (m, out) in enumerate(meters):
                if regulator == "interleaved":
                    tb = f"tbl_{s}" if ir_grouping == "port" else f"tbl_{s}_{out}"
                    ini.append(f"*.{s}.bridging.streamFilter.ingress.meter[{j}].groupEligibilityTimeTableModule = \"^.^.^.^.^.{tb}\"")
                ini += [f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedInformationRate = {m.rate:.3f}bps",
                        f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedBurstSize = {int(m.max_packet)}b"]
    (outdir / "omnetpp.ini").write_text("\n".join(ini) + "\n")
    return outdir
