"""E65: fallback-table computation time on the networks of the INET recovery runs
(E16/E54 setup: rings with 3 chords, 60 requested flows, frames 1000-12000 bits,
no headroom). Times compute_fallback for every switch-to-switch link (the full
table, not an estimate). One core, Python."""
import argparse, json, random, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be  # noqa: E402
from certnet.fallback import compute_fallback  # noqa: E402
from certnet.inet_export import snap_frames  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.topology import configure, default_port, random_flows, ring  # noqa: E402
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True); ap.add_argument("--switches", type=int, required=True)
ap.add_argument("--seed", type=int, default=0); ap.add_argument("--flows", type=int, default=60)
a = ap.parse_args()
port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(a.switches, port_factory=port, chords=3, chord_seed=a.seed)
configure(net, a.arch)
if a.arch == "tas_ats":
    net.ir_grouping = "port"
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
snap_frames(net); assert certify(net).accepted
links = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
ts = []
for e in links:
    t = time.perf_counter(); compute_fallback(net, G, e); ts.append(time.perf_counter() - t)
row = {"arch": a.arch, "switches": a.switches, "seed": a.seed, "flows": len(net.flows), "entries": len(links),
       "table_s": sum(ts), "entry_max_s": max(ts), "entry_median_s": sorted(ts)[len(ts) // 2]}
print(json.dumps(row), flush=True)
with open(ROOT / "results" / "e65_table_time.jsonl", "a") as fh:
    fh.write(json.dumps(row) + "\n")
