"""Reproduce the numerical case study of Mohammadpour et al., ITC 2018,
Section V (arXiv:1804.10608): line rate 100 Mb/s, I^A = 50 Mb/s,
S^A = -50 Mb/s, CDT LB (20 Mb/s, 4 Kb), BE max packet 2 Kb, class A flows
LRQ-regulated at 20 Mb/s, f1 with 1 Kb packets, others 2 Kb, T^var = T^proc = 0.

Paper values: S(f1,H1,1,A) = 140 us, H(f1,H1,1,2,A) = 130 us,
IR backlog = 11.4 Kb, CBFS backlog at H1 = 6.2 Kb, C = 140 us per hop pair,
end-to-end bound for f1 over (H1,1),(1,2),(2,3),(3,4),(4,H4) = 700 us.
"""
import pytest

from certnet.model import Flow, Network, Port
from certnet.nc_tsn import (class_max_packet, C_bound, H_bound, S_bound, certify, ir_backlog,
                            service_curve)

K = 1e3
M = 1e6
US = 1e-6


def port():
    return Port(capacity=100 * M, idle_slope={"A": 50 * M}, cdt_rate=20 * M,
                cdt_burst=4 * K, be_max_packet=2 * K)


def lrq(name, path, L):
    return Flow(name, "A", path, rate=20 * M, burst=L, max_packet=L, min_packet=L, regulation="LRQ")


def build():
    """f1 travels H1-1-2-3-4-H4. Each link of f1's path carries exactly one
    other 2 Kb class-A flow that shares only that link with f1 (the paper's
    tightness construction, Section V-E), so every hop sees b_tot = 3 Kb."""
    nodes = ["H1", "1", "2", "3", "4", "H4"]
    ports = {(a, b): port() for a, b in zip(nodes[:-1], nodes[1:])}
    net = Network(ports, strict_stability=False)   # the case study has r = R
    for idx, (a, b) in enumerate(zip(nodes[:-1], nodes[1:])):
        path = ([] if a == "H1" else [f"Hs{idx}"]) + [a, b] + ([] if b == "H4" else [f"Hd{idx}"])
        for x, y in zip(path[:-1], path[1:]):
            ports.setdefault((x, y), port())
    net.add_flow(lrq("f1", nodes, 1 * K))
    for idx, (a, b) in enumerate(zip(nodes[:-1], nodes[1:])):
        path = ([] if a == "H1" else [f"Hs{idx}"]) + [a, b] + ([] if b == "H4" else [f"Hd{idx}"])
        net.add_flow(lrq(f"c{idx}", path, 2 * K))
    return net


def test_service_curve_class_A():
    net = build()
    R, T = service_curve(net, ("H1", "1"), "A")
    assert R == pytest.approx(40 * M)
    assert T == pytest.approx(80 * US)


def test_S_bound_140us():
    net = build()
    assert S_bound(net, net.flows["f1"], ("H1", "1")) == pytest.approx(140 * US)


def test_C_bound_140us_first_pair():
    net = build()
    assert C_bound(net, "H1", "1", "2", "A") == pytest.approx(140 * US)


def test_H_bound_130us():
    net = build()
    assert H_bound(net, net.flows["f1"], "H1", "1", "2") == pytest.approx(130 * US)


def test_backlogs():
    net = build()
    cert = certify(net)
    # Eq. 12 gives 6.2 Kb; the admission test adds one largest class frame held during its transmission
    assert cert.backlogs[(("H1", "1"), "A")] == pytest.approx(6.2 * K + class_max_packet(net, ("H1", "1"), "A"))


def test_ir_backlog_11_4Kb():
    """Fig. 5 setting: f1 and f2 leave H1 together and both enter the
    interleaved regulator of switch 1 for link (1,2) (b_w = 0)."""
    ports = {("H1", "1"): port(), ("1", "2"): port()}
    net = Network(ports, strict_stability=False)   # the case study has r = R
    net.add_flow(lrq("f1", ["H1", "1", "2"], 1 * K))
    net.add_flow(lrq("f2", ["H1", "1", "2"], 2 * K))
    assert H_bound(net, net.flows["f1"], "H1", "1", "2") == pytest.approx(130 * US)
    assert ir_backlog(net, "H1", "1", "2", "A") == pytest.approx(11.4 * K)


def test_end_to_end_700us():
    net = build()
    cert = certify(net)
    assert cert.flow_bounds["f1"] == pytest.approx(700 * US)


def test_deadline_counterexample():
    net = build()
    net.flows["f1"].deadline = 600 * US
    cert = certify(net)
    assert not cert.accepted
    v = [v for v in cert.violations if v.kind == "deadline"][0]
    assert v.subject == "f1"
    assert v.excess == pytest.approx(100 * US)
    assert "dominant hop" in v.explain()


def test_stability_violation():
    net = build()
    for n in range(3):  # 3 more 20 Mb/s flows on (H1,1): 100 Mb/s > R = 40 Mb/s
        net.add_flow(lrq(f"h{n}", ["H1", "1", "2"], 2 * K))
    cert = certify(net)
    assert any(v.kind == "stability" for v in cert.violations)
    assert cert.flow_bounds["f1"] == float("inf")
