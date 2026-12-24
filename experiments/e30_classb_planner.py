"""E30: how often the planner finds no certified restore plan with classes A
and B. Networks as in E18 (12-switch rings, class A and B flows, 10% headroom),
plus denser ones without the one-flow-per-host thinning; for every switch-to-
switch link failure whose fallback moves flows, the restore plan from the
fallback state back to the original state is computed."""
import json, random, sys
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
sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify
from certnet.topology import default_port, random_flows, ring
from certnet.transition import certified_separation, plan_frame_floor, plan_mixed, plan_unions

DLA = {3: 200e-6, 2: 400e-6, 1: 800e-6}
DLB = {3: 800e-6, 2: 1600e-6, 1: 3200e-6}
C = 1e9; BASE = {"A": 0.4, "B": 0.3}


def port():
    p = default_port(cdt=(0.0, 0.0), be=wire_be())
    p.idle_slope = {x: BASE[x] * C for x in BASE}
    return p


rows = []
for dense in (False, True):
    for seed in range(5):
        net, G = ring(12, hosts_per_switch=6, port_factory=port, chords=3, chord_seed=seed)
        _configure(net, ARCH)
        rng0 = random.Random(seed)
        n = 60 if dense else 40
        random_flows(net, G, n, rng0, frame_range=(1000, 12000), class_deadlines=DLA, headroom=0.1, cls="A", prefix="a")
        random_flows(net, G, n, rng0, frame_range=(1000, 12000), class_deadlines=DLB, headroom=0.1, cls="B", prefix="b")
        assert certify(net).accepted
        tot = ok = adm = 0; deltas = []
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            fb = compute_fallback(net, G, e)
            kept = [k for k in net.flows if k not in fb.shed]
            cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
            if not any(cur[k] != tgt[k] for k in kept):
                continue
            base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
            steps, _, _ = plan_mixed(base, cur, tgt)
            tot += 1; ok += steps is not None
            if steps is not None:
                # admissible plan: every union admissible with the frame sizes of
                # this and the earlier plan, class B conditions, finite Delta
                d = certified_separation(plan_unions(base, cur, tgt, steps), 0.01, plan_frame_floor([net]))
                adm += d is not None
                if d is not None:
                    deltas.append(d)
        row = {"dense": dense, "seed": seed, "flows": len(net.flows), "classB": sum(f.cls == "B" for f in net.flows.values()),
               "restores": tot, "planned": ok, "admissible": adm,
               "Delta_ms_max": round(max(deltas) * 1e3, 3) if deltas else None}
        print(json.dumps(row), flush=True); rows.append(row)
(ROOT / "results" / f"e30_classb_planner{SFX}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
