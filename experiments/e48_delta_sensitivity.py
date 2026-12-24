"""E48b: analysis only. Separation time Delta and settling term Q of the probe
line of E10/E10b/E36 versus path length and eta.

Line G - X1 - ... - XN - D; cross flow c_i (burst of k frames) on Xi -> X(i+1).
Plan unions as in E10b/E36: [R1, R1+R2, R2, ..., R(N-2)+R(N-1), R(N-1)],
regime Ri = {g, c_i}. For N = 4 this is exactly E36.
Delta with Lambda_h = dhat_h / eta (transition.separation_time) and with
Lambda'_h (transition.separation_time_decrease). Q = Dbar + max_h (Wbar_h +
Lambdabar_h), with the H0 bounds taken as the bounds of the initial state R1
alone (a first plan from a settled network), Lambdabar_h = dhat_h(R1) / eta in
TAS+ATS and 0 otherwise. Reservation overhead of A7: (1 - eta)^-mbar - 1 with
mbar = N (exact) and mbar * eta (first order)."""
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.inet_export import wire_bits
from certnet.model import Flow, Network, Port
from certnet.nc_tsn import certify
from certnet.transition import separation_time, separation_time_decrease
from certnet.topology import configure

ap = argparse.ArgumentParser()
ap.add_argument("--Ns", default="4,6,8,10,12,16")
ap.add_argument("--etas", default="0.001,0.005,0.01,0.02,0.05")
ap.add_argument("--archs", default="tas_ats,tas_sp,tas_cbs")
ap.add_argument("--out", default=str(ROOT / "results" / "e48_delta_sensitivity.jsonl"))
a = ap.parse_args()
K, T = 20, 100e-6
C = 1e9; IDLE = 0.5 * C
gbits = wire_bits(1000); cbits = wire_bits(1472)
r_c = 1e6


def model(arch, N, eta, regs):
    sw = [f"X{i}" for i in range(1, N + 1)]
    nodes = ["G"] + sw + ["D"]
    links = list(zip(nodes[:-1], nodes[1:]))
    for i in range(1, N):
        links += [(f"C{i}", f"X{i}"), (f"X{i+1}", f"D{i}")]
    ports = {l: Port(capacity=C, idle_slope={"A": IDLE}, be_max_packet=0.0) for l in links}
    hosts = ["G", "D"] + [f"C{i}" for i in range(1, N)] + [f"D{i}" for i in range(1, N)]
    n = Network(ports, {}, frozenset(hosts))
    configure(n, arch)
    cir_g = gbits / T / ((1 - eta) ** N if arch == "tas_ats" else 1.0)
    n.flows["g"] = Flow("g", "A", nodes, cir_g, gbits, gbits, gbits, regulation="LB", deadline=1.0)
    for i in regs:
        n.flows[f"c{i}"] = Flow(f"c{i}", "A", [f"C{i}", f"X{i}", f"X{i+1}", f"D{i}"], r_c, K * cbits, cbits, cbits,
                                regulation="LB", deadline=1.0)
    return n


fh = open(a.out, "a")
for arch in a.archs.split(","):
    etas = [float(e) for e in a.etas.split(",")] if arch == "tas_ats" else [0.0]
    for N in [int(x) for x in a.Ns.split(",")]:
        for eta in etas:
            R = N - 1
            us = [model(arch, N, eta, [1])]
            for i in range(1, R):
                us += [model(arch, N, eta, [i, i + 1]), model(arch, N, eta, [i + 1])]
            res = {"arch": arch, "N": N, "eta": eta, "n_unions": len(us)}
            try:
                s = separation_time([u.copy() for u in us], eta if eta > 0 else 1.0)
                d = separation_time_decrease([u.copy() for u in us], eta if eta > 0 else 1.0)
                q = separation_time([us[0].copy()], eta if eta > 0 else 1.0)   # H0 bounds of R1 alone
                drain = max(max(certify(u.copy()).flow_bounds.values()) for u in us)
                res.update({"D_us": s["D"] * 1e6, "W_max_us": s["W_max"] * 1e6, "dhat_max_us": s["dhat_max"] * 1e6,
                            "Lambda_max_ms": s["Lambda_max"] * 1e3, "Lambdap_max_ms": d["Lambda_max"] * 1e3,
                            "Delta_ms": s["Delta"] * 1e3, "Delta_refined_ms": d["Delta"] * 1e3,
                            "Q_ms": (q["D"] + q["L"]) * 1e3, "drain_ms": drain * 1e3,
                            "overhead_exact": (1 - eta) ** -N - 1 if arch == "tas_ats" else 0.0,
                            "overhead_mbar_eta": N * eta if arch == "tas_ats" else 0.0})
            except (ValueError, AssertionError) as e:
                res["error"] = repr(e)
            print(json.dumps(res), flush=True)
            fh.write(json.dumps(res) + "\n")
