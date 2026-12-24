"""E61: do plan bounds of a state come back to its own bounds? (successive
plans, TAS+SP / TAS+CBS, radius-1 plan bounds over the concatenated union
sequence, as e34). Scenarios as e34: per seed the first 3 shedding links whose
recovery plan [X, Yfb, Yrep] passes the plan check.
  noop_m: recovery followed by m steps that change nothing (unions Yrep);
          inflation of the last union over Yrep alone.
  cycle_c: c recover/restore cycles X,Yfb,Yrep,X,Yfb,Yrep,...,X;
          inflation of the last X over X alone.
Inflation: largest over flows of plan e2e bound / own e2e bound - 1."""
import copy, json, random, sys, argparse
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.engine import _joint_ok, greedy_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify, plan_certs
from certnet.scoped import PathCache
from certnet.topology import configure, default_port, random_flows, ring
from certnet.transition import certified_separation
ap = argparse.ArgumentParser(); ap.add_argument("--arch", default="tas_sp", choices=["tas_sp", "tas_cbs"]); A = ap.parse_args()
CBS = A.arch == "tas_cbs"; ETA = 0.01
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}

def infl(seq, idx):
    cs = plan_certs([u.copy() for u in seq], radius=1)
    if not all(c.accepted for c in cs):
        return None
    own = certify(seq[idx].copy()).flow_bounds
    pb = cs[idx].flow_bounds
    return max(pb[k] / own[k] - 1 for k in own if own.get(k))

out = open(ROOT / "results" / f"e61_ratchet_{A.arch}.jsonl", "w")
for n, nf, seed in [(8, 60, s) for s in range(4)] + [(12, 100, s) for s in range(2)]:
    net, G = ring(n, port_factory=lambda: default_port(cdt=(0.0, 0.0), be=wire_be()), chords=3, chord_seed=seed)
    configure(net, A.arch)
    random_flows(net, G, nf, random.Random(seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
    snap_frames(net)
    done = 0
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        if done >= 3:
            break
        fb = compute_fallback(net, G, e)
        if not fb.shed:
            continue
        stt = apply_failure(net, e); stt.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); stt.flows[k] = g
        cat = {k: net.flows[k] for k in fb.shed}
        rep = greedy_capped(stt, list(fb.shed), cat, PathCache(G, e), 4)
        if not _joint_ok(stt, rep):
            rep = stt.copy()
        if not CBS:
            for l in rep.ports:
                rep.ports[l].idle_slope = dict(stt.ports[l].idle_slope)
        X = net.copy()
        Yfb = net.copy(); Yfb.flows = {k: copy.copy(f) for k, f in stt.flows.items()}
        Yrep = net.copy(); Yrep.flows = {k: copy.copy(f) for k, f in rep.flows.items()}
        for l in rep.ports:
            Yrep.ports[l].idle_slope = dict(rep.ports[l].idle_slope)
        un1 = [X, Yfb, Yrep]
        if certified_separation(un1, ETA) is None:
            continue
        done += 1
        r = {"arch": A.arch, "switches": n, "seed": seed, "edge": list(e)}
        for m in range(0, 7):
            r[f"noop_{m}"] = infl(un1 + [Yrep] * m, 2 + m)
        for c in range(1, 5):
            seq = [X] + [Yfb, Yrep, X] * c
            r[f"cycle_{c}"] = infl(seq, len(seq) - 1)
        print(json.dumps(r), flush=True); out.write(json.dumps(r) + "\n")
out.close()
