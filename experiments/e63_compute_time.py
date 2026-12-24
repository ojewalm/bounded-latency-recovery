"""E63: copy of E23 that also times the plan check (plan_certs over the step unions, radius 1),
run on the current code for the computation-time paragraph.

E23: scale of the analysis, without packet simulation. Meshed rings of up to
100 switches and thousands of flows (2 hosts per switch, n/3 chords, headroom
0.1). Per size: admitted flows, certification time, fallback entry time,
restore plan time, separation Delta (refined, 1% per hop) and greedy capped
repair (K = 4) time, on a sample of single link failures."""
import argparse, copy, json, random, statistics as st, sys, time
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
from certnet.engine import greedy_capped, readmitted_value
from certnet.fallback import apply_failure, compute_fallback
from certnet.nc_tsn import certify, plan_certs
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring
from certnet.transition import plan_mixed, plan_unions, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--switches", type=int, required=True)
ap.add_argument("--flows", type=int, required=True)
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--failures", type=int, default=10)
ap.add_argument("--tries", type=int, default=50, help="flow-generator retries per request (does not affect timed operations)")
ap.add_argument("--out", default=str(ROOT / "results" / f"e63_compute{SFX}.jsonl"))
a = ap.parse_args()

t = time.perf_counter()
net, G = ring(a.switches, hosts_per_switch=2, chords=a.switches // 3, chord_seed=a.seed)
_configure(net, ARCH)
random_flows(net, G, a.flows, random.Random(a.seed), class_deadlines=DL, headroom=0.1, max_tries=a.tries)
t_admit = time.perf_counter() - t
ct = []
for _ in range(3):
    t = time.perf_counter(); assert certify(net).accepted; ct.append(time.perf_counter() - t)
links = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
edges = random.Random(a.seed).sample(links, min(a.failures, len(links)))
fb_t, plan_t, deltas, steps_n, rep_t, shed, readm, chk_t = [], [], [], [], [], [], [], []
for e in edges:
    t = time.perf_counter(); fb = compute_fallback(net, G, e); fb_t.append(time.perf_counter() - t)
    shed.append(len(fb.shed))
    kept = [k for k in net.flows if k not in fb.shed]
    cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
    if any(cur[k] != tgt[k] for k in kept):
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        t = time.perf_counter(); steps, intr, _ = plan_mixed(base, cur, tgt); plan_t.append(time.perf_counter() - t)
        if steps is not None:
            steps_n.append(len(steps))
            un = plan_unions(base, cur, tgt, steps)
            t = time.perf_counter(); plan_certs([u.copy() for u in un], 1); chk_t.append(time.perf_counter() - t)
            deltas.append(separation_time_decrease(un, 0.01)["Delta"])
    if fb.shed:
        s2 = apply_failure(net, e); s2.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); s2.flows[k] = g
        cat = {k: net.flows[k] for k in fb.shed}
        t = time.perf_counter(); r = greedy_capped(s2, list(fb.shed), cat, PathCache(G, e), 4); rep_t.append(time.perf_counter() - t)
        readm.append(readmitted_value(r, list(fb.shed), cat))
md = lambda x: st.median(x) if x else None
row = {"switches": a.switches, "requested": a.flows, "seed": a.seed, "flows": len(net.flows), "links": len(links),
       "admit_s": t_admit, "certify_ms": st.median(ct) * 1e3, "failures": len(edges),
       "fallback_entry_median_s": md(fb_t), "fallback_entry_max_s": max(fb_t),
       "table_estimate_s": md(fb_t) * len(links),
       "plans": len(deltas), "plan_median_s": md(plan_t), "plan_max_s": max(plan_t) if plan_t else None,
       "steps_median": md(steps_n), "Delta_median_ms": md(deltas) and md(deltas) * 1e3,
       "Delta_max_ms": max(deltas) * 1e3 if deltas else None,
       "checks": len(chk_t), "check_median_s": md(chk_t), "check_max_s": max(chk_t) if chk_t else None,
       "repairs": len(rep_t), "repair_median_s": md(rep_t), "repair_max_s": max(rep_t) if rep_t else None,
       "shed_mean": st.mean(shed), "readmitted_value_mean": st.mean(readm) if readm else None}
print(json.dumps(row), flush=True)
with open(a.out, "a") as fh:
    fh.write(json.dumps(row) + "\n")
