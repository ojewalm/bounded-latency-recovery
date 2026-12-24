"""E8b: exact optimum with at most K raised ports (exact_capped), compared with
the uncapped optimum (from e8_exact_v2.jsonl) and with ceg capped at K raises.
Checks: capped(K = all ports) == uncapped optimum; bnb4 (total cap) <= capped(4)."""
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
from certnet.exact import exact_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--k", type=int, default=4)
ap.add_argument("--limit", type=float, default=300.0)
a = ap.parse_args()
_bf = ROOT / "results" / f"e8_exact_v2_bnb{SFX}.jsonl"
bnb = {(r["n"], r["seed"], tuple(r["edge"])): r for r in map(json.loads, _bf.read_text().splitlines())} if _bf.exists() else {}
ref = {(r["n"], r["seed"], tuple(r["edge"])): r
       for r in map(json.loads, (ROOT / "results" / f"e8_exact_v2{SFX}.jsonl").read_text().splitlines())}
out = ROOT / "results" / f"e8b_capped{SFX}.jsonl"
done = set()
if out.exists():
    done = {(r["n"], r["seed"], tuple(r["edge"])) for r in map(json.loads, out.read_text().splitlines())}
for n_sw, n_fl in ((8, 60), (12, 100)):
    for seed in range(4):
        net, G = ring(n_sw, hosts_per_switch=2, chords=3, chord_seed=seed)
        _configure(net, ARCH)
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
            capk = exact_capped(st, list(fb.shed), cat, pc, max_raised=a.k, time_limit_s=a.limit)
            full = exact_capped(st, list(fb.shed), cat, pc, max_raised=len(st.ports), time_limit_s=a.limit)
            r = ref[key]
            row = {"n": n_sw, "seed": seed, "edge": list(e), "opt": r["opt"], "full_capped": full.gain,
                   f"opt{a.k}": capk.gain, f"opt{a.k}_raised": len(capk.raised) if capk.complete else None,
                   f"opt{a.k}_s": round(capk.wall_s, 2), "bnb4": bnb.get(key, {}).get("bnb4"), "ceg": r["ceg"], "complete": capk.complete and full.complete}
            if row["complete"]:
                assert full.gain == r["opt"], ("capped search with no cap differs from exact optimum", row)
                # ceg's max_raises is per admitted flow, so ceg4 is not capped in total ports
                assert row["bnb4"] is None or row["bnb4"] <= capk.gain, ("B&B above capped optimum", row)
            print(json.dumps(row), flush=True)
            with out.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
