"""E6: computation costs. Fallback table (all switch-switch single-link
failures): total precompute time, per-entry time, entries; restore planning
(mixed) time; constrained repair time. 20-switch meshed ring, 2 hosts/switch,
6 chords, 200 requested flows, headroom 0.1, 2 seeds."""
import copy, json, random, statistics, sys, time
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
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import annotate, constrained_repair
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring
from certnet.transition import plan_mixed

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
res = []
import argparse as _ap6
_p6 = _ap6.ArgumentParser(); _p6.add_argument("--seeds", nargs="+", type=int, default=[0, 1])
_p6.add_argument("--switches", type=int, default=20); _p6.add_argument("--flows", type=int, default=200)
_p6.add_argument("--chords", type=int, default=6); _p6.add_argument("--tries", type=int, default=None)
_p6.add_argument("--out", default=None)
_A6 = _p6.parse_args(sys.argv[1:]); SEEDS = _A6.seeds
for seed in SEEDS:
    net, G = ring(_A6.switches, hosts_per_switch=2, chords=_A6.chords, chord_seed=seed)
    _configure(net, ARCH)
    random_flows(net, G, _A6.flows, random.Random(seed), class_deadlines=DL, headroom=0.1, **({"max_tries": _A6.tries} if _A6.tries else {}))
    cell_of, app_of = annotate(net, _A6.switches, 5, random.Random(seed))
    t = time.perf_counter(); certify(net); t_cert = time.perf_counter() - t
    fb_t, plan_t, rep_t, interrupted, shed, gain = [], [], [], [], [], []
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        t = time.perf_counter(); fb = compute_fallback(net, G, e); fb_t.append(time.perf_counter() - t)
        shed.append(len(fb.shed))
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        t = time.perf_counter(); steps, intr, _ = plan_mixed(base, cur, tgt); plan_t.append(time.perf_counter() - t)
        interrupted.append(len(intr))
        st = apply_failure(net, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
        if fb.shed:
            t = time.perf_counter()
            r = constrained_repair(st, fb.shed, {k: net.flows[k] for k in fb.shed}, PathCache(G, e), {}, cell_of, app_of)
            rep_t.append(time.perf_counter() - t); gain.append(len(set(r.state.flows) & set(fb.shed)))
    row = {"seed": seed, "flows": len(net.flows), "certify_ms": t_cert * 1e3, "entries": len(fb_t),
           "table_total_s": sum(fb_t), "entry_median_s": statistics.median(fb_t), "entry_max_s": max(fb_t),
           "restore_plan_median_s": statistics.median(plan_t), "restore_plan_max_s": max(plan_t),
           "repair_median_s": statistics.median(rep_t) if rep_t else None,
           "repair_max_s": max(rep_t) if rep_t else None,
           "shed_mean": statistics.mean(shed), "readmitted_by_repair_mean": statistics.mean(gain) if gain else 0}
    res.append(row); print(json.dumps(row), flush=True)
Path(_A6.out or (ROOT / "results" / f"e6_costs{SFX}.json")).write_text(json.dumps(res, indent=1))
