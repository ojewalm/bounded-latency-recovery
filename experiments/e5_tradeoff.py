"""E5: re-admitted priority versus the cap on raised ports (exact, exact_capped),
on the single-failure instances of E8 (rings of 8 and 12 switches).
For K in KS, the exact optimum with at most K raised ports; K = None is the
uncapped optimum from e8_exact_v2.jsonl."""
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
ap.add_argument("--ks", default="0,1,2,3,4,6,8")
ap.add_argument("--limit", type=float, default=60.0)
ap.add_argument("--sizes", default="8")
a = ap.parse_args()
KS = [int(x) for x in a.ks.split(",")]
ref = {(r["n"], r["seed"], tuple(r["edge"])): r for r in map(json.loads, (ROOT / "results" / "e8_exact_v2.jsonl").read_text().splitlines())}
out = ROOT / "results" / "e5_tradeoff.jsonl"
done = set()
if out.exists():
    done = {(r["n"], r["seed"], tuple(r["edge"])) for r in map(json.loads, out.read_text().splitlines())}
for n_sw, n_fl in [(int(s), {8: 60, 12: 100}[int(s)]) for s in a.sizes.split(",")]:
    for seed in range(4):
        net, G = ring(n_sw, hosts_per_switch=2, chords=3, chord_seed=seed)
        random_flows(net, G, n_fl, random.Random(seed), class_deadlines=DL, headroom=0.0)
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            key = (n_sw, seed, tuple(e))
            if key not in ref or key in done:
                continue
            fb = compute_fallback(net, G, e)
            st = apply_failure(net, e); st.flows = {}
            for k, p in fb.paths.items():
                g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
            cat = {k: net.flows[k] for k in fb.shed}
            pc = PathCache(G, e)
            row = {"n": n_sw, "seed": seed, "edge": list(e), "shed_value": ref[key]["shed_value"], "opt": ref[key]["opt"]}
            prev = -1
            for K in KS:
                r = exact_capped(st, list(fb.shed), cat, pc, max_raised=K, time_limit_s=a.limit)
                row[f"k{K}"] = r.gain if r.complete else None
                row[f"k{K}_s"] = round(r.wall_s, 2)
                if r.complete:
                    assert r.gain >= prev, ("value decreased with a larger cap", row)
                    assert r.gain <= ref[key]["opt"], ("capped above uncapped", row)
                    prev = r.gain
            print(json.dumps(row), flush=True)
            with out.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
