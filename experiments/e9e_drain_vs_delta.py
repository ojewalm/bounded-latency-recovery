"""E9e: on the restoration plans of E9 (12-switch rings, 80 flows, 10%
headroom), compare the separation time Delta with the drain-time wait of a
designer following Kostrzewa and Ernst: the largest end-to-end bound of any
single configuration of the plan, each analysed alone."""
import json, random, statistics as st, sys, argparse
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
ap = argparse.ArgumentParser(); ap.add_argument("--arch", required=True); ap.add_argument("--out", default=None); a = ap.parse_args()
from certnet.topology import configure, random_flows, ring
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify
from certnet.transition import plan_mixed, plan_unions, separation_time, separation_time_decrease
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
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, _, _ = plan_mixed(base, cur, tgt)
        if steps is None:
            continue
        us = plan_unions(base, cur, tgt, steps)
        try:
            s = (separation_time_decrease if a.arch == "tas_ats" else separation_time)(us, 0.01)
        except ValueError:
            continue
        drain = max(max(v for v in certify(u.copy()).flow_bounds.values()) for u in us)
        rows.append({"seed": seed, "edge": list(e), "Delta_ms": s["Delta"] * 1e3, "drain_ms": drain * 1e3})
out = Path(a.out) if a.out else ROOT / "results" / f"e9e_drain_vs_delta_{a.arch}.jsonl"
out.write_text("\n".join(map(json.dumps, rows)) + "\n")
r = [x["Delta_ms"] / x["drain_ms"] for x in rows]
print(a.arch, len(rows), "plans; Delta/drain median", round(st.median(r), 2), "min", round(min(r), 2), "max", round(max(r), 2),
      "; drain median ms", round(st.median(x["drain_ms"] for x in rows), 3), "Delta median ms", round(st.median(x["Delta_ms"] for x in rows), 3))
