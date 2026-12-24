"""E36: separation time of the probe of E10 (line of 4 switches, bursts of 20 frames,
three regimes): Delta with the memory term Lambda (Lemma W) and with the refined
term Lambda' (Lemma 'Shorter separation'), at eta = 1%, over the unions
[regime 1, regimes 1+2, regime 2, regimes 2+3, regime 3]."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.inet_export import wire_bits
from certnet.model import Flow, Network, Port
from certnet.transition import separation_time, separation_time_decrease
from certnet.topology import configure
import argparse
ap = argparse.ArgumentParser()
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
ARCH = ap.parse_args().arch

N, K, T, ETA = 4, 20, 100e-6, 0.01
C = 1e9; IDLE = 0.5 * C
gbits = wire_bits(1000); cbits = wire_bits(1472)
cir_g = gbits / T / ((1 - ETA) ** N if ARCH in ("cbs_ats", "tas_ats") else 1.0)   # graded rates only with regulators
r_c = 1e6
sw = [f"X{i}" for i in range(1, N + 1)]
nodes = ["G"] + sw + ["D"]


def model(regs):
    links = list(zip(nodes[:-1], nodes[1:]))
    for i in range(1, N):
        links += [(f"C{i}", f"X{i}"), (f"X{i+1}", f"D{i}")]
    ports = {l: Port(capacity=C, idle_slope={"A": IDLE}, be_max_packet=0.0) for l in links}
    hosts = ["G", "D"] + [f"C{i}" for i in range(1, N)] + [f"D{i}" for i in range(1, N)]
    n = Network(ports, {}, frozenset(hosts))
    configure(n, ARCH)
    n.flows["g"] = Flow("g", "A", nodes, cir_g, gbits, gbits, gbits, regulation="LB", deadline=1.0)
    for i in regs:
        n.flows[f"c{i}"] = Flow(f"c{i}", "A", [f"C{i}", f"X{i}", f"X{i+1}", f"D{i}"], r_c, K * cbits, cbits, cbits,
                                regulation="LB", deadline=1.0)
    return n


unions = [model([1]), model([1, 2]), model([2]), model([2, 3]), model([3])]
a = separation_time(unions, ETA)
b = separation_time_decrease(unions, ETA)
res = {"arch": ARCH, "Delta_Lambda_ms": a["Delta"] * 1e3, "Delta_refined_ms": b["Delta"] * 1e3, "D_us": a["D"] * 1e6}
print(json.dumps(res))
(ROOT / "results" / ("e36_probe_delta.json" if ARCH == "cbs_ats" else f"e36_probe_delta_{ARCH}.json")).write_text(json.dumps(res) + "\n")
