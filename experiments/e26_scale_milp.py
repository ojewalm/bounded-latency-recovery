"""E26: on the meshed rings of E23 (headroom 0.1), (1) the fallback table for
every switch-to-switch link failure computed with 1, 2 and 4 worker processes,
and (2) greedy capped repair and the MILP repair (K = 4) with time limits of
1, 5, 30 and 300 s on every failure that sheds flows (at most --repairs)."""
import argparse, copy, json, multiprocessing as mp, random, sys, time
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
from certnet.engine import greedy_capped, readmitted_value
from certnet.exact import _build
from certnet.fallback import apply_failure, compute_fallback
from certnet.milp import repair_milp
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
NET = G = None


def _fb(e):
    t = time.perf_counter(); fb = compute_fallback(NET, G, e)
    return e, time.perf_counter() - t, sorted(fb.shed)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--switches", type=int, required=True)
    ap.add_argument("--flows", type=int, required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--repairs", type=int, default=10)
    ap.add_argument("--out", default=str(ROOT / "results" / f"e26_scale_milp{SFX}.jsonl"))
    a = ap.parse_args()
    NET, G = ring(a.switches, hosts_per_switch=2, chords=a.switches // 3, chord_seed=a.seed)
    _configure(NET, ARCH)
    random_flows(NET, G, a.flows, random.Random(a.seed), class_deadlines=DL, headroom=0.1)
    links = [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]
    base = {"switches": a.switches, "seed": a.seed, "flows": len(NET.flows), "links": len(links)}
    ctx = mp.get_context("fork")
    table, shed_of = {}, {}
    for w in (1, 2, 4):
        t = time.perf_counter()
        with ctx.Pool(w) as pool:
            res = pool.map(_fb, links, chunksize=1)
        table[w] = time.perf_counter() - t
        shed_of = {e: s for e, _, s in res}
    row = dict(base, kind="table", table_s={str(k): round(v, 2) for k, v in table.items()})
    print(json.dumps(row), flush=True)
    with open(a.out, "a") as fh:
        fh.write(json.dumps(row) + "\n")
    n = 0
    for e in links:
        if not shed_of[e] or n >= a.repairs:
            continue
        n += 1
        fb = compute_fallback(NET, G, e)
        st = apply_failure(NET, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(NET.flows[k]); g.path = list(p); st.flows[k] = g
        cat = {k: NET.flows[k] for k in fb.shed}
        pc = PathCache(G, e)
        t = time.perf_counter(); gr = greedy_capped(st, list(fb.shed), cat, pc, 4); gs = time.perf_counter() - t
        row = dict(base, kind="repair", edge=e, shed=len(fb.shed), greedy=readmitted_value(gr, list(fb.shed), cat), greedy_s=round(gs, 2))
        for lim in ((1, 5, 30, 300) if ARCH in ("cbs_ats", "tas_ats") else ()):   # the MILP needs regulators
            r = repair_milp(st, list(fb.shed), cat, pc, max_raised=4, time_limit_s=lim)
            ok = certify(_build(st, cat, pc, r["assign"], r["raised"])).accepted
            row[f"milp_{lim}"] = {"status": r["status"], "value": r["value"], "certified": ok,
                                  "solve_s": round(r["solve_s"], 2), "build_s": round(r["build_s"], 2)}
            if r["status"] == "Optimal":
                break
        print(json.dumps(row), flush=True)
        with open(a.out, "a") as fh:
            fh.write(json.dumps(row) + "\n")
