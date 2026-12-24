"""E22 count: on how many link failures does the one-step recovery union
(pre-failure state X plus the new version of every re-placed flow) certify?
Every switch-to-switch link failure whose fallback re-places at least one flow
counts as an incident. Networks as in E16 (no headroom) and E22 (10% headroom)."""
import copy, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.fallback import compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify
from certnet.topology import ARCHS, configure, default_port, random_flows, ring
from certnet.transition import certified_separation
import argparse
ap = argparse.ArgumentParser(); ap.add_argument("--arch", default="cbs_ats", choices=ARCHS); ap.add_argument("--out", default=None)
ap.add_argument("--flows12", type=int, default=100, help="requested flows on 12-switch rings (E16 uses 60)")
ap.add_argument("--hr12seeds", type=int, default=1, help="12-switch seeds with 10%% headroom"); A = ap.parse_args()
SFX = "" if A.arch == "cbs_ats" else f"_{A.arch}"
TFA = A.arch in ("tas_sp", "tas_cbs")

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
CFG = [(0.0, 8, 60, s) for s in range(4)] + [(0.0, 12, A.flows12, s) for s in range(2)] + \
      [(0.1, 8, 60, s) for s in range(4)] + [(0.1, 12, A.flows12, s) for s in range(A.hr12seeds)]
OUTP = A.out or (ROOT / "results" / f"e22_count{SFX}.jsonl")
out = open(OUTP, "w")
for hr, n, nf, seed in CFG:
    port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
    net, G = ring(n, port_factory=port, chords=3, chord_seed=seed)
    configure(net, A.arch)
    random_flows(net, G, nf, random.Random(seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=hr)
    snap_frames(net)
    assert certify(net).accepted
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        replaced = [k for k in fb.affected if k not in fb.shed]
        if not replaced:
            continue
        U0 = net.copy()
        for k in replaced:
            g = copy.copy(net.flows[k]); g.path = list(fb.paths[k]); g.name = k + "'"; U0.flows[g.name] = g
        r = {"headroom": hr, "switches": n, "flows": nf, "seed": seed, "edge": list(e),
             "replaced": len(replaced), "union_certifies": certify(U0).accepted}
        if TFA:   # joint fixed point over the one-step plan [U0, Y]
            Y = net.copy(); Y.flows = {}
            for k, p in fb.paths.items():
                g = copy.copy(net.flows[k]); g.path = list(p); Y.flows[k] = g
            r["union_certifies"] = r["union_certifies"] and certified_separation([U0, Y], 0.01) is not None
        out.write(json.dumps(r) + "\n"); out.flush()
out.close()
import collections
c = collections.Counter()
for l in open(OUTP):
    r = json.loads(l); c[(r["headroom"], "n")] += 1; c[(r["headroom"], "ok")] += r["union_certifies"]
print(dict(c))
