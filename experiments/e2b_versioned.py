"""E2b: timing safety of reconfiguration with versioned updates.
Restore scenario: after repair, flows move from fallback paths back to their
original paths (shed flows re-added at the end). Compare: one-shot (all
changing flows switch together) vs planned single-flow sequence."""
import copy, json, random, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import compute_fallback
from certnet.topology import random_flows, ring
from certnet.transition import oneshot_versioned_ok, plan_mixed, plan_versioned

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
rows = []
for n, ch, F in [(12, 3, 60), (20, 6, 200)]:
    for seed in (0, 1):
        net, G = ring(n, hosts_per_switch=2 if n == 20 else 1, chords=ch, chord_seed=seed)
        random_flows(net, G, F, random.Random(seed), class_deadlines=DL)
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"][:8]:
            fb = compute_fallback(net, G, e)
            kept = [k for k in net.flows if k not in fb.shed]
            current = {k: fb.paths[k] for k in kept}
            target = {k: list(net.flows[k].path) for k in kept}
            changing = sum(current[k] != target[k] for k in kept)
            if not changing:
                continue
            base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
            t0 = time.perf_counter()
            one = oneshot_versioned_ok(base, current, target)
            plan, calls = plan_versioned(base, current, target)
            steps, interrupted, c2 = plan_mixed(base, current, target)
            rows.append({"mixed_found": steps is not None, "interrupted": len(interrupted), "n": n, "seed": seed, "edge": e, "flows": len(kept), "changing": changing,
                         "oneshot_safe": one, "planned_found": plan is not None,
                         "steps": len(plan) if plan else None, "calls": calls, "s": time.perf_counter() - t0})
            print(rows[-1], flush=True)
Path(ROOT / "results" / "e2b_versioned.json").write_text(json.dumps(rows, indent=1, default=list))
tot = len(rows)
print(f"scenarios={tot} oneshot_unsafe={sum(not r['oneshot_safe'] for r in rows)} "
      f"planned_found={sum(r['planned_found'] for r in rows)} "
      f"planned_found_when_oneshot_unsafe={sum(r['planned_found'] for r in rows if not r['oneshot_safe'])} "
      f"mixed_found={sum(r['mixed_found'] for r in rows)} interrupted_flows={sum(r['interrupted'] for r in rows)} "
      f"of changing={sum(r['changing'] for r in rows)}")
