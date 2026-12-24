"""E39: on the 50-switch rings of E26, the number of switch-to-switch link failures
whose fallback sheds flows (E26 repairs the first 10 of them in sorted link order)."""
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
from certnet.topology import random_flows, ring
from certnet.fallback import compute_fallback

FLOWS = {0: 500, 1: 500}  # E26 was run with --flows 500
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
for seed in (0, 1):
    net, G = ring(50, hosts_per_switch=2, chords=50 // 3, chord_seed=seed)
    _configure(net, ARCH)
    random_flows(net, G, FLOWS[seed], random.Random(seed), class_deadlines=DL, headroom=0.1)
    if ARCH == "cbs_ats":
        assert len(net.flows) == {0: 287, 1: 276}[seed], len(net.flows)  # E26's admitted flow sets
    links = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
    shed = [len(compute_fallback(net, G, e).shed) for e in links]
    r = {"switches": 50, "seed": seed, "flows": len(net.flows), "links": len(links),
         "shedding": sum(1 for s in shed if s), "shed_max": max(shed)}
    print(json.dumps(r), flush=True)
    with open(ROOT / "results" / f"e39_shed_count{SFX}.jsonl", "a") as fh:
        fh.write(json.dumps(r) + "\n")
