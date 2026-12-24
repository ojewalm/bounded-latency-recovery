"""E64: upper limits on two refinements of Delta and the plan bounds, analysis only.

(a) No double charge of make-before-break versions. Any sound accounting of an
    mbb step must dominate both the state before and the state after it, so
    the plan bounds over the sequence of states (no step unions) are a lower
    limit on what such a refinement can reach.
(b) Per-step local Delta. For each step, D_k is the largest plan bound of the
    flows that share a port with a flow the step changes, and Gamma_k the
    largest busy-period bound (plus memory term) at the ports of those flows.
    sum_k 2 (D_k + Gamma_k) against (#steps) x Delta is an optimistic limit:
    no proof that such a Delta is sufficient exists.
Scenarios as in E61: 12-switch rings, 80 flows, headroom 0.1, seeds 0-4, the
first 2 switch-to-switch failures per seed whose fallback moves a flow; the
plan restores the original paths from the fallback state.
"""
import argparse, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.topology import configure, random_flows, ring  # noqa: E402
from certnet.fallback import compute_fallback  # noqa: E402
from certnet.nc_tsn import plan_certs  # noqa: E402
from certnet.transition import (plan_mixed, plan_unions, _version_union, _busy_periods,  # noqa: E402
                                separation_time, separation_time_decrease)

ap = argparse.ArgumentParser()
ap.add_argument("--arch", default="tas_sp", choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--seeds", type=int, default=5)
ap.add_argument("--edges", type=int, default=2)
A = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ETA = 0.01
sep = separation_time_decrease if A.arch == "tas_ats" else separation_time


def states(base, cur, tgt, steps):
    c = {k: list(v) for k, v in cur.items()}
    stopped = set()
    st = lambda: _version_union(base, {k: v for k, v in c.items() if k not in stopped}, tgt, [])
    out = [st()]
    for act, k in steps:
        if act in ("mbb", "start"):
            c[k] = list(tgt[k]); stopped.discard(k)
        else:
            stopped.add(k)
        out.append(st())
    return out


out = open(ROOT / "results" / f"e64_pessimism_{A.arch}.jsonl", "w")
for seed in range(A.seeds):
    net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
    configure(net, A.arch)
    random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=0.1)
    used = 0
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        if used >= A.edges:
            break
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        X = {k: list(fb.paths[k]) for k in kept}
        Y = {k: list(net.flows[k].path) for k in kept}
        if not any(X[k] != Y[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        used += 1
        steps, _, _ = plan_mixed(base, X, Y)
        if steps is None:
            continue
        un = plan_unions(base, X, Y, steps)
        s_un = sep([u.copy() for u in un], ETA)
        stt = states(base, X, Y, steps)
        try:
            s_st = sep([u.copy() for u in stt], ETA)
        except ValueError:
            s_st = None
        # plan bounds: largest per flow over the unions / states
        cu = plan_certs([u.copy() for u in un], 1)
        cs = plan_certs([u.copy() for u in stt], 1)
        pb_un = {}
        for c in cu:
            for f, v in c.flow_bounds.items():
                f0 = f.split("#")[0]; pb_un[f0] = max(pb_un.get(f0, 0.0), v)
        pb_st = {}
        for c in cs:
            for f, v in c.flow_bounds.items():
                pb_st[f] = max(pb_st.get(f, 0.0), v)
        ratio_pb = max(pb_un[f] / pb_st[f] for f in pb_st if pb_st.get(f))
        # (b) local Delta per step, with the union plan bounds
        W = {}
        for u in un:
            _busy_periods(u, W)
        dhat = {}
        for c in cu:
            for terms in c.hop_terms.values():
                for t in terms:
                    dhat[t.link] = max(dhat.get(t.link, 0.0), t.value)
        lam = (lambda h: dhat.get(h, 0.0) / ETA) if A.arch == "tas_ats" else (lambda h: 0.0)
        local = []
        for k_idx, (act, k) in enumerate(steps):
            u = un[k_idx + 1]
            changed_links = set()
            for f in u.flows.values():
                if f.name.split("#")[0] == k:
                    changed_links |= set(f.links())
            near = [f for f in u.flows.values() if set(f.links()) & changed_links]
            Dk = max(cu[k_idx + 1].flow_bounds[f.name] for f in near)
            ports = set().union(*[set(f.links()) for f in near])
            Gk = max(W.get(h, 0.0) + lam(h) for h in ports)
            local.append(2 * (Dk + Gk))
        row = {"arch": A.arch, "seed": seed, "edge": list(e), "steps": len(steps),
               "mbb_steps": sum(a == "mbb" for a, _ in steps),
               "Delta_union_ms": s_un["Delta"] * 1e3,
               "Delta_states_ms": None if s_st is None else s_st["Delta"] * 1e3,
               "D_union_ms": s_un["D"] * 1e3, "D_states_ms": None if s_st is None else s_st["D"] * 1e3,
               "planbound_union_over_states_max": ratio_pb,
               "plan_len_global_ms": len(steps) * s_un["Delta"] * 1e3,
               "plan_len_local_ms": sum(local) * 1e3,
               "local_over_global_median": sorted(x / s_un["Delta"] for x in local)[len(local) // 2]}
        print(json.dumps(row), file=out, flush=True)
out.close()
