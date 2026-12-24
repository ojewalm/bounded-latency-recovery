"""E28: MILP repair with buffer limits. On the 8-switch E12 networks, every
class A buffer is set to the backlog bound of the pre-failure state (tight), so
repairs can be rejected for backlog. The MILP solution is certified and its
value compared with the exact capped search (K = 4)."""
import copy, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.exact import _build, exact_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.milp import repair_milp
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
out = ROOT / "results" / "e28_milp_buffer.jsonl"
for seed in range(4):
    net, G = ring(8, hosts_per_switch=2, chords=3, chord_seed=seed)
    random_flows(net, G, 60, random.Random(seed), class_deadlines=DL, headroom=0.0)
    bl = certify(net).backlogs
    for l, p in net.ports.items():
        p.buffer = max(bl.get((l, "A"), 0.0), 12000.0)
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        if not fb.shed:
            continue
        st = apply_failure(net, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
        if not certify(st).accepted:
            continue
        cat = {k: net.flows[k] for k in fb.shed}
        pc = PathCache(G, e)
        r = repair_milp(st, list(fb.shed), cat, pc, max_raised=4, time_limit_s=300)
        ok = certify(_build(st, cat, pc, r["assign"], r["raised"])).accepted
        x = exact_capped(st, list(fb.shed), cat, pc, max_raised=4, time_limit_s=300)
        row = {"seed": seed, "edge": e, "shed": len(fb.shed), "status": r["status"], "milp": r["value"], "certified": ok,
               "exact": x.gain, "exact_complete": x.complete, "solve_s": round(r["solve_s"], 2)}
        print(json.dumps(row), flush=True)
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
