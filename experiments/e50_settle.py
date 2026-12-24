"""E50 settle (copy of E34 with the 12-switch flow count as a parameter, default 60 as in E16): settling time after a recovery plan (A4 with the successive-plans
corollary): a later plan with separation Delta needs t1 - Delta - Q to be at
least T_inst + Delta'/2 after the last step of the earlier plan, with
Q = Dbar + max_h (Wbar_h + deltabar_h / eta) over the running maxima. With
T_inst = 0 and the later plan taken as the fallback of a second failure in the
repaired state, the time from the last step to the earliest covered failure is
Delta'/2 + Delta + Q - T_det - T_look. E16 networks and incidents."""
import copy, json, random, sys, statistics as st
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import wire_be
from certnet.engine import _joint_ok, greedy_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import snap_frames
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import ARCHS, configure, default_port, random_flows, ring
import argparse
ap = argparse.ArgumentParser(); ap.add_argument("--arch", default="cbs_ats", choices=ARCHS); ap.add_argument("--flows12", type=int, default=60); ap.add_argument("--sizes", default="8,12"); A = ap.parse_args()
SFX = "" if A.arch == "cbs_ats" else f"_{A.arch}"
TFA = A.arch in ("tas_sp", "tas_cbs")
CBS = A.arch in ("cbs_ats", "tas_cbs")
from certnet.transition import certified_separation, chain_settle, separation_time, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}


def _sep2(fn, p1, p2, eta, tfa):
    """Separation over two successive plans: one computation over the
    concatenated step-union sequence, so the bound of the shared state is one
    fixed point (with regulators: running maxima of the regulator state;
    without: plan bounds limited to neighbouring unions, radius 1)."""
    return fn(p1 + p2, eta)

ETA, TDET = 0.01, 1e-3
rows = []
skipped = 0
for n, nf, seed in [x for x in [(8, 60, s) for s in range(4)] + [(12, A.flows12, s) for s in range(2)] if str(x[0]) in A.sizes.split(",")]:
    port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
    net, G = ring(n, port_factory=port, chords=3, chord_seed=seed)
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
        if TFA and not _joint_ok(stt, rep):
            rep = stt.copy()
        readm = [k for k in fb.shed if k in rep.flows]
        raised = [(l, rep.ports[l].idle_slope["A"]) for l in rep.ports if rep.ports[l].idle_slope["A"] > stt.ports[l].idle_slope["A"] + 1e-6]
        if not CBS:      # strict priority: no slopes; any incident that sheds flows
            raised = []
            for l in rep.ports:
                rep.ports[l].idle_slope = dict(stt.ports[l].idle_slope)
        elif not readm or not raised:
            continue
        X = net.copy()
        Yfb = net.copy(); Yfb.flows = {k: copy.copy(f) for k, f in stt.flows.items()}
        Yrep = net.copy(); Yrep.flows = {k: copy.copy(f) for k, f in rep.flows.items()}
        for l, s in raised:
            Yrep.ports[l].idle_slope["A"] = s
        un1 = [X, Yfb, Yfb, Yrep] if raised else [X, Yfb, Yrep]
        if TFA and certified_separation(un1, ETA) is None:
            skipped += 1
            continue
        done += 1
        d1 = separation_time_decrease(un1, ETA)["Delta"]
        # second failure in the repaired state: worst over its fallback plans
        G2 = G.copy(); G2.remove_edge(*e)
        worst = None
        for e2 in [x for x in sorted(G2.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
            fb2 = compute_fallback(Yrep, G2, e2)
            Y2 = Yrep.copy(); Y2.flows = {}
            for k, p in fb2.paths.items():
                g = copy.copy(Yrep.flows[k]); g.path = list(p); Y2.flows[k] = g
            if not fb2.affected or not certify(Y2).accepted:
                continue
            un2 = [Yrep, Y2]
            cs = chain_settle(un1, un2, ETA, TDET)      # corollary "Successive plans"
            if cs is None:
                continue
            if worst is None or cs["settle"] > worst[0]:
                worst = (cs["settle"], cs["Delta2"], cs["Q"], cs["Delta2"] == cs["Delta2_raw"], cs["Delta2_raw"])
        if worst is None:
            continue
        r = {"arch": A.arch, "skipped_joint_inadmissible_so_far": skipped, "switches": n, "seed": seed, "edge": list(e), "Delta1_ms": d1 * 1e3, "Delta2_ms": worst[1] * 1e3,
             "Q_ms": worst[2] * 1e3, "settle_ms": worst[0] * 1e3, "chain_condition": worst[3],
             "Delta2_raw_ms": worst[4] * 1e3, "Delta_star_raised": worst[1] > worst[4] * (1 + 1e-12)}
        rows.append(r); print(json.dumps(r), flush=True)
with open(ROOT / "results" / f"e50cor_settle_f12-{A.flows12}_sizes{A.sizes.replace(',', '-')}{SFX}.jsonl", "w") as fh:
    for r in rows:
        fh.write(json.dumps(r) + "\n")
v = [r["settle_ms"] for r in rows]
print("incidents", len(rows), "settle median", st.median(v), "max", max(v), "chain ok", sum(r["chain_condition"] for r in rows))
