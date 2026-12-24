"""E37: increase of end-to-end bounds when IRs are grouped as in 802.1Q-2022
(one group per reception port and class, "port") instead of per input port,
output port and class ("ijk"), on the flow sets of E1 (admitted with "ijk")."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import build
from certnet.nc_tsn import certify
ARCH = "tas_ats" if "--arch" in sys.argv and sys.argv[sys.argv.index("--arch") + 1] == "tas_ats" else "cbs_ats"
SFX = "" if ARCH == "cbs_ats" else f"_{ARCH}"

CFG = [("ring", 8, 60, s, 1, 0) for s in range(5)] + [("ring", 20, 200, s, 2, 6) for s in range(2)] + \
      [("zonal", 6, 60, s, 4, 0) for s in range(3)]
rows = []
for topo, n, nf, seed, hosts, chords in CFG:
    if ARCH == "cbs_ats":
        net, G, c1 = build(n, nf, seed, 100e6, hosts=hosts, chords=chords, topo=topo)
        p = net.copy(); p.ir_grouping = "port"
        c2 = certify(p)
    else:
        # TAS+ATS: flows admitted with the standard grouping ("port"); compare
        # with one group per input port, output port and class ("ijk")
        net, G, c2 = build(n, nf, seed, 100e6, hosts=hosts, chords=chords, topo=topo, arch=ARCH)
        q = net.copy(); q.ir_grouping = "ijk"
        c1 = certify(q)
    inc = max(c2.flow_bounds[k] / c1.flow_bounds[k] for k in c1.flow_bounds)
    r = {"topo": topo, "switches": n, "flows": nf, "seed": seed, "max_increase": inc, "port_certifies": c2.accepted}
    rows.append(r); print(json.dumps(r), flush=True)
with open(ROOT / "results" / f"e37_grouping_increase{SFX}.jsonl", "w") as fh:
    for r in rows:
        fh.write(json.dumps(r) + "\n")
print("max increase", max(r["max_increase"] for r in rows), "certify", sum(r["port_certifies"] for r in rows), "of", len(rows))
