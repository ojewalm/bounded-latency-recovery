"""E2 (pilot): transient guarantee violations during reconfiguration.

Scenario: a ring TSN network runs a certified flow set. A link fails and the
certified fallback is installed. When the link is repaired, flows are moved
back to their original paths. We compare:
  * one-shot: update every affected switch in a fixed (sorted) order without
    planning, certifying each intermediate (union) state after the fact;
  * planned: search for an order in which every intermediate state certifies.
Shed flows are re-admitted only after all path changes (admission is certified
on the final state), so the comparison isolates the transition itself.
"""
import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from certnet.fallback import compute_fallback  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.topology import random_flows, ring  # noqa: E402
from certnet.transition import nodes_to_update, one_shot_violations, plan_sequence  # noqa: E402


def run(n_switches, n_flows, seeds, slack):
    rows = []
    for seed in range(seeds):
        rng = random.Random(seed)
        net, G = ring(n_switches)
        random_flows(net, G, n_flows, rng, slack_range=slack)
        assert certify(net).accepted
        for edge in [e for e in G.edges() if not (e[0].startswith("h") or e[1].startswith("h"))]:
            fb = compute_fallback(net, G, edge)
            kept = [k for k in net.flows if k not in fb.shed]
            if not any(fb.paths[k] != net.flows[k].path for k in kept):
                continue
            base = net.copy()
            base.flows = {k: base.flows[k] for k in kept}
            old = {k: fb.paths[k] for k in kept}
            new = {k: list(net.flows[k].path) for k in kept}
            todo = nodes_to_update(old, new)
            if len(todo) > 7:
                continue
            t0 = time.perf_counter()
            one_shot = one_shot_violations(base, old, new)
            t1 = time.perf_counter()
            order, reports = plan_sequence(base, old, new)
            t2 = time.perf_counter()
            rows.append({
                "seed": seed, "edge": list(edge), "flows": len(kept), "moved": sum(old[k] != new[k] for k in kept),
                "nodes": len(todo), "one_shot_violations": len(one_shot),
                "one_shot_kinds": sorted({k for _, k in one_shot}),
                "planned_found": order is not None, "plan_len": len(order) if order else None,
                "t_one_shot_ms": (t1 - t0) * 1e3, "t_plan_ms": (t2 - t1) * 1e3,
            })
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--switches", type=int, default=8)
    ap.add_argument("--flows", type=int, default=60)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--slack-lo", type=float, default=1.05)
    ap.add_argument("--slack-hi", type=float, default=1.5)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    rows = run(a.switches, a.flows, a.seeds, (a.slack_lo, a.slack_hi))
    n = len(rows)
    unsafe = sum(r["one_shot_violations"] > 0 for r in rows)
    found = sum(r["planned_found"] for r in rows)
    summary = {
        "scenarios": n,
        "one_shot_unsafe": unsafe,
        "planned_found": found,
        "planned_found_among_one_shot_unsafe": sum(r["planned_found"] for r in rows if r["one_shot_violations"] > 0),
        "median_plan_ms": statistics.median(r["t_plan_ms"] for r in rows) if rows else None,
        "violation_kinds": sorted({k for r in rows for k in r["one_shot_kinds"]}),
    }
    print(json.dumps(summary, indent=2))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
