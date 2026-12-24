"""E8: optimality gap of the repair heuristics on small instances.
Instances: every single switch-switch link failure with 1-6 shed flows on
meshed rings (8 and 12 switches). For each: exact optimum in Omega (see
certnet.exact) (no cap on raised ports, so an upper bound for capped policies); ceg_repair (no LLM)
and scoped_search with full scope (restricted to admit + slope moves would be
weaker; full scope also moves/drops, so it can exceed Omega)."""
import argparse, copy, json, random, sys, time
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
from certnet.exact import candidate_ports, check_slope_monotone, exact_optimum
from certnet.fallback import apply_failure, compute_fallback
from certnet.nc_tsn import certify
from certnet.scoped import PathCache, ceg_repair, full_scope, scoped_search
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--max-shed", type=int, default=6)
a = ap.parse_args()
out = ROOT / "results" / f"e8_exact_v2{SFX}.jsonl"
done = set()
if out.exists():
    done = {(r["n"], r["seed"], tuple(r["edge"])) for r in map(json.loads, out.read_text().splitlines())}
mono_checked = False
for n_sw, n_fl in ((8, 60), (12, 100)):
    for seed in range(4):
        net, G = ring(n_sw, hosts_per_switch=2, chords=3, chord_seed=seed)
        _configure(net, ARCH)
        random_flows(net, G, n_fl, random.Random(seed), class_deadlines=DL, headroom=0.0)
        if not mono_checked:
            assert check_slope_monotone(net, list(net.ports), random.Random(0)), "slope monotonicity fails"
            mono_checked = True
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            if (n_sw, seed, e) in done:
                continue
            fb = compute_fallback(net, G, e)
            if not fb.shed or len(fb.shed) > a.max_shed:
                continue
            st = apply_failure(net, e); st.flows = {}
            for k, p in fb.paths.items():
                g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
            cat = {k: net.flows[k] for k in fb.shed}
            pc = PathCache(G, e)
            shed_val = sum(cat[k].priority for k in fb.shed)
            opt = exact_optimum(st, list(fb.shed), cat, pc)
            ceg = ceg_repair(st, list(fb.shed), cat, pc)
            ceg4 = ceg_repair(st, list(fb.shed), cat, pc, max_raises=4)
            ful = scoped_search(st, list(fb.shed), cat, pc, full_scope(st), budget=3000)
            row = {"n": n_sw, "seed": seed, "edge": list(e), "shed": len(fb.shed), "shed_value": shed_val,
                   "cand_ports": len(candidate_ports(st, list(fb.shed), cat, pc)),
                   "opt": opt.gain, "opt_calls": opt.calls, "opt_s": round(opt.wall_s, 2),
                   "ceg": ceg.gain, "ceg_s": round(ceg.wall_s, 2), "ceg_raised_ports": ceg.slope_changes,
                   "ceg4": ceg4.gain,
                   "full": ful.gain, "full_s": round(ful.wall_s, 2)}
            assert ceg.gain <= opt.gain and ceg4.gain <= opt.gain, ("heuristic above exact optimum", row)
            assert check_slope_monotone(st, list(st.ports), random.Random(1), trials=5), "slope monotonicity fails"
            print(json.dumps(row), flush=True)
            with out.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
