"""E5: recompute the (instance, cap) entries of e5_tradeoff.jsonl that timed
out, with a longer limit. Writes e5_tradeoff_filled.jsonl (original kept)."""
import argparse, copy, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.exact import exact_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--limit", type=float, default=900.0)
a = ap.parse_args()
KS = [0, 1, 2, 3, 4, 6, 8]
src = [json.loads(l) for l in (ROOT / "results" / "e5_tradeoff.jsonl").read_text().splitlines()]
out = ROOT / "results" / "e5_tradeoff_filled.jsonl"
done = {}
if out.exists():
    done = {(r["seed"], tuple(r["edge"])): r for r in map(json.loads, out.read_text().splitlines())}
nets = {}
for r in src:
    key = (r["seed"], tuple(r["edge"]))
    if key in done:
        continue
    missing = [k for k in KS if r[f"k{k}"] is None]
    if missing:
        if r["seed"] not in nets:
            net, G = ring(8, hosts_per_switch=2, chords=3, chord_seed=r["seed"])
            random_flows(net, G, 60, random.Random(r["seed"]), class_deadlines=DL, headroom=0.0)
            nets[r["seed"]] = (net, G)
        net, G = nets[r["seed"]]
        e = tuple(r["edge"])
        fb = compute_fallback(net, G, e)
        st = apply_failure(net, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
        cat = {k: net.flows[k] for k in fb.shed}
        pc = PathCache(G, e)
        for K in missing:
            res = exact_capped(st, list(fb.shed), cat, pc, max_raised=K, time_limit_s=a.limit)
            r[f"k{K}"] = res.gain if res.complete else None
            r[f"k{K}_s"] = round(res.wall_s, 2)
        vals = [r[f"k{k}"] for k in KS if r[f"k{k}"] is not None]
        assert vals == sorted(vals) and max(vals) <= r["opt"], ("monotonicity", r)
        print(json.dumps(r), flush=True)
    with out.open("a") as fh:
        fh.write(json.dumps(r) + "\n")
