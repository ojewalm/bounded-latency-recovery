"""E24: MILP repair baseline on the E12 incidents (ring 8 / 60 flows, ring 12 /
100 flows, seeds 0-3, K = 4). Each MILP solution is rebuilt and certified;
its value is compared with the engine (E12: greedy, then exact search)."""
import argparse, copy, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import argparse as _ap_arch
_pa = _ap_arch.ArgumentParser(add_help=False)
_pa.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
_aa, _rest = _pa.parse_known_args()
ARCH = _aa.arch
SFX = "" if ARCH == "cbs_ats" else f"_{ARCH}"
sys.argv = [sys.argv[0]] + _rest
from certnet.topology import configure as _configure  # noqa: E402
from certnet.exact import _build
from certnet.fallback import apply_failure, compute_fallback
from certnet.milp import repair_milp
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--k", type=int, default=4)
ap.add_argument("--limit", type=float, default=300.0)
ap.add_argument("--sizes", nargs="+", type=int, default=[8, 12])
ap.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2, 3])
ap.add_argument("--max", type=int, default=10**9)
ap.add_argument("--out", default=str(ROOT / "results" / f"e24_milp{SFX}.jsonl"))
ap.add_argument("--headroom", type=float, default=0.0)
a = ap.parse_args()
if a.headroom:
    SFX = SFX + f"_h{a.headroom:g}"
    if a.out == str(ROOT / "results" / f"e24_milp_{ARCH}.jsonl"):
        a.out = str(ROOT / "results" / f"e24_milp{SFX}.jsonl")
e12 = {(r["n"], r["seed"], tuple(r["edge"])): r for r in map(json.loads, (ROOT / "results" / f"e12_engine_k{a.k}{SFX}.jsonl").read_text().splitlines())}
cnt = 0
for n_sw, n_fl in ((8, 60), (12, 100)):
    if n_sw not in a.sizes:
        continue
    for seed in a.seeds:
        net, G = ring(n_sw, hosts_per_switch=2, chords=3, chord_seed=seed)
        _configure(net, ARCH)
        random_flows(net, G, n_fl, random.Random(seed), class_deadlines=DL, headroom=a.headroom)
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            fb = compute_fallback(net, G, e)
            if not fb.shed or cnt >= a.max:
                continue
            cnt += 1
            st = apply_failure(net, e); st.flows = {}
            for k, p in fb.paths.items():
                g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
            cat = {k: net.flows[k] for k in fb.shed}
            pc = PathCache(G, e)
            r = repair_milp(st, list(fb.shed), cat, pc, max_raised=a.k, time_limit_s=a.limit)
            n = _build(st, cat, pc, r["assign"], r["raised"])
            ok = certify(n).accepted
            ref = e12.get((n_sw, seed, tuple(e)), {})
            row = {"n": n_sw, "seed": seed, "edge": e, "shed": len(fb.shed), "status": r["status"], "milp_value": r["value"],
                   "certified": ok, "solve_s": round(r["solve_s"], 2), "build_s": round(r["build_s"], 2),
                   "vars": r["vars"], "cons": r["cons"], "engine_value": ref.get("value"), "engine_optimal": ref.get("optimal"),
                   "engine_s": round(ref.get("greedy_s", 0) + ref.get("exact_s", 0), 2) if ref else None, "raised": len(r["raised"])}
            print(json.dumps(row), flush=True)
            with open(a.out, "a") as fh:
                fh.write(json.dumps(row) + "\n")
