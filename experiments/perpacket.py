"""Per-packet check of Lemma 7 (regime separation): each packet sent at sigma
is compared with the end-to-end bound of its own union U(sigma), not with the
largest bound of its flow over the plan.

U(sigma) = Y0 for sigma < t_1 - Delta/2, U_1 for t_1 - Delta/2 <= sigma <
tau_1 + Delta/2, U_{k+1} for tau_k + Delta/2 <= sigma < tau_{k+1} + Delta/2,
and the final state from tau_n + Delta/2 on. In an mbb union a flow has two
versions; the sink does not tell them apart, so the larger of the two bounds
is used."""
from bisect import bisect_right


def union_flow_bounds(certs):
    """Per union (list of certs in time order): flow name -> end-to-end bound,
    the maximum over the versions of the flow in that union."""
    out = []
    for c in certs:
        b = {}
        for n, v in c.flow_bounds.items():
            k = n.split("#")[0].rstrip("'")
            b[k] = max(b.get(k, 0.0), v)
        out.append(b)
    return out


def per_packet(arr, bounds_seq, t_steps, t_inst, Delta, deadlines):
    """arr: flow -> [(arrival time, delay)]; bounds_seq: [Y0, U_1..U_n, final]
    flow bounds; t_steps: start times t_1..t_n. Returns the largest ratio of a
    packet's delay to the bound of its union, the number of packets over that
    bound, the largest ratio to the deadline, and the packet count."""
    n = len(t_steps)
    assert len(bounds_seq) == n + 2, (len(bounds_seq), n)
    edges = [t_steps[0] - Delta / 2] + [t + t_inst + Delta / 2 for t in t_steps]
    worst, over, worst_dl, cnt, missing = 0.0, 0, 0.0, 0, 0
    for k, pts in arr.items():
        if k not in deadlines:
            continue
        for t, d in pts:
            s = t - d
            idx = bisect_right(edges, s)           # 0: Y0, 1..n: U_idx, n+1: final
            b = bounds_seq[idx].get(k)
            if b is None:
                missing += 1                       # flow not in its union: would contradict Lemma 7
                continue
            cnt += 1
            worst = max(worst, d / b)
            over += d > b * (1 + 1e-9)
            worst_dl = max(worst_dl, d / deadlines[k])
    return {"pp_max_over_union_bound": worst, "pp_over_union_bound": over,
            "pp_max_over_deadline": worst_dl, "pp_packets": cnt, "pp_flow_not_in_union": missing}
