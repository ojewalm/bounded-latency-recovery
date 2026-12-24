from certnet.spring import SpringParams, run_spring, run_spring_k


def test_spring_ir_grows_versioned_bounded():
    p = SpringParams(200e-6, 100e-6, 20e-6)
    ir = run_spring(p, 200, mode="ir")["per_period_max_total"]
    # growth of d - 3 eps per period, as in [36, App. B-A]
    assert abs((ir[199] - ir[99]) / 100 - (p.d - 3 * p.eps)) < 1e-9
    for mode in ("pfr", "ir_versioned"):
        assert run_spring(p, 200, mode=mode)["max_delay_total"] <= p.d + 1e-12
    assert run_spring(p, 200, mode="ir", upstream="fifo")["max_delay_total"] <= p.d + 1e-12
    assert run_spring_k(p, 1) > p.d and run_spring_k(p, 1, versioned=True) <= p.d + 1e-12
