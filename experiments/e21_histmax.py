"""E21: the historical-maximum alternative to graded rates.

With no slack, the forgetting lemma (eta = 0) and CBS locality still give a
sound per-hop bound: the largest per-hop bound C_h over every union since the
regulator state was created. Summed along the path this certifies a plan with
no rate cost and steps only 2(D + W) apart, but the bounds never come down;
resetting them needs every flow of an affected regulator (all flows of an IR)
re-versioned once old packets have drained, each re-versioning being an mbb
step whose union must certify.

On the restore plans of E9/E9b (12-switch rings, 80 flows, admission with
headroom h to the class deadlines), for h = 0.1 and h = 0: does the
historical-max certificate meet every deadline at every step; by how much does
it exceed the bounds of the final state; how many flows need re-versioning to
reset it, and do those mbb unions certify.
"""
import json, random, statistics as st, sys
from pathlib import Path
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
from certnet.fallback import compute_fallback  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.topology import random_flows, ring  # noqa: E402
from certnet.transition import _busy_periods, _version_union, plan_mixed, plan_unions, separation_time_decrease  # noqa: E402

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}


def hop_map(cert, u):
    """flow -> list of (key, value, is_regulated_hop)."""
    out = {}
    for f, terms in cert.hop_terms.items():
        cls = u.flows[f].cls
        out[f] = [((t.hop, t.link, cls), t.value, t.hop.startswith("C(")) for t in terms]
    return out


def analyse(base, cur, tgt, steps, hist=()):
    unions = plan_unions(base, cur, tgt, steps)
    certs = [certify(u) for u in unions]
    run = {}            # running max of C_h per regulated hop, from the history (pre-failure state)
    for h in hist:
        for f, terms in hop_map(certify(h), h).items():
            for key, v, reg in terms:
                if reg:
                    run[key] = max(run.get(key, 0.0), v)
    ok = True
    worst = 0.0         # largest hist-max bound over deadline
    W = {}
    D = 0.0
    for u, c in zip(unions, certs):
        hm = hop_map(c, u)
        for f, terms in hm.items():
            for key, v, reg in terms:
                if reg:
                    run[key] = max(run.get(key, 0.0), v)
        for f, terms in hm.items():
            b = sum(run[key] if reg else v for key, v, reg in terms)
            d = u.flows[f].deadline
            worst = max(worst, b / d)
            ok &= b <= d * (1 + 1e-9)
            D = max(D, b)
        _busy_periods(u, W)
    # final state: inflation and the regulators whose running max exceeds the final bound
    fin, cf = unions[-1], certs[-1]
    hm = hop_map(cf, fin)
    stale = {key for terms in hm.values() for key, v, reg in terms if reg and run[key] > v * (1 + 1e-9)}
    infl = [sum(run[key] if reg else v for key, v, reg in terms) / cf.flow_bounds[f] for f, terms in hm.items()]
    # an IR is the regulator (C-hop) shared by every flow of that input port and class: re-version all of them
    rever = {f for f, terms in hm.items() if any(key in stale for key, _, reg in terms if reg)}
    mbb_ok = sum(certify(_version_union(fin.copy(), {k: list(fin.flows[k].path) for k in fin.flows},
                                         {k: list(fin.flows[k].path) for k in fin.flows}, [f])).accepted for f in rever)
    return {"steps": len(steps), "flows": len(fin.flows), "histmax_certifies": ok, "histmax_over_deadline": worst,
            "inflation_median": st.median(infl), "inflation_max": max(infl), "stale_regulators": len(stale),
            "reversion_flows": len(rever), "reversion_mbb_certify": mbb_ok,
            "Delta_histmax_ms": 2 * (D + max(W.values())) * 1e3,
            "Delta_eta1pct_ms": separation_time_decrease(unions, 0.01)["Delta"] * 1e3}


rows = []
for headroom in (0.1, 0.0):
    for seed in range(5):
        net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
        _configure(net, ARCH)
        random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=headroom)
        for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            fb = compute_fallback(net, G, e)
            kept = [k for k in net.flows if k not in fb.shed]
            cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
            if not any(cur[k] != tgt[k] for k in kept):
                continue
            base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
            steps, intr, _ = plan_mixed(base, cur, tgt)
            if steps is None:
                continue
            r = {"headroom": headroom, "seed": seed, "edge": list(e), **analyse(base, cur, tgt, steps, hist=[net])}
            rows.append(r)
            print(json.dumps(r), flush=True)
(ROOT / "results" / f"e21_histmax{SFX}.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n")
for h in (0.1, 0.0):
    v = [r for r in rows if r["headroom"] == h]
    print(f"headroom {h}: plans {len(v)}, histmax certifies {sum(r['histmax_certifies'] for r in v)}, "
          f"inflation median {st.median(r['inflation_median'] for r in v):.3f} max {max(r['inflation_max'] for r in v):.3f}, "
          f"plans with stale regulators {sum(r['stale_regulators'] > 0 for r in v)}, "
          f"re-version flows median {st.median(r['reversion_flows'] for r in v)}, "
          f"mbb certify {sum(r['reversion_mbb_certify'] for r in v)}/{sum(r['reversion_flows'] for r in v)}, "
          f"Delta histmax median {st.median(r['Delta_histmax_ms'] for r in v):.2f} ms vs eta=1% {st.median(r['Delta_eta1pct_ms'] for r in v):.2f} ms")
