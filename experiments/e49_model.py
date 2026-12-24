"""E49: map the ECRTS 2025 industrial challenge benchmark (Boyer and Henia,
"Embedded Reconfiguration of TSN", github.com/ecrtsorg/challenge2025-tsn,
commit 91a3203) to the certnet model.

Mapping (every choice is ours; the benchmark fixes none of it except the
streams, their paths, the classes and the deadlines):
  * nodes SW1..SW5 (switches) and ES1..ES15 (end stations); the links are the
    23 links used by the stream paths (1 Gb/s, zero propagation and processing
    delay, as in our INET export);
  * a stream of period P and largest frame maxFrameSize S (bytes, taken as the
    tagged Ethernet frame incl. header and FCS) sends at most one frame of
    L = (S + 20) * 8 wire bits (preamble, SFD and inter-frame gap added) per P:
    leaky bucket r = L / P, b = L, LRQ regulation, largest frame L;
    minFrameSize is ignored (INET sends only largest frames);
  * TC6 and TC5 -> SR class A (deadline P), TC4, TC3 and TC2 -> SR class B
    (deadline 2P), TC1 and TC0 -> best effort (not admitted; only their largest
    frame enters the analysis, and INET sends generic best-effort traffic);
  * TC7 (scheduled traffic) is not admitted or simulated. It enters only as the
    time-aware gate of each port: one closed window per cycle of 200 us, whose
    length at port h is the transmission time of one frame of every TC7 stream
    that crosses h in the nominal routing or in any single switch-to-switch link
    failure (affected TC7 streams on a shortest surviving path), i.e. every TC7
    stream is assumed to send one frame per 200 us cycle at that port. This
    assumes a TC7 gate control list with one contiguous window per cycle and
    port; we do not synthesize it or check TC7 deadlines.
  * one idle slope per SR class at every port (our INET export needs uniform
    slopes), chosen from a small grid;
  * importance (fallback order) = utility * 10 (follows the traffic class).
Per-port gate windows are not in nc_tsn (one global window); the class B
service curve of TAS+CBS and the guard-band check use the window of the port
through the wrappers below (net.tas_win)."""
import copy
import math
import sys
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
import certnet.nc_tsn as nc
from certnet.inet_export import snap_frames
from certnet.model import Flow, Network, Port
from certnet.topology import set_tas
from e49_parse import parse, topology

C = 1e9
CYCLE = 200e-6
LMAX = 12336.0         # 1500-byte payload frame on the wire (1542 B); every benchmark frame is at most 1523 B
CLS = {6: "A", 5: "A", 4: "B", 3: "B", 2: "B"}

# ------------------------------------------------------------ per-port windows
_orig_sc = nc.service_curve


def _service_curve(net, link, cls):
    tw = getattr(net, "tas_win", None)
    if tw is None or net.tas is None or cls != "B" or nc.arch(net) not in nc.CBS_ARCHS:
        return _orig_sc(net, link, cls)
    saved = net.tas
    net.tas = (saved[0], tw[link])
    try:
        return _orig_sc(net, link, cls)
    finally:
        net.tas = saved


def _guard_violations(net):
    g = getattr(net, "tas_guard", None)
    if g is None:
        return []
    out = [nc.Violation("frame", f.name, f.max_packet, g, f.max_packet - g)
           for f in net.flows.values() if f.max_packet > g]
    if nc.arch(net) in nc.CBS_ARCHS:
        cyc = net.tas[0]
        tw = getattr(net, "tas_win", None) or {}
        for link, p in net.ports.items():
            if not net.flows_on(link, "B"):
                continue
            win = tw.get(link, net.tas[1])
            c, IAh = p.capacity, p.hi("A")
            need, have = IAh * g / c, (c - IAh) * (cyc - win - g / c)
            if need > have:
                out.append(nc.Violation("guard", f"{link}", need, have, need - have))
    return out


nc.service_curve = _service_curve
nc._guard_violations = _guard_violations


def wire(S):
    return (S + 20) * 8.0


