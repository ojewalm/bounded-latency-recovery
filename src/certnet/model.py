"""Network and flow model for TSN with CBS + interleaved regulators (ATS).

Units: bits for data, bits/second for rates, seconds for time.

The model follows the system model of Mohammadpour, Stai, Mohiuddin and
Le Boudec, "Latency and Backlog Bounds in Time-Sensitive Networking with
Credit Based Shapers and Asynchronous Traffic Shaping", ITC 30, 2018
(arXiv:1804.10608): per output port, strict priority CDT > A > B > BE,
CBS for classes A and B, non-preemptive transmission, and one interleaved
regulator per (input port, class) at every output port, configured with the
flow's source regulation parameters.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

Link = Tuple[str, str]  # directed link (i, j)

AVB_CLASSES = ("A", "B")


@dataclass
class Port:
    """Output port of node i towards node j, i.e. directed link (i, j)."""

    capacity: float                      # c_ij
    idle_slope: Dict[str, float]         # I^x_ij for x in {A, B}
    cdt_rate: float = 0.0                # r_ij of the CDT LB arrival curve
    cdt_burst: float = 0.0               # b_ij of the CDT LB arrival curve
    be_max_packet: float = 0.0           # L^E_ij
    t_var_max: float = 0.0               # T^{var,max}_ij (output delay variation)
    t_var_min: float = 0.0               # T^{var,min}_ij
    t_proc_max: float = 0.0              # T^{proc,max}_ij at the receiving node
    t_proc_min: float = 0.0              # T^{proc,min}_ij
    buffer: Optional[float] = None       # per-class buffer limit in bits (None = unchecked)
    # Slope envelope of a step union (time-varying idle slopes, credit kept):
    # idle_slope holds the lowest slope of each class over the step and
    # slope_hi the highest; None means the slopes are constant.
    slope_hi: Optional[Dict[str, float]] = None
    # Largest frame per class over every flow that may use the port during a
    # plan (all its unions); the analysis uses it where a frame of another
    # class or of an earlier union can block.
    frame_floor: Optional[Dict[str, float]] = None

    def hi(self, cls: str) -> float:
        lo = self.idle_slope.get(cls, 0.0)
        return max(lo, self.slope_hi.get(cls, lo)) if self.slope_hi else lo

    def send_slope(self, cls: str) -> float:
        """S^x = I^x - c (802.1Qav)."""
        return self.idle_slope.get(cls, 0.0) - self.capacity


@dataclass
class Flow:
    name: str
    cls: str                 # "A" or "B"
    path: List[str]          # node sequence, source host first, destination host last
    rate: float              # r_f
    burst: float             # b_f (for LRQ regulation the paper sets b_f = L_f)
    max_packet: float        # L_f
    min_packet: float        # M_f
    regulation: str = "LRQ"  # "LRQ" or "LB"
    deadline: Optional[float] = None
    priority: int = 0        # higher = more important (used for load shedding)

    def links(self) -> List[Link]:
        return list(zip(self.path[:-1], self.path[1:]))

    @property
    def psi(self) -> float:
        """psi_f from Theorem III.2: L_f for LRQ, M_f for LB."""
        return self.max_packet if self.regulation == "LRQ" else self.min_packet


@dataclass
class Network:
    ports: Dict[Link, Port]
    flows: Dict[str, Flow] = field(default_factory=dict)
    hosts: frozenset = frozenset()
    # Interleaved-regulator grouping: "ijk" is the placement of Mohammadpour et
    # al. (one IR per input port, output port and class); "port" is the ATS
    # scheduler group of IEEE 802.1Q-2022, 8.6.5.6 (one per reception port and
    # upstream class, shared by all output ports).
    ir_grouping: str = "ijk"
    # Stability r < R (strict), which a finite busy period and a finite
    # separation time need; False checks r <= R, as in the static analysis of
    # Mohammadpour et al. (their case study has r = R).
    strict_stability: bool = True
    # Architecture, one transmission selection algorithm per queue (802.1Q 8.6.8),
    # time-aware gates (TAS) protecting scheduled traffic modelled as CDT:
    #   "cbs_ats": ATS regulators feeding CBS queues (Mohammadpour et al.; not
    #              a standard bridge configuration; kept for reference)
    #   "tas_sp":  TAS + strict-priority FIFO queues (no regulators)
    #   "tas_cbs": TAS + CBS queues (no regulators)
    #   "tas_ats": TAS + ATS queues with strict priority (802.1Q 8.6.8.5)
    arch: str = "cbs_ats"
    # Time-aware gates (802.1Q 8.6.8.4): (cycle, window) in seconds. Every port
    # closes the AVB and best-effort gates for `window` at the start of each
    # cycle (reserved for scheduled traffic). Set with topology.set_tas, which
    # also sets each port's (cdt_rate, cdt_burst) to the gate envelope.
    tas: Optional[Tuple[float, float]] = None

    def copy(self) -> "Network":
        c = copy.deepcopy(self)
        c._idx_key = None
        return c

    def add_flow(self, f: Flow) -> None:
        for l in f.links():
            if l not in self.ports:
                raise ValueError(f"flow {f.name} uses unknown link {l}")
        self.flows[f.name] = f

    # ----- indexed queries (index rebuilt lazily when flows or paths change)
    def _key(self):
        return tuple((n, f.cls, tuple(f.path), f.max_packet, f.burst, f.rate)
                     for n, f in self.flows.items())

    def _index(self):
        if getattr(self, "_frozen", False) and getattr(self, "_idx_key", None) is not None:
            return self._idx
        key = self._key()
        if getattr(self, "_idx_key", None) != key:
            on: Dict[Tuple[Link, str], List[Flow]] = {}
            thr: Dict[Tuple[str, str, str, str], List[Flow]] = {}
            for f in self.flows.values():
                p = f.path
                seen = set()
                for a in range(len(p) - 1):
                    l = (p[a], p[a + 1])
                    if l not in seen:
                        on.setdefault((l, f.cls), []).append(f)
                        seen.add(l)
                for a in range(len(p) - 2):
                    t = (p[a], p[a + 1], p[a + 2], f.cls)
                    lst = thr.setdefault(t, [])
                    if f not in lst:
                        lst.append(f)
            self._idx_key, self._idx = key, (on, thr)
        return self._idx

    def flows_on(self, link: Link, cls: Optional[str] = None) -> List[Flow]:
        on, _ = self._index()
        if cls is not None:
            return list(on.get((link, cls), []))
        out = []
        for c in ("A", "B"):
            out += on.get((link, c), [])
        return out

    def flows_through(self, i: str, j: str, k: str, cls: str) -> List[Flow]:
        """F^x_ijk: class-x flows traversing i -> j -> k consecutively, or,
        with ir_grouping == "port", every class-x flow traversing i -> j and
        continuing after j."""
        _, thr = self._index()
        if self.ir_grouping == "port":
            out: List[Flow] = []
            for (a, b, _, c), fl in thr.items():
                if a == i and b == j and c == cls:
                    out += [f for f in fl if f not in out]
            return out
        return list(thr.get((i, j, k, cls), []))
