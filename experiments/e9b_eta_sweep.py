"""E9b: separation Delta (global memory term, Lemma 6, and refined term,
Lemma 7) on the restore plans of E9, as a function of the slack eta, down to
the 2e-4 margin of the 802.1Q rate cascade."""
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
from certnet.topology import random_flows, ring
from certnet.transition import plan_mixed, plan_unions, separation_time, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ETAS = (2e-4, 1e-3, 1e-2, 5e-2, 0.2)
plans = []
for seed in range(5):
    net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
    _configure(net, ARCH)
    random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=0.1)
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, intr, _ = plan_mixed(base, cur, tgt)
        if steps is None:
            continue
        plans.append((len(steps), plan_unions(base, cur, tgt, steps)))
n_all = len(plans)
from certnet.transition import certified_separation as _cs  # noqa: E402
plans = [(n, u) for n, u in plans if _cs(u, 0.01) is not None]
out = {"plans": len(plans), "plans_built": n_all}
for eta in ETAS:
    g = [separation_time(u, eta)["Delta"] for _, u in plans]
    r = [separation_time_decrease(u, eta)["Delta"] for _, u in plans]
    dur = [n * d for (n, _), d in zip(plans, r)]
    out[str(eta)] = {"global_median_ms": st.median(g) * 1e3, "refined_median_ms": st.median(r) * 1e3,
                     "refined_max_ms": max(r) * 1e3, "plan_median_ms": st.median(dur) * 1e3,
                     "source_cost_M4": 1 - (1 - eta) ** 4}
    print(eta, {k: round(v, 3) for k, v in out[str(eta)].items()}, flush=True)
(ROOT / "results" / f"e9b_eta_sweep{SFX}.json").write_text(json.dumps(out, indent=1))
