from certnet.transition import plan_frame_floor
from certnet.topology import ring


def test_prior_floor_is_kept():
    net, G = ring(4, hosts_per_switch=1)
    link = next(iter(net.ports))
    prior = {link: {"A": 12000.0, "B": 0.0}}
    floor = plan_frame_floor([net], prior)
    assert floor[link]["A"] == 12000.0      # earlier plan's larger frame survives
    assert plan_frame_floor([net])[link]["A"] == 0.0
