"""E9d: on the restoration plans of E9 (12-switch rings, 80 flows, 10%
headroom), (1) how often the planner returns no plan, (2) the ratio of the
plan bound of a flow to its bound in the same union analysed alone, and
(3) how many moving flows the plan stops (break-before-make)."""
import json, random, statistics as st, sys, argparse
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
ap = argparse.ArgumentParser(); ap.add_argument("--arch", required=True); ap.add_argument("--out", default=None); a = ap.parse_args()
from certnet.topology import configure, random_flows, ring
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify, plan_certs
from certnet.transition import plan_mixed, plan_unions
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
rows = []
for seed in range(5):
    net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
    configure(net, a.arch)
    random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=0.1)
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        moving = [k for k in kept if cur[k] != tgt[k]]
        if not moving:
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, intr, _ = plan_mixed(base, cur, tgt)
        row = {"seed": seed, "edge": list(e), "moving": len(moving), "flows": len(kept)}
        if steps is None:
            row["plan"] = False; rows.append(row); continue
        row.update(plan=True, steps=len(steps), stopped=len(intr))
        us = plan_unions(base, cur, tgt, steps)
        pc = plan_certs([u.copy() for u in us], radius=1)
        row["plan_ok"] = all(c.accepted for c in pc)
        rat = []
        for u, c in zip(us, pc):
            alone = certify(u.copy())
            for n, v in c.flow_bounds.items():
                w = alone.flow_bounds.get(n)
                if w and w != float("inf") and v != float("inf"):
                    rat.append(v / w)
        row["ratio_max"] = max(rat); row["ratio_med"] = st.median(rat)
        rows.append(row)
out = Path(a.out) if a.out else ROOT / "results" / f"e9d_plan_pessimism_{a.arch}.jsonl"
out.write_text("\n".join(map(json.dumps, rows)) + "\n")
ok = [r for r in rows if r.get("plan")]
print(a.arch, "transitions", len(rows), "plans", len(ok), "plan-bounds admissible", sum(r["plan_ok"] for r in ok))
print("ratio plan/alone: median of medians", round(st.median(r["ratio_med"] for r in ok), 3),
      "median of max", round(st.median(r["ratio_max"] for r in ok), 3), "max", round(max(r["ratio_max"] for r in ok), 3))
print("moving", sum(r["moving"] for r in ok), "stopped", sum(r["stopped"] for r in ok),
      "plans with a stop", sum(r["stopped"] > 0 for r in ok))
