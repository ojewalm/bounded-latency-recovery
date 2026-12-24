"""E20: the exact capped search with classes A and B against brute force.

Raising a class A slope can only raise class B bounds, so the exact search
prunes with class A at I_max and class B at the current slopes, and treats a
class B violation without raises as unrepairable. On small incidents (1 to 3
shed flows, a cap of one raised port), we enumerate every assignment and every
single raised port, certify each, and check that the exact search returns the
brute-force optimum and that its state certifies.
"""
import copy, itertools, json, random, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.exact import _build, candidate_ports, exact_capped  # noqa: E402
from certnet.fallback import apply_failure, compute_fallback  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.scoped import PathCache  # noqa: E402
from certnet.topology import default_port, random_flows, ring  # noqa: E402

DLA = {3: 200e-6, 2: 400e-6, 1: 800e-6}
DLB = {3: 600e-6, 2: 1200e-6, 1: 2400e-6}
rows = []
for seed in range(6):
    def port():
        p = default_port(cdt=(0.0, 0.0))
        p.idle_slope = {"A": 0.5e9, "B": 0.2e9}
        return p
    net, G = ring(8, hosts_per_switch=2, port_factory=port, chords=3, chord_seed=seed)
    rng = random.Random(seed)
    random_flows(net, G, 40, rng, class_deadlines=DLA, cls="A", prefix="a")
    random_flows(net, G, 40, rng, class_deadlines=DLB, cls="B", prefix="b")
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        if not 1 <= len(fb.shed) <= 3:
            continue
        st = apply_failure(net, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
        cat = {k: net.flows[k] for k in fb.shed}
        pc = PathCache(G, e)
        shed = list(fb.shed)
        t0 = time.perf_counter()
        ex = exact_capped(st, shed, cat, pc, max_raised=1, time_limit_s=600)
        t_ex = time.perf_counter() - t0
        if ex.assignment:
            assert certify(_build(st, cat, pc, ex.assignment, ex.raised)).accepted
        ports = candidate_ports(st)
        opts = {s: [None] + list(range(len(pc(cat[s].path[0], cat[s].path[-1])))) for s in shed}
        best = 0
        for choice in itertools.product(*[opts[s] for s in shed]):
            assign = tuple((s, i) for s, i in zip(shed, choice) if i is not None)
            v = sum(cat[s].priority for s, _ in assign)
            if v <= best:
                continue
            if any(certify(_build(st, cat, pc, assign, U)).accepted for U in [()] + [(p,) for p in ports]):
                best = v
        row = {"seed": seed, "edge": list(e), "shed": len(shed), "shed_B": sum(cat[s].cls == "B" for s in shed),
               "exact": max(ex.gain, 0), "brute": best, "complete": ex.complete, "exact_s": round(t_ex, 2)}
        rows.append(row)
        print(json.dumps(row), flush=True)
(ROOT / "results" / "e20_engine_classb.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n")
print("incidents", len(rows), "mismatches", sum(r["exact"] != r["brute"] for r in rows),
      "with class B shed", sum(r["shed_B"] > 0 for r in rows))
