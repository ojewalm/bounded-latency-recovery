"""Worked example after Lemma 5 (Regime separation): line S1-S2-S3 (switches A, B, S
below), cross flow x (1 Mb/s, burst of K frames) on S1-S2, z at rz of the link
rate on S1-S2-S3, v at rv of the link rate on S2-S3; the plan stops x, then starts v.
Usage: python3 experiments/ex_lemma5.py [arch K rz rv], default tas_sp 10 0.45 0.1.
Prints D, Gamma, Delta and the bounds of v quoted in the paper."""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
import networkx as nx
from e1_bound_vs_inet import wire_be
from certnet.inet_export import snap_frames
from certnet.model import Flow, Network
from certnet.nc_tsn import certify, plan_certs
from certnet.topology import configure, default_port
from certnet.transition import separation_time
a = sys.argv[1:] or ["tas_sp", "10", "0.45", "0.1"]
arch = a[0]; K = int(a[1]); rz = float(a[2]); rv = float(a[3])
G = nx.Graph()
att = {"C": "A", "DC": "B", "Z": "A", "DZ": "S", "V": "B", "DV": "S"}
G.add_edge("A", "B"); G.add_edge("B", "S")
for h, s_ in att.items(): G.add_edge(h, s_)
ports = {}
for u, v in G.edges():
    ports[(u, v)] = default_port(cdt=(0.0, 0.0), be=wire_be()); ports[(v, u)] = default_port(cdt=(0.0, 0.0), be=wire_be())
L = 12000.0
def model(names):
    n = Network(dict(ports), hosts=frozenset(att)); configure(n, arch)
    c = next(iter(n.ports.values())).capacity
    fl = {"x": Flow("x", "A", ["C", "A", "B", "DC"], 1e6, K * L, L, L, regulation="LB", deadline=1.0),
          "z": Flow("z", "A", ["Z", "A", "B", "S", "DZ"], rz * c, L, L, L, regulation="LB", deadline=1.0),
          "v": Flow("v", "A", ["V", "B", "S", "DV"], rv * c, L, L, L, regulation="LB", deadline=1.0)}
    for k in names: n.flows[k] = fl[k]
    snap_frames(n); return n
Y0 = model(["x", "z"]); Y2 = model(["z", "v"])
seq = [Y0, Y0, Y2, Y2]
cs = [certify(u.copy()) for u in seq]; pc = plan_certs([u.copy() for u in seq], radius=1)
assert all(c.accepted for c in cs) and all(c.accepted for c in pc)
st = separation_time([u.copy() for u in seq], 0.0)
out = {"D_ms": st["D"]*1e3, "W_max_ms": st["W_max"]*1e3, "Gamma_ms": st["L"]*1e3, "Delta_ms": st["Delta"]*1e3,
       "drain_ms": max(max(c.flow_bounds.values()) for c in cs)*1e3,
       "v_cfg_us": cs[2].flow_bounds["v"]*1e6, "v_plan_us": max(c.flow_bounds.get("v",0) for c in pc)*1e6,
       "z_Y0_us": cs[0].flow_bounds["z"]*1e6, "x_Y0_us": cs[0].flow_bounds["x"]*1e6, "z_plan_us": max(c.flow_bounds.get("z",0) for c in pc)*1e6}
out["v_U3_us"]=pc[3].flow_bounds["v"]*1e6; out["v_U2_us"]=pc[2].flow_bounds["v"]*1e6
print(json.dumps({k:(round(v,2) if isinstance(v,float) else v) for k,v in out.items()}))
