"""Hand-checked values of the admission tests without regulators."""
import math

from certnet.model import Flow, Network, Port
from certnet.nc_tsn import certify, plan_certs
from certnet.transition import separation_time

C = 1e9


def line(arch, n=3):
    nodes = ["h0"] + [f"s{i}" for i in range(n)] + ["h1"]
    ports = {}
    for a, b in zip(nodes[:-1], nodes[1:]):
        ports[(a, b)] = Port(capacity=C, idle_slope={"A": 0.5 * C, "B": 0.25 * C},
                             cdt_rate=20e6, cdt_burst=4000, be_max_packet=12000)
    net = Network(ports=ports, hosts=frozenset({"h0", "h1"}), arch=arch)
    return net, nodes


def test_sp_single_flow_hand():
    net, nodes = line("tas_sp")
    f = Flow("f", "A", nodes, rate=10e6, burst=12000, max_packet=12000, min_packet=512)
    net.add_flow(f)
    cert = certify(net)
    assert cert.accepted
    R, T = C - 20e6, (12000 + 4000) / (C - 20e6)
    d, b, tot = [], 12000.0, 0.0
    for _ in range(len(nodes) - 1):
        h = T + b / R
        d.append(h); tot += h; b += 10e6 * h
    assert math.isclose(cert.flow_bounds["f"], tot, rel_tol=1e-6)


def test_sp_class_b_sees_class_a_burst():
    net, nodes = line("tas_sp", 1)
    net.add_flow(Flow("a", "A", nodes, 50e6, 12000, 12000, 512))
    net.add_flow(Flow("b", "B", nodes, 10e6, 12000, 12000, 512))
    cert = certify(net)
    Rb = C - 20e6 - 50e6
    first = (12000 + 4000 + 12000) / Rb + 12000 / Rb
    assert math.isclose(cert.hop_terms["b"][0].value, first, rel_tol=1e-6)


def test_cbs_without_regulators_grows_burst():
    net, nodes = line("tas_cbs")
    f = Flow("f", "A", nodes, 10e6, 12000, 12000, 512)
    net.add_flow(f)
    cert = certify(net)
    assert cert.accepted
    assert cert.jitter[("f", (nodes[2], nodes[3]))] > 0


def test_no_memory_term_without_regulators():
    for a in ("tas_sp", "tas_cbs"):
        net, nodes = line(a)
        net.add_flow(Flow("f", "A", nodes, 10e6, 12000, 12000, 512))
        s = separation_time([net, net], 0.01)
        assert s["Lambda_max"] == 0.0 and math.isfinite(s["Delta"])


def test_plan_certs_uses_largest_upstream_delay():
    net, nodes = line("tas_sp")
    net.add_flow(Flow("f", "A", nodes, 10e6, 12000, 12000, 512))
    heavy = net.copy()
    heavy.add_flow(Flow("g", "A", nodes[:3], 200e6, 48000, 12000, 512))
    c_alone = certify(net).flow_bounds["f"]
    c_plan = plan_certs([heavy, net])[1].flow_bounds["f"]
    assert c_plan > c_alone
