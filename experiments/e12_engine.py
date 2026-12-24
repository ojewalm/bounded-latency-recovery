"""E12: repair engine (greedy, then exact capped search seeded with the greedy
value) at cap K on the E8 instances (ring 8 / 60 flows and ring 12 / 100
flows, seeds 0-3). Records greedy value and time, exact time and whether the
result is proven optimal. On ring 8 the value is checked against E5."""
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
from certnet.engine import repair
from certnet.fallback import apply_failure, compute_fallback
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--k", type=int, default=4)
ap.add_argument("--deadline", type=float, default=300.0)
ap.add_argument("--sizes", nargs="+", type=int, default=[8, 12])
ap.add_argument("--headroom", type=float, default=0.0)
ap.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2, 3])
ap.add_argument("--tag", default="")
a = ap.parse_args()
if a.headroom:
    SFX = SFX + f"_h{a.headroom:g}"
SFX = SFX + a.tag
e5 = {(r["seed"], tuple(r["edge"])): r for r in map(json.loads, (ROOT / "results" / "e5_tradeoff_filled.jsonl").read_text().splitlines())} if ARCH == "cbs_ats" else {}
out = ROOT / "results" / f"e12_engine_k{a.k}{SFX}.jsonl"
done = set()
if out.exists():
    done = {(r["n"], r["seed"], tuple(r["edge"])) for r in map(json.loads, out.read_text().splitlines())}
for n_sw, n_fl in ((8, 60), (12, 100)):
    if n_sw not in a.sizes:
        continue
    for seed in a.seeds:
        net, G = ring(n_sw, hosts_per_switch=2, chords=3, chord_seed=seed)
        _configure(net, ARCH)
        random_flows(net, G, n_fl, random.Random(seed), class_deadlines=DL, headroom=a.headroom)
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            if (n_sw, seed, tuple(e)) in done:
                continue
            fb = compute_fallback(net, G, e)
            if not fb.shed:
                continue
            st = apply_failure(net, e); st.flows = {}
            for k, p in fb.paths.items():
                g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
            cat = {k: net.flows[k] for k in fb.shed}
            r = repair(st, list(fb.shed), cat, PathCache(G, e), max_raised=a.k, deadline_s=a.deadline)
            assert certify(r.state).accepted
            row = {"n": n_sw, "seed": seed, "edge": e, "shed": len(fb.shed), "shed_value": sum(f.priority for f in cat.values()),
                   "greedy": r.greedy_value, "greedy_s": round(r.greedy_s, 3), "value": r.value, "source": r.source,
                   "optimal": r.optimal, "exact_s": round(r.exact_s, 2), "exact_complete": r.exact_complete}
            ref = e5.get((seed, tuple(e))) if n_sw == 8 else None
            if ref is not None and ref.get(f"k{a.k}") is not None and r.optimal:
                assert r.value == ref[f"k{a.k}"], ("mismatch with E5", row, ref[f"k{a.k}"])
                row["e5_match"] = True
            print(json.dumps(row), flush=True)
            with out.open("a") as fh:
                fh.write(json.dumps(row, default=list) + "\n")
