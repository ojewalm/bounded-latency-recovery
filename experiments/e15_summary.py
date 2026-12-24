"""Summarise E15 per topology and arm (pooled over regulators and phases)."""
import collections, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
# Per-flow runs from e15_baselines.jsonl; interleaved runs from the rerun with
# one group table per output port (the certifier's IR placement).
rows = [r for r in map(json.loads, (ROOT / "results" / "e15_baselines.jsonl").read_text().splitlines())
        if r["regulator"] == "per-flow"]
rows += [json.loads(l) for l in (ROOT / "results" / "e15_baselines_ir_ijk.jsonl").read_text().splitlines()]
g = collections.defaultdict(list)
for r in rows:
    g[(r["topo"], r["arm"])].append(r)
    g[("all", r["arm"])].append(r)
print(f"{'topo':7} {'arm':12} {'runs':>4} {'miss':>4} {'>bnd':>4} {'max/dl':>7} {'max/bnd':>7} {'mov/bnd':>7} {'Delta ms med':>12}")
out = {}
for (t, arm), rs in sorted(g.items()):
    d = sorted(r["Delta_ms"] for r in rs)
    out[f"{t}/{arm}"] = o = {"runs": len(rs), "misses": sum(r["misses"] for r in rs), "over_bound": sum(r["over_bound"] for r in rs),
                             "max_over_deadline": max(r["max_over_deadline"] for r in rs), "max_over_bound": max(r["max_over_bound"] for r in rs),
                             "moving_max_over_bound": max(r["moving_max_over_bound"] for r in rs),
                             "Delta_ms_median": d[len(d) // 2], "Delta_ms_max": d[-1],
                             "oneshot_unsafe": sum(r["oneshot_unsafe"] for r in rs)}
    print(f"{t:7} {arm:12} {o['runs']:4} {o['misses']:4} {o['over_bound']:4} {o['max_over_deadline']:7.3f} {o['max_over_bound']:7.3f} {o['moving_max_over_bound']:7.3f} {o['Delta_ms_median']:6.2f}/{o['Delta_ms_max']:.2f}  unsafe-oneshot {o['oneshot_unsafe']}")
(ROOT / "results" / "e15_summary.json").write_text(json.dumps(out, indent=1))
