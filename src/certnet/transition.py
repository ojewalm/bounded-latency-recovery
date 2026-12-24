"""Transition-safe reconfiguration (contribution C3).

Update model. A configuration assigns each flow a path; a node's forwarding
state for a flow is its next hop on that path. An update sequence changes the
forwarding state of ONE node per step, and the next step starts only after a
drain time at least the largest certified end-to-end bound, so every packet
observes at most one step change.

Soundness argument (to be written up as a lemma):
  1. Paths. With single-node steps and drain, a packet that crosses step k -> k+1
     follows either the effective path of state k or of state k+1, because the
     only node whose state differs is the updated one and the packet traverses
     it once. So it suffices that every state's effective path is loop-free and
     delivers (no blackhole).
  2. Timing. During step k -> k+1 a flow may have packets on both effective
     paths. We certify the UNION state, in which every flow is present on the
     union of its two effective paths, with its source regulation (on links
     shared by both paths it is counted twice, which is conservative). Interleaved regulators reshape each flow to its source arrival
     curve at every hop [Mohammadpour et al. 2018], so each link sees at most
     one arrival curve per flow; counting the flow on every link of both paths
     can only increase interference, so the union bound dominates the true
     transient bound. The flow's own delay is the max over its two paths in
     the union state.
Under these conditions, certifying every union state certifies the transition.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .model import Flow, Network
from .nc_tsn import Certificate, certify


def next_hops(path: Sequence[str]) -> Dict[str, str]:
    return {a: b for a, b in zip(path[:-1], path[1:])}


def effective_path(old: Sequence[str], new: Sequence[str], updated: Set[str],
                   limit: int = 256) -> Tuple[Optional[List[str]], str]:
    """Walk from the source using new next hops at updated nodes and old next
    hops elsewhere. Returns (path, "ok") or (None, "loop" | "blackhole")."""
    o, n = next_hops(old), next_hops(new)
    dst = new[-1]
    node, path, seen = old[0], [old[0]], {old[0]}
    while node != dst:
        table = n if node in updated else o
        if node not in table:
            # fall back to the other table only if this node has no state at all
            return None, "blackhole"
        node = table[node]
        if node in seen:
            return None, "loop"
        seen.add(node)
        path.append(node)
        if len(path) > limit:
            return None, "loop"
    return path, "ok"


@dataclass
class StepReport:
    updated: Tuple[str, ...]
    certificate: Optional[Certificate]
    logical_errors: List[Tuple[str, str]]

    @property
    def ok(self) -> bool:
        return not self.logical_errors and self.certificate is not None and self.certificate.accepted


def _union_state(base: Network, paths_a: Dict[str, List[str]], paths_b: Dict[str, List[str]]) -> Tuple[Network, Dict[str, List[str]]]:
    """Network in which each flow f is replaced by f@a on path a and, if its
    path differs, a phantom copy f@b on path b with the same regulation."""
    n = base.copy()
    n.flows = {}
    owners: Dict[str, List[str]] = {}
    for name, f in base.flows.items():
        pa, pb = paths_a.get(name), paths_b.get(name)
        variants = [p for p in (pa, pb) if p is not None]
        uniq = []
        for p in variants:
            if p not in uniq:
                uniq.append(p)
        owners[name] = []
        for idx, p in enumerate(uniq):
            g = Flow(f"{name}@{idx}", f.cls, list(p), f.rate, f.burst, f.max_packet,
                     f.min_packet, f.regulation, f.deadline, f.priority)
            n.add_flow(g)
            owners[name].append(g.name)
    return n, owners


def certify_step(base: Network, old: Dict[str, List[str]], new: Dict[str, List[str]],
                 before: Set[str], after: Set[str]) -> StepReport:
    """Certify the transition from update set `before` to `after` (which adds one node)."""
    eff_before, eff_after, errors = {}, {}, []
    for name in base.flows:
        o, nw = old.get(name), new.get(name)
        if o is None or nw is None:  # added or removed flows handled by ordering rules
            eff_before[name] = o or nw
            eff_after[name] = nw or o
            continue
        pb, sb = effective_path(o, nw, before)
        pa, sa = effective_path(o, nw, after)
        if sb != "ok":
            errors.append((name, f"{sb} before step"))
        if sa != "ok":
            errors.append((name, f"{sa} after step"))
        eff_before[name], eff_after[name] = pb, pa
    if errors:
        return StepReport(tuple(sorted(after)), None, errors)
    union, _ = _union_state(base, eff_before, eff_after)
    return StepReport(tuple(sorted(after)), certify(union), [])


def nodes_to_update(old: Dict[str, List[str]], new: Dict[str, List[str]]) -> List[str]:
    nodes = set()
    for name in set(old) & set(new):
        o, n = next_hops(old[name]), next_hops(new[name])
        for node in set(o) | set(n):
            if o.get(node) != n.get(node):
                nodes.add(node)
    return sorted(nodes)


def plan_sequence(base: Network, old: Dict[str, List[str]], new: Dict[str, List[str]],
                  max_nodes_exhaustive: int = 7) -> Tuple[Optional[List[str]], List[StepReport]]:
    """Find an order of single-node updates whose every step certifies.
    Depth-first search with memoisation over update sets (exponential in the
    number of nodes to update; fine for recovery changes touching few nodes).
    Returns (order, reports) or (None, best partial reports)."""
    todo = nodes_to_update(old, new)
    if len(todo) > max_nodes_exhaustive:
        raise ValueError(f"{len(todo)} nodes to update; exhaustive search disabled")
    dead: Set[frozenset] = set()
    best: List[StepReport] = []

    def dfs(done: frozenset, reports: List[StepReport]) -> Optional[List[str]]:
        nonlocal best
        if len(done) == len(todo):
            return []
        if done in dead:
            return None
        for node in todo:
            if node in done:
                continue
            after = set(done) | {node}
            rep = certify_step(base, old, new, set(done), after)
            if rep.ok:
                rest = dfs(frozenset(after), reports + [rep])
                if rest is not None:
                    return [node] + rest
            elif len(reports) + 1 > len(best):
                best = reports + [rep]
        dead.add(done)
        return None

    order = dfs(frozenset(), [])
    if order is None:
        return None, best
    reports, done = [], set()
    for node in order:
        reports.append(certify_step(base, old, new, set(done), done | {node}))
        done.add(node)
    return order, reports


def one_shot_violations(base: Network, old: Dict[str, List[str]], new: Dict[str, List[str]]) -> List[Tuple[str, str]]:
    """Errors exposed by updating all nodes in an arbitrary (sorted) order
    without planning: used as the one-shot baseline."""
    todo = nodes_to_update(old, new)
    done: Set[str] = set()
    errs: List[Tuple[str, str]] = []
    for node in todo:
        rep = certify_step(base, old, new, set(done), done | {node})
        errs += rep.logical_errors
        if rep.certificate is not None and not rep.certificate.accepted:
            errs += [(v.subject, v.kind) for v in rep.certificate.violations]
        done.add(node)
    return errs


# ----------------------------------------------------------------- versioned updates
# Each changing flow gets a fresh stream identity (e.g. VLAN) for its new path.
# A step = install new-version state on all nodes of the new path, switch the
# source to the new version, wait a drain time >= the old version's certified
# bound, remove old-version state. During a step, the switching flows are
# present as two distinct flows (old and new version), each a subsequence of
# the original flow and hence conforming to its arrival curve; each version
# follows one complete path, so per-flow FIFO holds per version and the
# regulator theorem applies. Certifying the union state is therefore sound for
# the transient, and (Lemma M) also implies the step's end states certify.

def _version_union(base: Network, current: Dict[str, List[str]], target: Dict[str, List[str]],
                   batch: Sequence[str]) -> Network:
    n = base.copy()
    n.flows = {}
    for name, f in base.flows.items():
        paths = []
        if name in current:
            paths.append(current[name])
        if name in batch and name in target and target[name] != current.get(name):
            paths.append(target[name])
        for idx, p in enumerate(paths):
            g = Flow(f"{name}#v{idx}" if len(paths) > 1 else name, f.cls, list(p), f.rate, f.burst,
                     f.max_packet, f.min_packet, f.regulation, f.deadline, f.priority)
            n.add_flow(g)
    return n


def plan_versioned(base: Network, current: Dict[str, List[str]], target: Dict[str, List[str]],
                   max_batch: int = 1) -> Tuple[Optional[List[List[str]]], int]:
    """Order the path changes (current -> target) as a sequence of batches of at
    most max_batch flows such that every union state certifies. Removals
    (flows in current but not target) go first, additions (in target but not
    current) last; both are safe by Lemma M if the end state certifies.
    Greedy with full retry: at each step take the first certifiable flow
    (priority desc). Returns (batches, certifier calls) or (None, calls)."""
    cur = {k: list(v) for k, v in current.items() if k in target}
    todo = sorted([k for k in cur if target[k] != cur[k]],
                  key=lambda k: -base.flows[k].priority)
    calls, plan = 0, []
    while todo:
        progressed = False
        for size in range(1, max_batch + 1):
            for batch in itertools.combinations(todo, size):
                calls += 1
                if certify(_version_union(base, cur, target, batch)).accepted:
                    for k in batch:
                        cur[k] = list(target[k])
                        todo.remove(k)
                    plan.append(list(batch))
                    progressed = True
                    break
            if progressed:
                break
        if not progressed:
            return None, calls
    return plan, calls


def oneshot_versioned_ok(base: Network, current, target) -> bool:
    """All changing flows switched at once (no sequencing): certify the full union."""
    changing = [k for k in current if k in target and target[k] != current[k]]
    return certify(_version_union(base, {k: v for k, v in current.items() if k in target}, target, changing)).accepted


def plan_mixed(base: Network, current: Dict[str, List[str]], target: Dict[str, List[str]]):
    """Make-before-break (versioned) where the union certifies, otherwise
    break-before-make: stop the flow (safe by Lemma M), move others, re-add it
    on its target path once that certifies. Every intermediate state is either
    a certified union state, a subset of a certified state, or certified
    directly. Returns (steps, interrupted_flows, calls); steps are tuples
    ("mbb"|"stop"|"start", flow). Requires target (restricted to flows in
    current) to certify."""
    cur = {k: list(v) for k, v in current.items() if k in target}
    todo = sorted([k for k in cur if target[k] != cur[k]], key=lambda k: -base.flows[k].priority)
    stopped: List[str] = []
    steps, calls = [], 0
    from .nc_tsn import arch, TFA_ARCHS, plan_certs
    tfa = arch(base) in TFA_ARCHS
    seq = []      # step unions so far (without regulators: joint check, radius 1)

    def state(extra_stop=()):
        return {k: v for k, v in cur.items() if k not in stopped and k not in extra_stop}

    def ok(u):
        if not certify(u).accepted:
            return False
        if tfa and seq:
            return all(c.accepted for c in plan_certs([x.copy() for x in seq[-2:]] + [u.copy()], radius=1))
        return True

    while todo or stopped:
        moved = False
        for k in list(todo):
            calls += 1
            u = _version_union(base, state(), target, [k])
            if ok(u):
                seq.append(u)
                cur[k] = list(target[k]); todo.remove(k); steps.append(("mbb", k)); moved = True
                break
        if moved:
            continue
        for k in list(stopped):
            st = state(); st[k] = list(target[k])
            calls += 1
            u = _version_union(base, st, target, [])
            if ok(u):
                seq.append(u)
                cur[k] = list(target[k]); stopped.remove(k); steps.append(("start", k)); moved = True
                break
        if moved:
            continue
        if not todo:
            return None, stopped, calls  # cannot happen if target certifies (Lemma M)
        k = min(todo, key=lambda x: (base.flows[x].priority, -base.flows[x].rate))
        if tfa:
            seq.append(_version_union(base, state(), target, []))
        todo.remove(k); stopped.append(k); steps.append(("stop", k))
    interrupted = sorted({k for a, k in steps if a == "stop"})
    return steps, interrupted, calls


def _busy_periods(u: Network, W) -> None:
    """Largest extended busy period W_h(U) (lemma CBS locality) per port, over
    classes A and B: (b + R T)/(R - r) for the class aggregate plus credit
    recovery from the lowest credit, at the lowest slope, with CDT freezing."""
    from .nc_tsn import service_curve, flow_burst, arch, CBS_ARCHS
    for link, p in u.ports.items():
        for cls in ("A", "B"):
            fl = u.flows_on(link, cls)
            if not fl:
                continue
            R, T = service_curve(u, link, cls)
            r = sum(f.rate for f in fl); b = sum(flow_burst(u, f, link) for f in fl)
            # a union that is stable but not strictly stable has no finite
            # busy period, hence no finite separation time (Delta = inf)
            busy = (b + R * T) / (R - r) if r < R else float("inf")
            if arch(u) not in CBS_ARCHS:      # strict priority: no credit to recover
                W[link] = max(W.get(link, 0.0), busy)
                continue
            I = p.idle_slope[cls]; c = p.capacity
            lmax = max(f.max_packet for f in fl)
            # CDT sent in an interval of length x: (b + r Lbar/c + r x)/c, Lbar the largest frame at the port
            from .nc_tsn import class_max_packet
            lbar = max(lmax, p.be_max_packet, class_max_packet(u, link, "A" if cls == "B" else "B"))
            recover = ((c - I) * lmax / (c * I) + (p.cdt_burst + p.cdt_rate * lbar / c) / c) * c / (c - p.cdt_rate)
            W[link] = max(W.get(link, 0.0), busy + recover)


def slope_union(x: Network, y: Network) -> Network:
    """Step union of a slope step from x to y (same flows): every port gets
    the envelope of the two slopes per class, lowest in idle_slope and
    highest in slope_hi."""
    u = x.copy()
    for link, p in u.ports.items():
        q = y.ports[link]
        cls = set(p.idle_slope) | set(q.idle_slope)
        lo = {c: min(p.idle_slope.get(c, 0.0), q.idle_slope.get(c, 0.0)) for c in cls}
        hi = {c: max(p.hi(c), q.hi(c)) for c in cls}
        p.idle_slope = lo
        p.slope_hi = hi if hi != lo else None
    return u


def plan_frame_floor(unions, prior=None):
    """Per port and class, the largest frame over the unions of a plan and,
    if given, the floor of earlier plans (running maximum kept by the
    controller since the regulators were created)."""
    floor = {l: dict(d) for l, d in (prior or {}).items()}
    for u in unions:
        for link in u.ports:
            for cls in ("A", "B"):
                m = max((f.max_packet for f in u.flows_on(link, cls)), default=0.0)
                d = floor.setdefault(link, {})
                d[cls] = max(d.get(cls, 0.0), m)
    return floor


def with_frame_floor(unions, prior=None):
    """Copies of the unions in which, at every port, the frame size of each
    class is at least its largest over all unions of the plan and of earlier
    plans (prior). A frame that blocks a class (a lower class, or class A for
    class B) may belong to a flow of an earlier union or plan, so the analysis
    takes it over all of them (lemmas "CBS locality" and "Successive plans")."""
    floor = plan_frame_floor(unions, prior)
    out = []
    for u in unions:
        v = u.copy()
        for link, p in v.ports.items():
            p.frame_floor = dict(floor.get(link, {}))
        out.append(v)
    return out


def separation_time(unions, eta: float, prior_floor=None, radius=1, hop_floor=None):
    """Step separation for P2 (proofs.tex, Lemma W): Delta >= 2 (D + L), with
    L = max_h (W_h + Lambda_h), Lambda_h = deltahat_h / eta, over all step unions.
    deltahat_h: largest per-hop bound at port h (C or S term).
    W_h: extended CBS busy period at h: (b + R T)/(R - r) for the class
    aggregate, plus credit recovery from the lowest credit with CDT freezing.
    D: largest end-to-end bound. Returns a dict of the components (seconds)."""
    from .nc_tsn import plan_certs, arch, REG_ARCHS, CBS_ARCHS
    dhat, W, D = {}, {}, 0.0
    unions = with_frame_floor(unions, prior_floor)
    reg = arch(unions[0]) in REG_ARCHS
    for u, cert in zip(unions, plan_certs(unions, radius, hop_floor)):
        if not cert.accepted:
            raise ValueError("separation_time needs certified unions")
        D = max([D] + [v for v in cert.flow_bounds.values()])
        for terms in cert.hop_terms.values():
            for t in terms:
                dhat[t.link] = max(dhat.get(t.link, 0.0), t.value)
        _busy_periods(u, W)
    # memory term only behind regulators; without them Lambda_h = 0
    lam = {h: (dhat.get(h, 0.0) / eta if reg else 0.0) for h in set(W) | set(dhat)}
    # Lemma "Regime separation" for CBS needs W_h <= D and 2 W_h <= W_h + Lambda_h
    # at ports with class B flows (the class A credit period at the start of a
    # class B period); without regulators Lambda_h is raised to W_h there.
    bports = {l for u in unions for l in u.ports if u.flows_on(l, "B")} if arch(unions[0]) in CBS_ARCHS else set()
    if not reg:
        for h in bports:
            lam[h] = max(lam.get(h, 0.0), W.get(h, 0.0))
    L = max(W.get(h, 0.0) + lam.get(h, 0.0) for h in set(W) | set(lam))
    ok = all(W.get(h, 0.0) <= min(D, lam.get(h, 0.0)) for h in bports)
    return {"D": D, "W_max": max(W.values()), "dhat_max": max(dhat.values()),
            "Lambda_max": max(lam.values(), default=0.0), "L": L,
            "Delta": 2 * (D + L) if ok else float("inf"), "classB_conditions": ok}


def plan_unions(base: Network, current: Dict[str, List[str]], target: Dict[str, List[str]], steps):
    """Step unions of a mixed plan (steps as returned by plan_mixed), starting
    with the initial state and ending with the final one."""
    cur = {k: list(v) for k, v in current.items() if k in target}
    stopped = set()
    st = lambda: {k: v for k, v in cur.items() if k not in stopped}
    out = [_version_union(base, st(), target, [])]
    for act, k in steps:
        if act == "mbb":
            out.append(_version_union(base, st(), target, [k]))
            cur[k] = list(target[k])
        elif act == "stop":
            out.append(_version_union(base, st(), target, []))
            stopped.add(k)
        else:
            cur[k] = list(target[k]); stopped.discard(k)
            out.append(_version_union(base, st(), target, []))
    out.append(_version_union(base, st(), target, []))
    return out


def separation_time_decrease(unions, eta: float, prior_floor=None, radius=1, hop_floor=None):
    """Refined separation (proofs.tex, Remark after Lemma W): the memory term
    of a regulator group g = C(i,j,k) is max over earlier unions k' < k of
    (C_g(U_k') - C_g(U_k))^+ / eta, since an old delay matters only where it
    exceeds the current per-hop bound. Last hops (S terms) have no regulator
    after them and carry no memory. Unions in plan order."""
    from .nc_tsn import plan_certs, arch, CBS_ARCHS
    seq, W, D = [], {}, 0.0
    unions = with_frame_floor(unions, prior_floor)
    for u, cert in zip(unions, plan_certs(unions, radius, hop_floor)):
        if not cert.accepted:
            raise ValueError("separation_time_decrease needs certified unions")
        D = max([D] + list(cert.flow_bounds.values()))
        g = {}
        for fname, terms in cert.hop_terms.items():
            cls = u.flows[fname].cls
            for t in terms:
                if t.hop.startswith("C("):
                    g[(t.hop, t.link, cls)] = t.value
        seq.append(g)
        _busy_periods(u, W)
    lam = {}
    for k in range(len(seq)):
        for key, v in seq[k].items():
            dec = max((seq[j][key] - v for j in range(k) if key in seq[j]), default=0.0)
            if dec > 0:
                lam[key[1]] = max(lam.get(key[1], 0.0), dec / eta)
    # Class B (lemmas "Slope changes" and "Regime separation"): at a port with
    # class B flows, the class A busy period in progress when a class B period
    # starts must lie in the window, so the memory term is at least W_h there.
    bports = {l for u in unions for l in u.ports if u.flows_on(l, "B")} if arch(unions[0]) in CBS_ARCHS else set()
    for h in bports:
        lam[h] = max(lam.get(h, 0.0), W.get(h, 0.0))
    L = max(W.get(h, 0.0) + lam.get(h, 0.0) for h in set(W) | set(lam))
    wd_ok = all(W.get(h, 0.0) <= D for h in bports)
    return {"D": D, "W_max": max(W.values()), "Lambda_max": max(lam.values(), default=0.0),
            "L": L, "Delta": 2 * (D + L) if wd_ok else float("inf"), "classB_W_le_D": wd_ok}


def plan_slopes(x: Network, y: Network):
    """Slope steps from the slopes of x to those of y, same flows (those of x).
    Order: lower class B, raise class A, then (after the flow steps of a
    plan) lower class A, raise class B; so that no envelope union needs
    I^A_hi + I^B_hi above what one of its end states already uses. Returns
    (raise_steps, lower_steps), each a list of [(link, slope, cls), ...]
    groups, or None if a step union does not certify. Steps with no change
    are omitted."""
    from .nc_tsn import certify
    cur = x.copy()
    out = []
    for cls, up in (("B", False), ("A", True), ("A", False), ("B", True)):
        grp = []
        for l, p in y.ports.items():
            a, b = cur.ports[l].idle_slope.get(cls), p.idle_slope.get(cls)
            if a is None or b is None or abs(a - b) < 1e-6 or (b > a) != up:
                continue
            grp.append((l, b, cls))
        if not grp:
            out.append([])
            continue
        nxt = cur.copy()
        for l, b, c in grp:
            nxt.ports[l].idle_slope = {**nxt.ports[l].idle_slope, c: b}
        if not certify(slope_union(cur, nxt)).accepted:
            return None
        out.append(grp)
        cur = nxt
    return [g for g in out[:2] if g], [g for g in out[2:] if g]


def certified_separation(unions, eta: float, prior_floor=None, radius=1, hop_floor=None):
    """Controller check before a plan is applied: every union certifies (raises
    otherwise), the class B conditions hold and every union is strictly stable.
    Returns Delta in seconds, or None if the plan is not certified."""
    import math
    try:
        d = separation_time_decrease(unions, eta, prior_floor, radius, hop_floor)["Delta"]
    except ValueError:
        return None
    return None if math.isinf(d) else d


def chain_floors(un1, radius=1, prior=None, hop_floor=None):
    """Floors that an earlier plan un1 passes to the next plan (corollary
    "Successive plans"): the largest frames per port and class, and the
    per-hop bounds of its final state."""
    from .nc_tsn import plan_certs, final_hop_bounds
    frames = plan_frame_floor(un1, prior)
    certs = plan_certs(with_frame_floor(un1, prior), radius, hop_floor)
    return frames, (final_hop_bounds(certs) if all(c.accepted for c in certs) else None)


def chain_settle(un1, un2, eta: float, t_det: float, radius=1, decrease=True):
    """Later plan un2 from the final state of un1, as in the corollary
    "Successive plans": H0 bounds of un2 are the union bounds (D', W'_h,
    deltahat'_h) of un1, the plan bounds of un2 use the final-state bounds of
    un1 as a floor, and Delta = max(2(D + Gamma), 2 D'). Returns Delta' of
    un1, Delta of un2, Q = Dbar + max_h (Wbar_h + Lambdabar_h), Wbar, and the
    earliest failure time after the last step of un1 is installed from which
    un2, started at t_fail + t_det, satisfies H0:
    Delta'/2 + Delta + Q + Wbar - t_det. None if un2 is not certified."""
    import math
    from .nc_tsn import arch, REG_ARCHS
    s1 = separation_time(un1, eta, radius=radius)
    d1 = (separation_time_decrease if decrease else separation_time)(un1, eta, radius=radius)["Delta"]
    frames, hf = chain_floors(un1, radius)
    if hf is None:
        return None
    try:
        d2 = (separation_time_decrease if decrease else separation_time)(un2, eta, frames, radius, hf)["Delta"]
    except ValueError:
        return None
    if math.isinf(d2):
        return None
    reg = arch(un1[0]) in REG_ARCHS
    Wbar = s1["W_max"]
    Q = s1["D"] + (s1["L"] if reg else Wbar)
    Delta2 = max(d2, 2 * s1["D"])
    return {"Delta1": d1, "Delta2": Delta2, "Delta2_raw": d2, "Q": Q, "Wbar": Wbar, "D1": s1["D"],
            "settle": d1 / 2 + Delta2 + Q + Wbar - t_det}
