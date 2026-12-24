"""E9c: trade-off between the permanent rate cost of graded rates and the
duration of a certified restore plan, on the restore plans of E9/E9b. The
rate cost of a flow is 1 - (1 - eta)^m_bar, with m_bar the largest number of
regulators on the paths a fallback may give it (three shortest surviving
paths over every single link failure)."""
import json, random, statistics as st, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import argparse as _ap_arch
_pa = _ap_arch.ArgumentParser(add_help=False)
_pa.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
_aa, _rest = _pa.parse_known_args()
ARCH = _aa.arch
SFX = "" if ARCH == "cbs_ats" else f"_{ARCH}"
sys.argv = [sys.argv[0]] + _rest
from certnet.topology import configure as _configure  # noqa: E402
from certnet.fallback import compute_fallback
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring
from certnet.transition import plan_mixed, plan_unions, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ETAS = (2e-4, 5e-4, 1e-3, 2e-3, 5e-3, 1e-2, 2e-2, 5e-2)
plans, mbar = [], []
for seed in range(5):
    net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
    _configure(net, ARCH)
    random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=0.1)
    links = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
    pcs = [PathCache(G, e) for e in links]
    for f in net.flows.values():
        mbar.append(max([len(f.path) - 2] + [len(p) - 2 for pc in pcs for p in pc(f.path[0], f.path[-1])]))
    for e in links:
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, _, _ = plan_mixed(base, cur, tgt)
        if steps is None:
            continue
        plans.append((len(steps), plan_unions(base, cur, tgt, steps)))
n_all = len(plans)
from certnet.transition import certified_separation as _cs  # noqa: E402
plans = [(n, u) for n, u in plans if _cs(u, 0.01) is not None]
out = {"plans": len(plans), "plans_built": n_all, "mbar_median": st.median(mbar), "mbar_max": max(mbar), "rows": []}
for eta in ETAS:
    sd = [separation_time_decrease(u, eta) for _, u in plans]
    r = [d["Delta"] for d in sd]
    # per-flow regulators with slack only at the source: a past delay of at most D forgets in D / eta
    pf = [2 * (d["D"] + d["W_max"] + d["D"] / eta) for d in sd]
    dur = [n * d for (n, _), d in zip(plans, r)]
    cost = [1 - (1 - eta) ** m for m in mbar]
    row = {"eta": eta, "Delta_median_ms": st.median(r) * 1e3, "Delta_max_ms": max(r) * 1e3,
           "plan_median_ms": st.median(dur) * 1e3, "source_only_Delta_median_ms": st.median(pf) * 1e3, "plan_max_ms": max(dur) * 1e3,
           "cost_median_pct": 100 * st.median(cost), "cost_max_pct": 100 * max(cost)}
    out["rows"].append(row)
    print({k: round(v, 3) for k, v in row.items()}, flush=True)
(ROOT / "results" / f"e9c_tradeoff{SFX}.json").write_text(json.dumps(out, indent=1))
