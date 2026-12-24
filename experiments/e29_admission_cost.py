"""E29: admission cost of graded rates (A7). The same sequence of 200 flow
requests (host pair, application rate, frame size, priority) is admitted on
12-switch rings with 10% deadline headroom. A flow with application rate a
reserves a / (1 - eta)^m_bar, with m_bar the largest number of regulators on
the paths a fallback may give it, so that its source can run at a. Reported:
admitted flows and admitted application rate, per eta."""
import json, random, statistics as st, sys
from pathlib import Path
import networkx as nx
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
from certnet.model import Flow
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
M, K = 1e6, 1e3
ETAS = (0.0, 2e-4, 1e-3, 1e-2)
RATES = [(1 * M, 10 * M), (20 * M, 60 * M), (100 * M, 250 * M)]
out = []
for rr in RATES:
  for seed in range(5):
      net0, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
      _configure(net0, ARCH)
      links = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
      pcs = [PathCache(G, e) for e in links]
      rng = random.Random(seed)
      hosts = sorted(net0.hosts)
      reqs = []
      for i in range(200):
          a, b = rng.sample(hosts, 2)
          path = nx.shortest_path(G, a, b)
          mbar = max([len(path) - 2] + [len(p) - 2 for pc in pcs for p in pc(a, b)])
          reqs.append((f"f{i}", path, rng.uniform(*rr), rng.uniform(512, 12 * K), rng.randint(1, 3), mbar))
      for eta in ETAS:
          net = net0.copy(); n_ok = 0; app = 0.0
          for name, path, a_rate, L, pr, mbar in reqs:
              f = Flow(name, "A", list(path), rate=a_rate / (1 - eta) ** mbar, burst=L, max_packet=L,
                       min_packet=min(L, 512.0), regulation="LRQ", priority=pr)
              trial = net.copy(); trial.add_flow(f)
              for g in trial.flows.values():
                  g.deadline = DL[g.priority] * 0.9
              if certify(trial).accepted:
                  net.add_flow(f); n_ok += 1; app += a_rate
          row = {"rate_range_mbps": [rr[0] / M, rr[1] / M], "seed": seed, "eta": eta, "admitted": n_ok, "app_rate_mbps": app / M}
          print(json.dumps(row), flush=True); out.append(row)
(ROOT / "results" / f"e29_admission_cost{SFX}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in out))