def tc7_windows(streams, G):
    """Per directed link: transmission time of one frame of every TC7 stream
    crossing it, max over the nominal routing and every single
    switch-to-switch failure (affected TC7 streams on a shortest surviving path)."""
    t7 = [s for s in streams.values() if s["trafficClass"] == 7]
    win = {}

    def acc(paths):
        w = {}
        for s, p in paths:
            for e in zip(p[:-1], p[1:]):
                w[e] = w.get(e, 0.0) + wire(s["maxFrameSize"]) / C
        for e, v in w.items():
            win[e] = max(win.get(e, 0.0), v)
    acc([(s, s["path"]) for s in t7])
    for u, v in [e for e in G.edges() if e[0].startswith("SW") and e[1].startswith("SW")]:
        H = G.copy(); H.remove_edge(u, v)
        dead = {(u, v), (v, u)}
        acc([(s, (nx.shortest_path(H, s["path"][0], s["path"][-1]) if dead & set(zip(s["path"][:-1], s["path"][1:])) else s["path"]))
             for s in t7])
    return win


def build(arch, IA=0.5, IB=0.25, streams=None, tc7="max"):
    """Network with all benchmark links and per-port TC7 windows, no flows yet,
    and the candidate SR flows (not admitted)."""
    streams = streams or parse()
    G = nx.Graph(); G.add_edges_from(topology(streams))
    ports = {}
    for u, v in G.edges():
        for a, b in ((u, v), (v, u)):
            ports[(a, b)] = Port(capacity=C, idle_slope={"A": IA * C, "B": IB * C}, be_max_packet=LMAX)
    net = Network(ports, hosts=frozenset(n for n in G if n.startswith("ES")))
    net.arch = arch
    # tc7: "max" (default, see module doc), "none" (sensitivity only: no TC7
    # window, gates still cost one guard band per cycle)
    win = tc7_windows(streams, G) if tc7 == "max" else {}
    set_tas(net, CYCLE, max(win.values(), default=0.0), LMAX)
    net.tas_win = {l: win.get(l, 0.0) for l in ports}
    for l, p in net.ports.items():
        w = net.tas_win[l] + LMAX / p.capacity
        p.cdt_rate = p.capacity * w / CYCLE
        p.cdt_burst = p.capacity * w
    if arch in ("tas_sp", "tas_ats"):
        for p in net.ports.values():
            p.idle_slope = {"A": IA * C}      # unused by strict priority
    if arch == "tas_ats":
        net.ir_grouping = "port"              # 802.1Q-2022 8.6.5.6, as configure()
    cand = []
    for s in sorted(streams.values(), key=lambda s: (-s["trafficClass"], -s["utility"], s["name"])):
        if s["trafficClass"] not in CLS:
            continue
        L = wire(s["maxFrameSize"])
        P = s["period"] * 1e-9
        cls = CLS[s["trafficClass"]]
        f = Flow(s["name"], cls, list(s["path"]), rate=L / P, burst=L, max_packet=L, min_packet=L,
                 regulation="LRQ", deadline=P if cls == "A" else 2 * P, priority=int(round(s["utility"] * 10)))
        cand.append(f)
    return net, G, cand, streams


def admit(net, cand):
    """Admit candidates in order (TC desc, utility desc): all at once if the
    whole set passes, else greedily. Returns (admitted, rejected)."""
    tmp = net.copy()
    for f in cand:
        tmp.flows[f.name] = copy.copy(f)
    snap_frames(tmp)
    if nc.certify(tmp).accepted:
        net.flows = tmp.flows
        return [f.name for f in cand], []
    ok, bad = [], []
    for f in cand:
        g = copy.copy(f)
        trial = net.copy(); trial.flows[g.name] = g
        snap_frames(trial)
        if nc.certify(trial).accepted:
            net.flows = trial.flows; ok.append(f.name)
        else:
            bad.append(f.name)
    return ok, bad


if __name__ == "__main__":
    import json, time
    for arch in ("tas_cbs", "tas_sp"):
        net, G, cand, st = build(arch)
        w = net.tas_win
        print(arch, "candidates", len(cand), "max window us", max(w.values()) * 1e6,
              "ports with TC7", sum(v > 0 for v in w.values()))
        t = time.time()
        tmp = net.copy()
        for f in cand:
            tmp.flows[f.name] = copy.copy(f)
        snap_frames(tmp)
        c = nc.certify(tmp)
        print("all at once accepted", c.accepted, "time", round(time.time() - t, 2), "violations", len(c.violations))
        kinds = {}
        for v in c.violations:
            kinds[v.kind] = kinds.get(v.kind, 0) + 1
        print(kinds)
        for v in c.violations[:5]:
            print(" ", v.explain()[:300])
