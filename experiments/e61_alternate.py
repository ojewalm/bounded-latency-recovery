"""E61: do successive plans accumulate pessimism?

Corollary "Successive plans" carries the final-state per-hop bounds and the
largest frames of each plan into the next one as floors. Here a network
alternates N times between two admissible configurations, the fallback state
X of a link failure and the original state Y (restore X -> Y, then move back
Y -> X), with the analysis engine alone. Per plan: whether the plan check
passes with the inherited floors, the largest end-to-end plan bound D, the
separation Delta = max(2(D + Gamma), 2 D'), and the largest ratio of a
final-state bound with the floors to the bound of that state analyzed alone.

12-switch rings with 3 chords, 2 hosts per switch, 80 flows, headroom 0.1,
seeds 0-4, the first 2 switch-to-switch failures per seed whose fallback moves
a flow. Output: results/e61_alternate_<arch>.jsonl, one line per plan.
"""
import argparse, json, math, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.topology import configure, random_flows, ring  # noqa: E402
from certnet.fallback import compute_fallback  # noqa: E402
from certnet.nc_tsn import certify, plan_certs  # noqa: E402
from certnet.transition import (plan_mixed, plan_unions, separation_time_decrease,  # noqa: E402
                                chain_floors, with_frame_floor)

ap = argparse.ArgumentParser()
ap.add_argument("--arch", default="tas_sp", choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--plans", type=int, default=20)
ap.add_argument("--seeds", type=int, default=5)
ap.add_argument("--edges", type=int, default=2)
A = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ETA = 0.01

out = open(ROOT / "results" / f"e61_alternate_{A.arch}.jsonl", "w")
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
        frames, hf, Dprev = None, None, 0.0
        cur, tgt = X, Y
        for p in range(A.plans):
            row = {"arch": A.arch, "seed": seed, "edge": list(e), "plan": p, "direction": "restore" if p % 2 == 0 else "back"}
            steps, _, _ = plan_mixed(base, cur, tgt)
            if steps is None:
                row["status"] = "no_plan"; print(json.dumps(row), file=out, flush=True); break
            un = plan_unions(base, cur, tgt, steps)
            try:
                s = separation_time_decrease(un, ETA, frames, 1, hf)
            except ValueError:
                row["status"] = "rejected"; print(json.dumps(row), file=out, flush=True); break
            if math.isinf(s["Delta"]):
                row["status"] = "rejected"; print(json.dumps(row), file=out, flush=True); break
            certs = plan_certs(with_frame_floor(un, frames), 1, hf)
            if not all(c.accepted for c in certs):
                row["status"] = "rejected"; print(json.dumps(row), file=out, flush=True); break
            own = certify(un[-1])
            infl = max(certs[-1].flow_bounds[f] / own.flow_bounds[f] for f in own.flow_bounds)
            row.update({"status": "ok", "steps": len(steps), "D_ms": s["D"] * 1e3,
                        "Delta_ms": max(s["Delta"], 2 * Dprev) * 1e3, "final_over_own_max": infl})
            print(json.dumps(row), file=out, flush=True)
            frames, hf = chain_floors(un, 1, frames, hf)
            assert hf is not None
            Dprev = s["D"]
            cur, tgt = tgt, cur
out.close()
