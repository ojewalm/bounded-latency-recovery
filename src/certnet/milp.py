"""Exact repair as a mixed-integer linear program (class A, ir_grouping "ijk").

Action space of the engine: each shed flow is admitted on one of its paths in
`paths` or not at all; at most K ports are raised to I_max. The certifier of
nc_tsn is linear in the admission variables except for 1/R at raised ports,
which is a binary choice; products of that binary with a class burst total are
linearised exactly. Times are in microseconds. Every solution is meant to be
re-checked with certify()."""
from __future__ import annotations

import copy, time
from typing import Dict, List

import pulp

from .model import Flow, Network
from .nc_tsn import service_curve
from .scoped import LEVELS, PathCache

US = 1e6


def repair_milp(state: Network, shed: List[str], catalogue: Dict[str, Flow], paths: PathCache,
                max_raised: int = 4, time_limit_s: float = 300.0, margin_us: float = 1e-3):
    arch = getattr(state, "arch", "cbs_ats")
    assert arch in ("cbs_ats", "tas_ats"), "the program is linear only with regulators"
    sp = arch == "tas_ats"           # strict priority: rate c - r, no idle slope to raise
    port_groups = state.ir_grouping == "port"
    assert all(f.cls == "A" for f in state.flows.values()) and all(catalogue[s].cls == "A" for s in shed)
    t0 = time.perf_counter()
    imax = max(LEVELS)
    cand = {}                      # (s, i) -> path
    for s in shed:
        f = catalogue[s]
        for i, p in enumerate(paths(f.path[0], f.path[-1])):
            cand[(s, i)] = list(p)
    links_of = lambda p: list(zip(p[:-1], p[1:]))
    triples_of = lambda p: list(zip(p[:-2], p[1:-1], p[2:]))
    ports = sorted({l for f in state.flows.values() for l in f.links()} | {l for p in cand.values() for l in links_of(p)})
    m = pulp.LpProblem("repair", pulp.LpMaximize)
    x = {k: pulp.LpVariable(f"x_{n}", cat="Binary") for n, k in enumerate(cand)}
    raisable = [] if sp else [l for l in ports if state.ports[l].idle_slope["A"] / state.ports[l].capacity < imax - 1e-9]
    y = {l: pulp.LpVariable(f"y_{n}", cat="Binary") for n, l in enumerate(raisable)}
    m += pulp.lpSum(catalogue[s].priority * v for (s, _), v in x.items())
    for s in shed:
        m += pulp.lpSum(v for (t, _), v in x.items() if t == s) <= 1
    m += pulp.lpSum(y.values()) <= max_raised
    # per port: constants and expressions
    P = {}
    for l in ports:
        p = state.ports[l]; c, r, b = p.capacity, p.cdt_rate, p.cdt_burst
        ex = state.flows_on(l, "A")
        R0 = (c - r) if sp else p.idle_slope["A"] * (c - r) / c
        R1 = imax * c * (c - r) / c
        a0, a1 = US / R0, US / R1                          # us per bit
        da = (a0 - a1) if l in y else 0.0
        yl = y.get(l, 0)
        add = [(k, catalogue[k[0]]) for k, pp in cand.items() if l in links_of(pp)]
        B0 = sum(f.burst for f in ex); Bmax = B0 + sum(f.burst for _, f in add)
        btot = B0 + pulp.lpSum(f.burst * x[k] for k, f in add)
        rate = sum(f.rate for f in ex) + pulp.lpSum(f.rate * x[k] for k, f in add)
        m += rate <= (1 - 2e-6) * (R0 + (R1 - R0) * yl)    # strict stability, inside the certifier's margin
        if l in y:
            w = pulp.LpVariable(f"w_{len(P)}", lowBound=0)
            m += w <= Bmax * yl
            m += w <= btot
        else:
            w = 0
        LE = p.be_max_packet; LbarA = LE                    # class B absent
        Lb = pulp.LpVariable(f"L_{len(P)}", lowBound=max([LE] + [f.max_packet for f in ex]))
        for k, f in add:
            m += Lb >= f.max_packet * x[k]
        cL = 0.0 if sp else r / (c * (c - r))           # SP: T = (b + L_lower) / (c - r)
        T = US * (LbarA + b) / (c - r) + US * cL * Lb
        if p.buffer is not None:
            # backlog btot + rate * T (Eq. 12) <= buffer. T is affine in Lb;
            # Lb is the largest frame present, one of finitely many sizes, so
            # rate * Lb = sum_v v * (rate * u_v) with binary u_v, linearised exactly.
            lo = max([LE] + [f.max_packet for f in ex])
            sizes = sorted({lo} | {f.max_packet for _, f in add if f.max_packet > lo})
            u = [pulp.LpVariable(f"u_{len(P)}_{i}", cat="Binary") for i in range(len(sizes))]
            m += pulp.lpSum(u) == 1
            m += Lb == pulp.lpSum(v * ui for v, ui in zip(sizes, u))
            rmax = sum(f.rate for f in ex) + sum(f.rate for _, f in add)
            qv = []
            for v, ui in zip(sizes, u):
                # q enters the buffer constraint with a positive sign, so its lower
                # bounds suffice: its best value is rate * u_v (upper bounds would
                # only add an equality that rounding can make infeasible)
                q = pulp.LpVariable(f"q_{len(P)}_{len(qv)}", lowBound=0)
                m += q >= rate - rmax * (1 - ui)
                qv.append((v, q))
            T0 = (LbarA + b) / (c - r)
            m += btot + T0 * rate + cL * pulp.lpSum(v * q for v, q in qv) <= p.buffer * (1 + 1e-9) + 1e-3   # rounding: the admission test rechecks B <= buffer
        Tmax = US * (LbarA + b) / (c - r) + US * cL * max([LE] + [f.max_packet for f in ex] + [f.max_packet for _, f in add])
        P[l] = dict(c=c, a0=a0, da=da, y=yl, btot=btot, w=w, T=T, Bmax=Bmax, Tmax=Tmax,
                    tvar=US * p.t_var_max, tproc=US * p.t_proc_max)
    # IR terms z_(i,j,k) >= psi_g (1/c - 1/R) over present flows g
    Z = {}
    groups = {}
    gkey = (lambda t: t[:2]) if port_groups else (lambda t: t)   # 802.1Q 8.6.5.6: one group per reception port
    for f in state.flows.values():
        for t in triples_of(f.path):
            groups.setdefault(gkey(t), []).append((None, f))
    for k, pp in cand.items():
        for t in triples_of(pp):
            groups.setdefault(gkey(t), []).append((k, catalogue[k[0]]))
    for t, gl in groups.items():
        q = P[(t[0], t[1])]
        term = lambda g: g.psi * (US / q["c"] - q["a0"]) + g.psi * q["da"] * q["y"]
        lo = min(g.psi * (US / q["c"] - q["a0"]) for _, g in gl)
        z = pulp.LpVariable(f"z_{len(Z)}", lowBound=lo)
        for k, g in gl:
            if k is None:
                m += z >= term(g)
            else:
                m += z >= term(g) - (abs(lo) + abs(g.psi * q["da"])) * (1 - x[k])
        Z[t] = z

    def bound(f: Flow, path):
        e, ub = 0, 0.0
        for t in triples_of(path):
            q = P[(t[0], t[1])]
            e += q["T"] + q["a0"] * q["btot"] - q["da"] * q["w"] + q["tvar"] + Z[gkey(t)] + q["tproc"]
            ub += q["Tmax"] + q["a0"] * q["Bmax"] + q["tvar"] + q["tproc"]
        q = P[(path[-2], path[-1])]
        e += q["T"] + q["a0"] * q["btot"] - q["da"] * q["w"] - f.psi * (q["a0"] - q["da"] * q["y"]) + f.psi * US / q["c"] + q["tvar"] + q["tproc"]
        ub += q["Tmax"] + q["a0"] * q["Bmax"] + f.psi * US / q["c"] + q["tvar"] + q["tproc"]
        return e, ub

    for f in state.flows.values():
        e, _ = bound(f, f.path)
        m += e <= f.deadline * US - margin_us
    for k, pp in cand.items():
        f = catalogue[k[0]]
        e, ub = bound(f, pp)
        M = max(0.0, ub - f.deadline * US) + 1.0
        m += e <= f.deadline * US - margin_us + M * (1 - x[k])
    tb = time.perf_counter() - t0
    m.solve(pulp.PULP_CBC_CMD(msg=0, timeLimit=time_limit_s, threads=1))
    status = pulp.LpStatus[m.status]
    # PuLP reports "Optimal" when CBC stops on its time limit with an incumbent;
    # the solution status tells the two apart.
    if status == "Optimal" and m.sol_status != pulp.LpSolutionOptimal:
        status = "Feasible"
    assign = [(s, i) for (s, i), v in x.items() if v.value() is not None and v.value() > 0.5]
    raised = [l for l, v in y.items() if v.value() is not None and v.value() > 0.5]
    value = sum(catalogue[s].priority for s, _ in assign)
    try:
        bnd = pulp.value(m.objective) if status == "Optimal" else m.solverModel and None
    except Exception:
        bnd = None
    return dict(status=status, value=value, assign=assign, raised=raised, build_s=tb,
                solve_s=time.perf_counter() - t0 - tb, vars=len(m.variables()), cons=len(m.constraints))
