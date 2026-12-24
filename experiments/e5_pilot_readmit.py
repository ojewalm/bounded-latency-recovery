"""E5 pilot: how much does a certified improvement step recover over the
fallback? Fallback sheds flows it cannot reroute within deadlines; a greedy
re-admission heuristic (non-FM baseline) tries k-shortest alternative paths."""
import json, random, statistics, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from certnet.agent import describe_incident, greedy_improve
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify
from certnet.topology import random_flows, ring

rows = []
for seed in range(5):
    net, G = ring(8)
    random_flows(net, G, 60, random.Random(seed), slack_range=(1.05, 1.5))
    for edge in [e for e in G.edges() if e[0].startswith("s") and e[1].startswith("s")]:
        fb = compute_fallback(net, G, edge)
        if not fb.shed:
            continue
        state = net.copy()
        for k in list(state.flows):
            if k in fb.shed: del state.flows[k]
            else: state.flows[k].path = fb.paths[k]
        state.ports.pop(edge, None); state.ports.pop(edge[::-1], None)
        cat = {k: net.flows[k] for k in fb.shed}
        inc = describe_incident(state, G, edge, fb.shed, cat, k_paths=4)
        t0 = time.perf_counter()
        final = greedy_improve(state, G, cat, inc)
        assert certify(final).accepted
        rows.append({"seed": seed, "edge": edge, "flows": len(net.flows), "affected": len(fb.affected),
                     "shed": len(fb.shed), "readmitted": len(final.flows) - len(state.flows),
                     "t_s": time.perf_counter() - t0})
tot_shed = sum(r["shed"] for r in rows); tot_re = sum(r["readmitted"] for r in rows)
print(json.dumps({"scenarios": len(rows), "flows_per_net": statistics.mean(r["flows"] for r in rows),
                  "mean_affected": statistics.mean(r["affected"] for r in rows),
                  "mean_shed_by_fallback": statistics.mean(r["shed"] for r in rows),
                  "readmitted_total": tot_re, "shed_total": tot_shed,
                  "median_time_s": statistics.median(r["t_s"] for r in rows)}, indent=2))
Path("results/e5_pilot.json").write_text(json.dumps(rows, default=list, indent=1))
