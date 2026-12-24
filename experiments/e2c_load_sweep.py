"""E2c: restore transitions vs load. 12-switch meshed ring, class deadlines,
headroom h in {0, 0.1, 0.2, 0.3} with 60 requested flows; 3 seeds; all switch-switch link failures."""
import json, random, statistics, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify
from certnet.topology import random_flows, ring
from certnet.transition import oneshot_versioned_ok, plan_mixed

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
out = []
F = 60
for H in (0.0, 0.1, 0.2, 0.3):
    agg = {"scen": 0, "oneshot_unsafe": 0, "changing": 0, "interrupted": 0, "admitted": [], "min_slack_us": []}
    for seed in (0, 1, 2):
        net, G = ring(12, chords=3, chord_seed=seed)
        random_flows(net, G, F, random.Random(seed), class_deadlines=DL, headroom=H)
        sl = certify(net).slack(net)
        agg["admitted"].append(len(net.flows)); agg["min_slack_us"].append(min(sl.values()) * 1e6)
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            fb = compute_fallback(net, G, e)
            kept = [k for k in net.flows if k not in fb.shed]
            cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
            ch = sum(cur[k] != tgt[k] for k in kept)
            if not ch:
                continue
            base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
            steps, intr, _ = plan_mixed(base, cur, tgt)
            assert steps is not None
            agg["scen"] += 1; agg["changing"] += ch; agg["interrupted"] += len(intr)
            agg["oneshot_unsafe"] += not oneshot_versioned_ok(base, cur, tgt)
    row = {"headroom": H, "admitted_mean": statistics.mean(agg["admitted"]),
           "min_slack_us_mean": round(statistics.mean(agg["min_slack_us"]), 1), "scenarios": agg["scen"],
           "oneshot_unsafe": agg["oneshot_unsafe"], "changing": agg["changing"], "interrupted": agg["interrupted"]}
    out.append(row); print(row, flush=True)
Path(ROOT / "results" / "e2c_headroom_sweep.json").write_text(json.dumps(out, indent=1))
