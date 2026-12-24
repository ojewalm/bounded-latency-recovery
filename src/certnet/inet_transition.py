"""Export a reconfiguration (current paths -> target paths) to INET with a
timed ScenarioManager script, in two modes:

  versioned:   each moving flow f has stream f (VLAN v0, current path P) and
               stream f~1 (VLAN v1, target path Q), both fully provisioned
               (decoders, per-stream ATS meters, forwarding) from t=0.
               A step switches the source encoder of f from v0 to v1.
               Stop/start (break-before-make) maps f to an unforwarded VLAN
               and back.
  unversioned: one stream f on one VLAN; meters and decoders are provisioned
               on P and Q; a step rewrites the forwarding table of ONE switch
               (per-node update). Steps follow the given node order.

Same modelling notes as inet_export (per-stream regulators, zero cable length,
no CDT).
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import networkx as nx

from .inet_export import WIRE_EXTRA, _ifaces, payload_bytes, wire_bits
from .model import Network

DROP_VLAN = 4094
V1_OFFSET = 1000


def _q(s: str) -> str:
    return f'"{s}"'


def export_transition(net: Network, current: Dict[str, List[str]], target: Dict[str, List[str]],
                      outdir: Path, mode: str, steps: Sequence[Tuple[str, str]], t_start: float,
                      dt: float, sim_time: float, seed: int = 0, be_rate: float = 0.0,
                      node_order: Optional[Sequence[str]] = None, name: str = "CertNetT", sync: bool = False,
                      slack: float = 0.0, initially_stopped: Sequence[str] = (), eta_hop: float = 0.0,
                      regulator: str = "per-flow", ir_grouping: str = "ijk",
                      fail: Optional[Tuple[float, Tuple[str, str]]] = None,
                      times: Optional[Sequence[float]] = None,
                      phases: Optional[Dict[str, float]] = None,
                      tas: Optional[Tuple[float, float]] = None,
                      install: float = 0.0,
                      restore: Optional[float] = None,
                      flutter: Optional[Tuple[float, float]] = None,
                      src_eta: Optional[float] = None) -> Path:
    """steps (versioned): sequence of ("mbb"|"stop"|"start", flow).
    node_order (unversioned): sequence of switches to update, one per step.
    Step k happens at t_start + k*dt, or at times[k] if times is given.
    eta_hop > 0 grades regulator rates (A7): the regulator at the k-th of the
    m switches of a path runs at r (1 - eta_hop)^(m - k) and the source at
    r (1 - eta_hop)^M, M the most switches over the flow's paths, so every
    regulator is eta_hop faster than the regulator or source before it.
    src_eta: grade the source alone, as if eta_hop = src_eta, while the regulators
    keep eta_hop (control arm: same offered traffic as the graded arm, no slack).
    regulator: "per-flow" or "interleaved" (one group per reception port and PCP).
    tas = (period, closed): every class gate is closed for `closed` at the end of
    each period (a window reserved for CDT, left empty); a CBS gate is followed
    by a periodic gate, so its credit is frozen while that gate is closed and
    grows in the implicit guard band (8.6.8.2 with 8.6.8.4).
    install > 0: every device applies its part of a step at an independent
    uniform time in [t_k, t_k + install] (non-instantaneous installation).
    restore: time at which the failed link is enabled again.
    Step action "back" returns a moved flow to its original version.
    flutter = (window, period): a slope step toggles each changed slope between
    its old and new value every `period` during [t_k, t_k + window] and ends at
    the new value; every slope stays in the envelope of the step union."""
    assert mode in ("versioned", "unversioned")
    at = (lambda k: times[k]) if times is not None else (lambda k: t_start + k * dt)
    arch = getattr(net, "arch", "cbs_ats")
    if tas is None:
        tas = getattr(net, "tas", None)
        if tas is not None:
            tas = (tas[0], tas[1])          # (period, closed)
    if arch in ("tas_sp", "tas_cbs"):
        regulator = None
    use_cbs = arch in ("cbs_ats", "tas_cbs")
    use_ats = arch in ("cbs_ats", "tas_ats")
    assert regulator in ("per-flow", "interleaved", None)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    cap = next(iter(net.ports.values())).capacity
    idle = next(iter(net.ports.values())).idle_slope["A"]
    # class B: three traffic classes, class A on PCP 6 (TC 2), class B on PCP 4
    # (TC 1), best effort on PCP 0 (TC 0), with the default PCP mapping of INET
    # (802.1Q Table 8-5); both AVB classes get a CBS and an ATS queue.
    has_b = any(f.cls == "B" for f in net.flows.values())
    idle_b = next(iter(net.ports.values())).idle_slope.get("B", 0.0)
    tc = {"A": 2, "B": 1} if has_b else {"A": 1}
    pcp = {"A": 6, "B": 4} if has_b else {"A": 4}
    links, eth = _ifaces(net)
    G = nx.Graph(); G.add_edges_from(links)
    nodes = sorted({n for l in links for n in l})
    switches = [n for n in nodes if n not in net.hosts]
    hosts = [n for n in nodes if n in net.hosts]
    rng = random.Random(seed)
    deg: Dict[str, int] = {}
    for (a, _), i in eth.items():
        deg[a] = max(deg.get(a, 0), i + 1)

    ned = ["import inet.networks.base.TsnNetworkBase;", "import inet.node.ethernet.EthernetLink;",
           *(["import inet.protocolelement.shaper.GroupEligibilityTimeTable;"] if regulator == "interleaved" else []),
           "import inet.node.tsn.TsnDevice;", "import inet.node.tsn.TsnSwitch;",
           "import inet.common.scenario.ScenarioManager;", "",
           f"network {name} extends TsnNetworkBase", "{", "    submodules:",
           "        scenarioManager: ScenarioManager;"]
    ned += [f"        {s}: TsnSwitch {{ gates: ethg[{deg[s]}]; }}" for s in switches]
    if regulator == "interleaved":
        # ir_grouping "ijk": one group table per output port, so INET's group key
        # (reception port, PCP) becomes (reception port, output port, PCP), the
        # placement of the certifier; "port": one table per switch (802.1Q-2022).
        ned += [f"        tbl_{s}{'' if ir_grouping == 'port' else f'_{o}'}: GroupEligibilityTimeTable;"
                for s in switches for o in (range(1) if ir_grouping == "port" else range(deg[s]))]
    ned += [f"        {h}: TsnDevice {{ gates: ethg[{deg[h]}]; }}" for h in hosts]
    ned.append("    connections:")
    for u, v in links:
        ned.append(f"        {u}.ethg[{eth[(u, v)]}] <--> EthernetLink {{ length = 0m; }} <--> {v}.ethg[{eth[(v, u)]}];")
    ned.append("}")
    (outdir / f"{name}.ned").write_text("\n".join(ned) + "\n")
    if tas is not None and use_cbs:
        (outdir / "CbsTasGate.ned").write_text(
            "import inet.linklayer.ieee8021q.Ieee8021qCreditBasedGate;\n"
            "import inet.queueing.gate.PeriodicGate;\n"
            "import inet.queueing.contract.IPacketGate;\n\n"
            "module CbsTasGate like IPacketGate\n{\n    parameters:\n"
            "        double bitrate @unit(bps);\n        int extraLength @unit(b) = default(0b);\n"
            "        @display(\"i=block/star\");\n    gates:\n"
            "        input in @labels(push,pull);\n        output out @labels(push,pull);\n"
            "    submodules:\n"
            "        cbs: Ieee8021qCreditBasedGate { bitrate = parent.bitrate; extraLength = parent.extraLength; }\n"
            "        tas: PeriodicGate { bitrate = parent.bitrate; extraLength = parent.extraLength; }\n"
            "    connections:\n        in --> cbs.in;\n        cbs.out --> tas.in;\n        tas.out --> out;\n}\n")
    cbs = (lambda x: f"transmissionGate[{tc[x]}].cbs") if tas is not None else (lambda x: f"transmissionGate[{tc[x]}]")
    jit = random.Random(seed + 7919)
    J = (lambda: jit.uniform(0.0, install)) if install > 0 else (lambda: 0.0)

    flows = [f for f in net.flows.values() if f.name in current]
    idx = {f.name: i for i, f in enumerate(flows)}
    vlan0 = {f.name: i + 1 for i, f in enumerate(flows)}
    vlan_init = {k: (DROP_VLAN if k in set(initially_stopped) else v) for k, v in vlan0.items()}
    moving = [f.name for f in flows if target.get(f.name) and target[f.name] != current[f.name]]
    # streams: (stream name, vlan, path, forwarded at t=0)
    streams: List[Tuple[str, str, int, List[str], bool]] = []
    for f in flows:
        streams.append((f.name, f.name, vlan0[f.name], current[f.name], True))
        if f.name in moving:
            if mode == "versioned":
                streams.append((f.name, f.name + "~1", vlan0[f.name] + V1_OFFSET, target[f.name], True))
            else:
                streams.append((f.name, f.name, vlan0[f.name], target[f.name], False))
    all_vlans = sorted({s[2] for s in streams} | ({4000} if be_rate > 0 else set()))

    ini = ["[General]", f"network = {name}", f"sim-time-limit = {sim_time}s", f"seed-set = {seed}",
           "*.macForwardingTableConfigurator.typename = \"\"",
           f"**.eth[*].bitrate = {cap / 1e6:g}Mbps",
           "**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
           "**.app[*].source.packetsPushed.result-recording-modes = count",
           "**.result-recording-modes = -",
           f"*.*.ieee8021q.qTagHeaderChecker.vlanIdFilter = [{', '.join(map(str, all_vlans))}]",
           "*.*.hasEgressTrafficShaping = true",
           f"*.*.eth[*].macLayer.queue.numTrafficClasses = {3 if has_b else 2}",
           *([f"*.*.eth[*].macLayer.queue.transmissionGate[{tc[x]}].typename = \"{'CbsTasGate' if tas is not None else 'Ieee8021qCreditBasedGate'}\"" for x in tc]
             + [f"*.*.eth[*].macLayer.queue.{cbs(x)}.accumulateCreditInGuardBand = true" for x in tc]
             + [f"*.*.eth[*].macLayer.queue.{cbs('A')}.idleSlope = {idle / 1e6:g}Mbps"]
             + ([f"*.*.eth[*].macLayer.queue.{cbs('B')}.idleSlope = {idle_b / 1e6:g}Mbps"] if has_b else [])
             if use_cbs else []),
           *([f"*.*.eth[*].macLayer.queue.transmissionGate[*].durations = [{tas[0] - tas[1]:.9f}s, {tas[1]:.9f}s]",
              f"*.*.eth[*].macLayer.queue.transmissionGate[*].tas.durations = [{tas[0] - tas[1]:.9f}s, {tas[1]:.9f}s]"]
             if tas is not None else []),
           "*.*.eth[*].macLayer.queue.queue[*].dataCapacity = -1b",
           "*.*.eth[*].macLayer.queue.queue[*].packetCapacity = -1",
           "*.scenarioManager.script = xmldoc(\"scenario.xml\")"]
    if use_ats:
        ini += [f"*.{s}.eth[*].macLayer.queue.queue[{tc[x]}].typename = \"EligibilityTimeQueue\"" for s in switches for x in tc]
        ini += [f"*.{s}.eth[*].macLayer.queue.transmissionSelectionAlgorithm[{tc[x]}].typename = \"Ieee8021qAsynchronousShaper\"" for s in switches for x in tc]

    port_of = {f.name: 20000 + idx[f.name] for f in flows}
    src_apps = {h: [] for h in hosts}
    dst_apps = {h: [] for h in hosts}
    for f in flows:
        src_apps[current[f.name][0]].append(f.name)
        dst_apps[current[f.name][-1]].append(f.name)
    be_dst = {h: rng.choice([x for x in hosts if x != h]) for h in hosts} if be_rate > 0 else {}

    def encoder_value(h: str, vlan_of: Dict[str, int]) -> str:
        enc = [f"{{stream: {_q(fn)}, pcp: {pcp[net.flows[fn].cls]}, vlan: {vlan_of[fn]}}}" for fn in src_apps[h]]
        if h in be_dst:
            enc.append("{stream: \"be\", pcp: 0, vlan: 4000}")
        return "[" + ", ".join(enc) + "]"

    for h in hosts:
        src, dst = src_apps[h], dst_apps[h]
        nb_src, nb_dst = int(h in be_dst), int(be_rate > 0 and h in be_dst.values())
        n_src = sum(max(1, round(net.flows[fn].burst / net.flows[fn].max_packet)) for fn in src)
        ini.append(f"*.{h}.numApps = {n_src + len(dst) + nb_src + nb_dst}")
        k = 0
        ident = []
        for fn in src:
            f = net.flows[fn]
            pl = payload_bytes(f.max_packet)
            M = max(len(p) - 2 for p in ([current[fn]] + ([target[fn]] if fn in moving else [])))
            # a burst of nb frames per period: nb copies of the source on the same stream
            nb = max(1, round(f.burst / f.max_packet))
            interval = nb * wire_bits(pl) / (f.rate * (1 - slack) * (1 - (eta_hop if src_eta is None else src_eta)) ** M)  # A7
            off = 0.0 if sync else rng.uniform(0, interval)
            if phases is not None and fn in phases:   # fraction of the period
                off = phases[fn] * interval
            for _ in range(nb):
                ini += [f"*.{h}.app[{k}].typename = \"UdpSourceApp\"",
                        f"*.{h}.app[{k}].display-name = \"{fn}\"",
                        f"*.{h}.app[{k}].io.destAddress = \"{current[fn][-1]}\"",
                        f"*.{h}.app[{k}].io.destPort = {port_of[fn]}",
                        f"*.{h}.app[{k}].source.packetLength = {pl}B",
                        f"*.{h}.app[{k}].source.productionInterval = {interval * 1e9:.3f}ns",
                        f"*.{h}.app[{k}].source.initialProductionOffset = {off * 1e9:.3f}ns"]
                k += 1
            ident.append(f"{{stream: {_q(fn)}, packetFilter: expr(udp.destPort == {port_of[fn]})}}")
        if nb_src:
            ini += [f"*.{h}.app[{k}].typename = \"UdpSourceApp\"", f"*.{h}.app[{k}].io.destAddress = \"{be_dst[h]}\"",
                    f"*.{h}.app[{k}].io.destPort = 19999", f"*.{h}.app[{k}].source.packetLength = 1472B",
                    f"*.{h}.app[{k}].source.productionInterval = exponential({wire_bits(1472) / be_rate * 1e9:.3f}ns)"]
            ident.append("{stream: \"be\", packetFilter: expr(udp.destPort == 19999)}")
            k += 1
        for fn in dst:
            ini += [f"*.{h}.app[{k}].typename = \"UdpSinkApp\"", f"*.{h}.app[{k}].io.localPort = {port_of[fn]}",
                    f"*.{h}.app[{k}].display-name = \"{fn}\""]
            k += 1
        if nb_dst:
            ini += [f"*.{h}.app[{k}].typename = \"UdpSinkApp\"", f"*.{h}.app[{k}].io.localPort = 19999"]
        if dst and not src:
            ini.append(f"*.{h}.hasIncomingStreams = true")
        if ident:
            ini += [f"*.{h}.hasOutgoingStreams = true",
                    f"*.{h}.bridging.streamIdentifier.identifier.mapping = [{', '.join(ident)}]",
                    f"*.{h}.bridging.streamCoder.encoder.mapping = {encoder_value(h, vlan_init)}"]

    # per switch: decoders, encoders, meters, forwarding
    def fwd_entries(s: str, active: Dict[Tuple[str, int], List[str]]) -> str:
        """active: (flow, vlan) -> path currently forwarded."""
        ent = []
        for (fn, v), p in sorted(active.items()):
            if s in p[:-1]:
                nxt = p[p.index(s) + 1]
                ent.append(f"{{address: {_q(p[-1])}, vlan: {v}, interface: \"eth{eth[(s, nxt)]}\"}}")
        if be_rate > 0:
            for d in sorted(set(be_dst.values())):
                tree = nx.single_source_shortest_path(G, d)
                if s in tree and any(s in tree[h] for h in be_dst if be_dst[h] == d):
                    ent.append(f"{{address: {_q(d)}, vlan: 4000, interface: \"eth{eth[(s, tree[s][-2])]}\"}}")
        return "[" + ", ".join(ent) + "]"

    active0 = {(fl, v): list(p) for fl, sn, v, p, fw in streams if fw}

    def init_active(s: str) -> Dict[Tuple[str, int], List[str]]:
        """Unversioned: switches only on the target path get the target entry
        from the start (they carry no traffic until upstream switches move)."""
        if mode == "versioned":
            return active0
        return {(fn, v): (target[fn] if fn in moving and s in target[fn][:-1] and s not in current[fn][:-1] else p)
                for (fn, v), p in active0.items()}
    for s in switches:
        dec, enc, meters = {}, {}, {}
        for fl, sn, v, p, fw in streams:
            if s in p:
                dec[v] = sn
                enc[sn] = v
                sw = p[1:-1]
                rate = net.flows[fl].rate * (1 - eta_hop) ** (len(sw) - (sw.index(s) + 1)) if s in sw else net.flows[fl].rate
                meters[sn] = (net.flows[fl], max(rate, meters[sn][1]) if sn in meters else rate,
                              meters[sn][2] if sn in meters else (eth[(s, p[p.index(s) + 1])] if s in p[:-1] else 0))
        if not dec and be_rate == 0:
            continue
        decs = [f"{{vlan: {v}, stream: {_q(sn)}}}" for v, sn in sorted(dec.items())]
        cls_of = {sn: net.flows[fl].cls for fl, sn, _, _, _ in streams}
        encs = [f"{{stream: {_q(sn)}, pcp: {pcp[cls_of[sn]]}, vlan: {v}}}" for sn, v in sorted(enc.items())]
        if be_rate > 0:
            decs.append("{vlan: 4000, stream: \"be\"}"); encs.append("{stream: \"be\", pcp: 0, vlan: 4000}")
        ini += [f"*.{s}.hasIncomingStreams = true",   # stream decoder and no MAC learning, also without 802.1Qci
                f"*.{s}.bridging.directionReverser.reverser.excludeEncapsulationProtocols = [\"ieee8021qctag\"]",
                f"*.{s}.bridging.streamCoder.decoder.mapping = [{', '.join(decs)}]",
                f"*.{s}.bridging.streamCoder.encoder.mapping = [{', '.join(encs)}]",
                f"*.{s}.macTable.forwardingTable = {fwd_entries(s, init_active(s))}"]
        if meters and regulator is not None:
            names = sorted(meters)
            ini += [f"*.{s}.hasIngressTrafficFiltering = true",
                    f"*.{s}.bridging.streamFilter.ingress.numStreams = {len(names)}",
                    f"*.{s}.bridging.streamFilter.ingress.classifier.mapping = {{{', '.join(f'{_q(n)}: {j}' for j, n in enumerate(names))}}}",
                    f"*.{s}.bridging.streamFilter.ingress.meter[*].typename = \"{'GroupEligibilityTimeMeter' if regulator == 'interleaved' else 'EligibilityTimeMeter'}\"",
                    f"*.{s}.bridging.streamFilter.ingress.filter[*].typename = \"EligibilityTimeFilter\"",
                    f"*.{s}.bridging.streamFilter.ingress.meter[*].packetOverheadLength = {WIRE_EXTRA}b"]
            for j, n in enumerate(names):
                m, rate, out = meters[n]
                if regulator == "interleaved":
                    tb = f"tbl_{s}" if ir_grouping == "port" else f"tbl_{s}_{out}"
                    ini.append(f"*.{s}.bridging.streamFilter.ingress.meter[{j}].groupEligibilityTimeTableModule = \"^.^.^.^.^.{tb}\"")
                ini += [f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedInformationRate = {rate:.3f}bps",
                        f"*.{s}.bridging.streamFilter.ingress.meter[{j}].committedBurstSize = {int(max(m.burst, m.max_packet))}b"]
    # idle-slope changes (needs the patched CreditBasedGate.rateSchedule):
    # steps ("slope", (u, v), idle_bps) change the class-A idle slope of port u->v.
    # entries ((u, v), slope) change class A; ((u, v), slope, cls) the given class.
    sched: Dict[Tuple[str, str, str], List[str]] = {}
    last: Dict[Tuple[str, str, str], float] = {}
    for k, (act, fn) in enumerate(steps):
        if act in ("slope", "slopes"):
            # "slopes": one step changing several ports at the same instant
            for e in ([fn] if act == "slope" else fn):
                (u, v), slope, x = e[0], e[1], (e[2] if len(e) > 2 else "A")
                old = last.get((u, v, x), net.ports[(u, v)].idle_slope.get(x, 0.0))
                t = at(k) + J()
                if flutter is not None:
                    win, per = flutter
                    j = 0
                    while j * per < win:
                        val = slope if j % 2 == 0 else old
                        sched.setdefault((u, v, x), []).append(f"{at(k) + j * per:.9f} {val:.1f} {cap - val:.1f} 1e300")
                        j += 1
                    t = at(k) + win
                sched.setdefault((u, v, x), []).append(f"{t:.9f} {slope:.1f} {cap - slope:.1f} 1e300")
                last[(u, v, x)] = slope
    if sched and not use_cbs:
        raise ValueError(f"slope steps need CBS queues; arch {arch} has none")
    for (u, v, x), entries in sorted(sched.items()):
        ini.append(f"*.{u}.eth[{eth[(u, v)]}].macLayer.queue.{cbs(x)}.rateSchedule = \"{'; '.join(entries)}\"")
    (outdir / "omnetpp.ini").write_text("\n".join(ini) + "\n")

    # scenario
    cmds = []
    if mode == "versioned":
        vlan_cur = dict(vlan_init)
        for k, (act, fn) in enumerate(steps):
            t = at(k)
            if act in ("slope", "slopes"):
                continue
            # fn is one flow, or a list of flows changed at the same instant
            fns = [fn] if isinstance(fn, str) else list(fn)
            for g in fns:
                if act == "mbb" or act == "start":
                    vlan_cur[g] = vlan0[g] + V1_OFFSET if g in moving else vlan0[g]
                elif act == "back":
                    vlan_cur[g] = vlan0[g]
                elif act == "stop":
                    vlan_cur[g] = DROP_VLAN
            for h in sorted({current[g][0] for g in fns}):
                cmds.append((t + J(), f"{h}.bridging.streamCoder.encoder", "mapping", encoder_value(h, vlan_cur)))
    else:
        active = dict(active0)
        order = list(node_order or [])
        for k, s in enumerate(order):
            t = t_start + k * dt
            # build new table for s: target next hop for moving flows that traverse s on the target path
            tbl_active = {}
            for (fn, v), p in active.items():
                tbl_active[(fn, v)] = target[fn] if (fn in moving and s in target[fn][:-1]) else p
            ent = fwd_entries(s, tbl_active)
            cmds.append((t, f"{s}.macTable", "forwardingTable", ent))
    xml = ["<scenario>"]
    ev = [(t, f"  <at t='{t:.6f}s'><set-param module='{name}.{mod}' par='{par}' value='{val}'/></at>") for t, mod, par, val in cmds]
    if fail is not None:   # link failure: disconnect both directions of u <--> v
        tf, (u, v) = fail
        # disable the channel in both directions: frames on it are dropped (a disconnect
        # crashes INET's transmitter when a frame is in flight)
        for a_, b_ in ((u, v), (v, u)):
            ev.append((tf, f"  <at t='{tf:.6f}s'><set-channel-param src-module='{name}.{a_}' src-gate='ethg$o[{eth[(a_, b_)]}]' par='disabled' value='true'/></at>"))
            if restore is not None:
                ev.append((restore, f"  <at t='{restore:.6f}s'><set-channel-param src-module='{name}.{a_}' src-gate='ethg$o[{eth[(a_, b_)]}]' par='disabled' value='false'/></at>"))
    xml += [x for _, x in sorted(ev, key=lambda e: e[0])]   # stable: same-time events keep their order
    xml.append("</scenario>")
    (outdir / "scenario.xml").write_text("\n".join(xml) + "\n")
    return outdir
