"""Topology and flow-set generators."""
from __future__ import annotations

import random
from typing import Dict, List, Optional, Tuple

import networkx as nx

from .model import Flow, Network, Port
from .nc_tsn import certify

M = 1e6
K = 1e3


def default_port(capacity=1000 * M, idle_A=0.5, cdt=(20 * M, 4 * K), be=12 * K) -> Port:
    """1 Gb/s port; class A idle slope as a fraction of capacity; CDT LB curve;
    BE max frame 1500 B = 12 Kb."""
    return Port(capacity=capacity, idle_slope={"A": idle_A * capacity},
                cdt_rate=cdt[0], cdt_burst=cdt[1], be_max_packet=be)


def ring(n_switches: int, hosts_per_switch: int = 1, port_factory=default_port,
         chords: int = 0, chord_seed: int = 0) -> Tuple[Network, nx.Graph]:
    """Ring of switches s0..s{n-1}; each switch has hosts h{i}_{k}. With
    chords > 0, adds that many random switch-to-switch chords (ring with
    chords / meshed ring). Returns the network (directed ports in both
    directions) and the undirected physical graph."""
    G = nx.Graph()
    sw = [f"s{i}" for i in range(n_switches)]
    for i in range(n_switches):
        G.add_edge(sw[i], sw[(i + 1) % n_switches])
        for k in range(hosts_per_switch):
            G.add_edge(f"h{i}_{k}", sw[i])
    crng = random.Random(chord_seed)
    while chords > 0:
        a, b = crng.sample(sw, 2)
        if not G.has_edge(a, b):
            G.add_edge(a, b)
            chords -= 1
    ports = {}
    for u, v in G.edges():
        ports[(u, v)] = port_factory()
        ports[(v, u)] = port_factory()
    hosts = frozenset(n for n in G if n.startswith("h"))
    return Network(ports, hosts=hosts), G


def zonal(zones: int = 4, hosts_per_zone: int = 4, central_hosts: int = 2,
          port_factory=default_port) -> Tuple[Network, nx.Graph]:
    """Zonal in-vehicle architecture: zone switches s0..s{z-1} in a ring, each
    dual-homed to two central switches s{z}, s{z+1} (interconnected), which
    attach the central compute hosts. Hosts keep the h{i}_{k} naming of ring()."""
    G = nx.Graph()
    zs = [f"s{i}" for i in range(zones)]
    c1, c2 = f"s{zones}", f"s{zones + 1}"
    G.add_edge(c1, c2)
    for i, z in enumerate(zs):
        G.add_edge(z, zs[(i + 1) % zones])
        G.add_edge(z, c1)
        G.add_edge(z, c2)
        for k in range(hosts_per_zone):
            G.add_edge(f"h{i}_{k}", z)
    for k in range(central_hosts):
        G.add_edge(f"h{zones}_{k}", c1)
        G.add_edge(f"h{zones + 1}_{k}", c2)
    ports = {}
    for u, v in G.edges():
        ports[(u, v)] = port_factory()
        ports[(v, u)] = port_factory()
    return Network(ports, hosts=frozenset(n for n in G if n.startswith("h"))), G


def random_flows(net: Network, G: nx.Graph, n: int, rng: random.Random,
                 rate_range=(1 * M, 10 * M), frame_range=(512, 12 * K),
                 slack_range=(1.2, 2.0), max_tries: int = 50,
                 class_deadlines: Optional[Dict[int, float]] = None,
                 headroom: float = 0.0, cls: str = "A", prefix: str = "f",
                 burst_frames: int = 1) -> List[str]:
    """Add up to n class-A LRQ flows between random host pairs on shortest
    paths, keeping the configuration certified. Each deadline is the flow's
    certified bound at admission times a random slack factor, so the nominal
    configuration is feasible but not trivially so. With class_deadlines
    (priority -> deadline), deadlines are fixed per priority class instead and
    admission enforces them. With headroom h, admission requires every bound
    to be at most (1 - h) times its deadline (operator-provisioned margin); the
    stored deadlines are the true ones."""
    hosts = sorted(net.hosts)
    added = []
    for idx in range(n):
        for _ in range(max_tries):
            a, b = rng.sample(hosts, 2)
            path = nx.shortest_path(G, a, b)
            L = rng.uniform(*frame_range)
            f = Flow(f"{prefix}{idx}", cls, path, rate=rng.uniform(*rate_range), burst=burst_frames * L,
                     max_packet=L, min_packet=min(L, 512.0), regulation="LRQ" if burst_frames == 1 else "LB",
                     priority=rng.randint(1, 3))
            if class_deadlines:
                f.deadline = class_deadlines[f.priority]
            trial = net.copy()
            trial.add_flow(f)
            if headroom and class_deadlines:
                for g in trial.flows.values():   # each flow's own true deadline (f's was just set)
                    g.deadline = (class_deadlines[g.priority] if g is f else g.deadline) * (1 - headroom)
            cert = certify(trial)
            if class_deadlines:
                f.deadline = class_deadlines[f.priority]  # f is shared with trial; restore true deadline
            if cert.accepted:
                net.add_flow(f)
                added.append(f.name)
                break
    if class_deadlines:
        return added
    # assign deadlines against the final configuration
    cert = certify(net)
    for name in added:
        net.flows[name].deadline = cert.flow_bounds[name] * rng.uniform(*slack_range)
    return added


def set_tas(net, cycle: float = 200e-6, window: float = 4e-6, guard_frame: float = 12336.0) -> None:
    """Gate schedule of every port: AVB and best-effort gates closed for
    `window` per `cycle`. With an implicit guard band, a frame does not start
    unless it ends before the gate closes, so the AVB queues may also idle for
    up to one largest frame before each closed window. In any interval of
    length x the gates remove at most c w (1 + x / cycle) of service, with
    w = window + L/c and L = guard_frame the largest frame allowed (wire bits;
    default a 1500-byte Ethernet frame with preamble and inter-frame gap): an
    LB envelope (c w / cycle, c w), used in the analysis like higher-priority
    traffic. The admission test rejects any frame above L."""
    net.tas = (cycle, window)
    net.tas_guard = guard_frame
    for p in net.ports.values():
        w = window + guard_frame / p.capacity
        p.cdt_rate = p.capacity * w / cycle
        p.cdt_burst = p.capacity * w


ARCHS = ("cbs_ats", "tas_sp", "tas_cbs", "tas_ats")


def configure(net, arch: str) -> None:
    """Set the architecture of a network before flows are admitted: gates on
    every port for the TAS architectures (set_tas defaults), and the 802.1Q
    scheduler grouping (one ATS scheduler group per reception port) for
    TAS+ATS. "cbs_ats" keeps the ports as built (legacy model)."""
    assert arch in ARCHS, arch
    net.arch = arch
    if arch.startswith("tas"):
        set_tas(net)
    if arch == "tas_ats":
        net.ir_grouping = "port"
