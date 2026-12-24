"""E42: second link failure before the fallback table is recomputed (emergency protection), in INET.

First failure of a switch-to-switch link e1 at t_fail1 = t0 - T_det, then the
recovery plan of E16 (stop affected, start re-placed, raise slopes, start
re-admitted), Delta apart, graded regulator rates (bounded-latency arm). The
post-recovery state is X. After the settle wait of E16 --chain
(Delta/2 + Delta_2 + Q after the last step), a second switch-to-switch link e2
used by flows of X fails at t_fail2:
  emergency step at t1 = t_fail2 + T_det: stop the flows of X that use e2
                                          (one step, union X)
  resume step at t1 + max(R, Delta_r):    start the re-placed flows of the
                                          fallback of X for e2 (compute_fallback
                                          on X), union Y2; Delta_r from
                                          certified_separation([X, Y2])
R stands in for the recomputation delay. A flow that the second fallback
re-places gets a new stream (name + "r", initially stopped), since a flow
moved by the first plan already uses both versions of export_transition.
The second cut is added to the exported scenario. Measured from the sink
vectors and from the ingress filter of the first switch of each flow:
unaffected flows over their bound in X from t_fail2 to the resume step,
every flow over its largest bound over [X, Y2] after the resume step, every
flow over its largest bound over all unions of the run, deadline misses,
frames of stopped flows entering the network after t1 + T_inst plus the
source-port bound, and frames lost after the second failure."""
import argparse, copy, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from certnet.engine import _joint_ok, greedy_capped
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import _ifaces, snap_frames
from certnet.inet_transition import export_transition
from certnet.nc_tsn import certify, plan_certs
from certnet.scoped import PathCache
from certnet.topology import ARCHS, configure, default_port, random_flows, ring
from certnet.transition import certified_separation, separation_time, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}


def _sep2(fn, p1, p2, eta, tfa):
    """Separation over two successive plans: one computation over the
    concatenated step-union sequence, so the bound of the shared state is one
    fixed point (with regulators: running maxima of the regulator state;
    without: plan bounds limited to neighbouring unions, radius 1)."""
    return fn(p1 + p2, eta)

ap = argparse.ArgumentParser()
ap.add_argument("--switches", type=int, default=8)
ap.add_argument("--flows", type=int, default=60)
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--incidents", type=int, default=3, help="first-failure incidents per seed, selected as in E16")
ap.add_argument("--k", type=int, default=4)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--regulator", default="per-flow", choices=["per-flow", "interleaved"])
ap.add_argument("--sync", action="store_true")
ap.add_argument("--be-rate", type=float, default=100e6)
ap.add_argument("--tdet", type=float, default=1e-3, help="T_det (s)")
ap.add_argument("--tinst", type=float, default=0.0, help="T_inst (s), as E31")
ap.add_argument("--recompute", type=float, default=0.08, help="R: recomputation delay before the resume step (s)")
ap.add_argument("--reuse", action="store_true")
ap.add_argument("--wdroot", default="e42")
ap.add_argument("--out", default=None)
ap.add_argument("--arch", default="cbs_ats", choices=ARCHS)
a = ap.parse_args()
sfx = "" if a.arch == "cbs_ats" else f"_{a.arch}"
a.out = a.out or str(ROOT / "results" / f"e42_second_failure{sfx}.jsonl")
TFA = a.arch in ("tas_sp", "tas_cbs")
CBS = a.arch in ("cbs_ats", "tas_cbs")
ETA_HOP = 0.0 if TFA else a.eta
if TFA:
    a.regulator = "per-flow"

port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(a.switches, port_factory=port, chords=3, chord_seed=a.seed)
configure(net, a.arch)
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
snap_frames(net)
assert certify(net).accepted


def bounds_of(unions, names=None):
    out = {}
    for c in plan_certs([u.copy() for u in unions], radius=1):     # joint over the plan without regulators
        for n, v in c.flow_bounds.items():
            out[n] = max(out.get(n, 0.0), v)
    return out


done = 0
n_joint_fail = 0
for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
    if done >= a.incidents:
        break
    # first failure and recovery plan: as E16
    fb = compute_fallback(net, G, e)
    if not fb.shed:
        continue
    st = apply_failure(net, e); st.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
    cat = {k: net.flows[k] for k in fb.shed}
    rep = greedy_capped(st, list(fb.shed), cat, PathCache(G, e), a.k)
    if TFA and not _joint_ok(st, rep):
        rep = st.copy()
    readm = [k for k in fb.shed if k in rep.flows]
    raised = [(l, rep.ports[l].idle_slope["A"]) for l in rep.ports if rep.ports[l].idle_slope["A"] > st.ports[l].idle_slope["A"] + 1e-6]
    if not CBS:          # strict priority: no slopes; any incident that sheds flows
        raised = []
        for l in rep.ports:
            rep.ports[l].idle_slope = dict(st.ports[l].idle_slope)
    elif not readm or not raised:
        continue
    assert certify(rep).accepted
    done += 1
    affected = list(fb.affected)
    replaced = [k for k in affected if k not in fb.shed]
    cur = {k: list(f.path) for k, f in net.flows.items()}
    tgt = {k: (list(rep.flows[k].path) if k in rep.flows else list(cur[k])) for k in net.flows}
    X0 = net.copy()
    Yfb = net.copy(); Yfb.flows = {k: copy.copy(f) for k, f in st.flows.items()}
    X = net.copy(); X.flows = {k: copy.copy(f) for k, f in rep.flows.items()}
    for l, s in raised:
        X.ports[l].idle_slope["A"] = s
    for u in (X0, Yfb, X):
        assert certify(u).accepted
    un1 = [X0, Yfb, Yfb, X] if raised else [X0, Yfb, X]
    if TFA and certified_separation(un1, a.eta) is None:
        n_joint_fail += 1; done -= 1
        continue
    Delta = separation_time_decrease(un1, a.eta)["Delta"]
    steps = [("stop", affected), ("start", replaced)] + ([("slopes", raised)] if raised else []) + ([("start", readm)] if readm else [])

    # second failure: a switch-to-switch link used by flows of X; fallback of X computed on X
    G1 = G.copy(); G1.remove_edge(*e)
    Xn = rep   # X without the ports of e1, raised slopes
    cands = []
    for e2 in [x for x in sorted(G1.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        d2 = {e2, e2[::-1]}
        aff2 = [k for k, f in Xn.flows.items() if d2 & set(f.links())]
        if aff2:
            cands.append((-len(aff2), e2, aff2))
    chosen = None
    for _, e2, aff2 in sorted(cands):
        fb2 = compute_fallback(Xn, G1, e2)
        rp2 = [k for k in aff2 if k not in fb2.shed]
        if not rp2:
            continue
        Y2 = X.copy(); Y2.flows = {}
        for k, p in fb2.paths.items():
            g = copy.copy(Xn.flows[k]); g.path = list(p)
            if k in rp2:
                g.name = k + "r"
            Y2.flows[g.name] = g
        if not certify(Y2).accepted:
            continue
        Dr = certified_separation([X, Y2], a.eta)
        if Dr is None:
            continue
        chosen = (e2, aff2, fb2, rp2, Y2, Dr)
        break
    if chosen is None:
        print("no admissible second failure for", e, flush=True)
        continue
    e2, aff2, fb2, rp2, Y2, Dr = chosen
    clones = [k + "r" for k in rp2]
    un2 = [X, Y2]
    D2 = _sep2(separation_time_decrease, un1, un2, a.eta, TFA)["Delta"]
    sa = _sep2(separation_time, un1, un2, a.eta, TFA)
    Q = sa["D"] + sa["W_max"] + sa["Lambda_max"]     # Lambda = dhat/eta with regulators
    s1_ = separation_time(un1, a.eta)
    D2 = max(D2, 2 * (s1_["D"] + s1_["W_max"]))       # effective separation Delta*
    bX = bounds_of([X]); b1 = bounds_of(un1)
    bres = bounds_of([X, Y2])        # per union with regulators; joint over [X, Y2] without
    ball = {k: max(b1.get(k, 0.0), bres.get(k, 0.0)) for k in set(b1) | set(bres)}
    certX = certify(X)
    unaff2 = [k for k in X.flows if k not in aff2]
    moved1 = [k for k in aff2 if tgt[k] != cur[k]]

    t0 = 0.05
    dt = Delta + a.tinst
    tf1 = t0 - a.tdet
    tau1 = t0 + (len(steps) - 1) * dt + a.tinst
    tf2 = tau1 + Delta / 2 + D2 + Q + a.tinst
    t1 = tf2 + a.tdet
    t_res = t1 + max(a.recompute, Dr + a.tinst)
    sim = t_res + 0.05
    times = [t0 + k * dt for k in range(len(steps))] + [t1, t_res]
    allsteps = steps + [("stop", aff2), ("start", clones)]
    tag = f"{a.wdroot}_s{a.switches}_seed{a.seed}_{e[0]}-{e[1]}_{e2[0]}-{e2[1]}_{'ir' if a.regulator == 'interleaved' else 'pf'}{'_sync' if a.sync else ''}{f'_ti{a.tinst*1e3:g}' if a.tinst else ''}{sfx}"
    print(tag, "affected1", len(affected), "affected2", len(aff2), "replaced2", len(rp2), "shed2", len(fb2.shed),
          "Delta ms", round(Delta * 1e3, 3), "Delta_r ms", round(Dr * 1e3, 3), "tf2", round(tf2, 4), flush=True)
    wd = ROOT / "results" / a.wdroot / tag
    base = net.copy()
    for k in rp2:
        g = copy.copy(Y2.flows[k + "r"]); base.flows[g.name] = g
    cur_e = dict(cur); tgt_e = dict(tgt)
    for c in clones:
        cur_e[c] = list(base.flows[c].path); tgt_e[c] = list(base.flows[c].path)
    xpath = {k: f.path for k, f in X.flows.items()}
    ver = {k: (k + "~1" if tgt[k] != cur[k] else k) for k in X.flows}
    ver.update({c: c for c in clones})
    fpath = dict(xpath); fpath.update({c: base.flows[c].path for c in clones})
    if a.reuse and list((wd / "results").glob("*.vec")):
        ini = (wd / "omnetpp.ini").read_text()
        sca = next((wd / "results").glob("*.sca"))
    else:
        if a.reuse:
            raise SystemExit(f"no INET output to reuse in {wd}")
        export_transition(base, cur_e, tgt_e, wd, "versioned", allsteps, t0, dt, sim, seed=a.seed, be_rate=a.be_rate,
                          sync=a.sync, eta_hop=ETA_HOP, regulator=a.regulator, initially_stopped=clones,
                          ir_grouping="port" if a.arch == "tas_ats" else "ijk",
                          fail=(tf1, e), times=times, install=a.tinst)
        # second cut, both directions, appended to the scenario
        _, eth = _ifaces(base)
        sx = (wd / "scenario.xml").read_text().splitlines()
        ev = sx[1:-1] + [f"  <at t='{tf2:.6f}s'><set-channel-param src-module='CertNetT.{u}' src-gate='ethg$o[{eth[(u, v)]}]' par='disabled' value='true'/></at>"
                         for u, v in (e2, e2[::-1])]
        ev.sort(key=lambda x: float(re.search(r"t='([0-9.]+)s'", x).group(1)))
        (wd / "scenario.xml").write_text("\n".join([sx[0]] + ev + [sx[-1]]) + "\n")
        ini = (wd / "omnetpp.ini").read_text()
        if TFA:
            # no regulators, hence no 802.1Qci filter in the export: add a pass-through
            # per-stream filter at the first switch of each flow version, to observe ingress
            first = {}
            for k, v in ver.items():
                first.setdefault(fpath[k][1], []).append(v)
            add = []
            for s_, vs in sorted(first.items()):
                add += [f"*.{s_}.hasIngressTrafficFiltering = true",
                        f"*.{s_}.bridging.streamFilter.ingress.numStreams = {len(vs)}",
                        f"*.{s_}.bridging.streamFilter.ingress.classifier.mapping = {{{', '.join(f'{chr(34)}{v}{chr(34)}: {j}' for j, v in enumerate(vs))}}}",
                        f"*.{s_}.bridging.streamFilter.ingress.classifier.mode = \"ind\"",
                        f"*.{s_}.bridging.streamFilter.ingress.meter[*].typename = \"OmittedPacketMeter\"",
                        f"*.{s_}.bridging.streamFilter.ingress.filter[*].typename = \"ContentBasedFilter\""]
            ini = ini + "\n".join(add) + "\n"
        # ingress filter of the first switch of each flow version (X versions and new streams)
        extra = []
        for k, v in ver.items():
            s = fpath[k][1]
            mp = re.search(rf'^\*\.{s}\.bridging\.streamFilter\.ingress\.classifier\.mapping = \{{(.*)\}}$', ini, re.M).group(1)
            j = dict((n, int(i)) for n, i in re.findall(r'"(\S+?)": (\d+)', mp))[v]
            m = f"*.{s}.bridging.streamFilter.ingress.filter[{j}].incomingPacketLengths"
            extra += [f"{m}.result-recording-modes = vector", f"{m}:vector.vector-recording = true"]
        ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                          "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                          "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n" + "\n".join(extra)
                          + "\n**.vector-recording = false")
        (wd / "omnetpp.ini").write_text(ini)
        sca = run_inet(wd, sim)
    names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
    vid, fid = {}, {}
    filt = {(fpath[k][1], v): k for k, v in ver.items()}
    for ln in vec:
        mm = re.match(r'vector (\d+) \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
        if mm and (mm.group(2), int(mm.group(3))) in names:
            vid[mm.group(1)] = names[(mm.group(2), int(mm.group(3)))]
        mm = re.match(r'vector (\d+) \S+?\.(\w+)\.bridging\.streamFilter\.ingress\.filter\[(\d+)\] incomingPacketLengths:vector', ln)
        if mm:
            fid[mm.group(1)] = (mm.group(2), int(mm.group(3)))
    # filter index -> flow: from the classifier mapping
    fidx = {}
    for (s, v), k in filt.items():
        mp = re.search(rf'^\*\.{s}\.bridging\.streamFilter\.ingress\.classifier\.mapping = \{{(.*)\}}$', ini, re.M).group(1)
        fidx[(s, dict((n, int(i)) for n, i in re.findall(r'"(\S+?)": (\d+)', mp))[v])] = k
    arr, ing = {}, {}
    for ln in vec:
        pp = ln.split()
        if len(pp) == 4 and pp[0] in vid:
            t, d = float(pp[2]), float(pp[3])
            arr.setdefault(vid[pp[0]], []).append((t - d, d))   # (creation, delay)
        elif len(pp) == 4 and pp[0] in fid and fid[pp[0]] in fidx:
            ing.setdefault(fidx[fid[pp[0]]], []).append(float(pp[2]))
    dl = {**{k: f.deadline for k, f in net.flows.items()}, **{c: base.flows[c].deadline for c in clones}}
    src_hop = {k: next(t.value for t in certX.hop_terms[k] if t.link[0] == xpath[k][0]) for k in X.flows}

    def worst(keys, lo, hi, bd):
        r = [(max(d for c, d in arr[k] if lo <= c < hi), k) for k in keys if any(lo <= c < hi for c, _ in arr.get(k, []))]
        return {"flows": len(r), "max_over_bound": max((m / bd[k] for m, k in r), default=None),
                "over_bound": sum(m > bd[k] * (1 + 1e-9) for m, k in r),
                "max_over_deadline": max((m / dl[k] for m, k in r), default=None),
                "misses": sum(m > dl[k] for m, k in r)}

    def quiet_cut(k, ts, T):
        """midpoint of the last gap before T longer than twice the source-port bound"""
        before = [x for x in ts if x < T]
        h = src_hop.get(k, 50e-6)
        for x, y in zip(before[::-1][1:], before[::-1]):
            if y - x > 2 * h + 1e-6:
                return (x + y) / 2
        return None

    def lost_between(k, lo, hi):
        """frames that entered the first switch between two quiet points near lo and hi and never arrived"""
        ts = sorted(ing.get(k, []))
        c0, c1 = quiet_cut(k, ts, lo), (quiet_cut(k, ts, hi) if hi is not None else float("inf"))
        if c0 is None or c1 is None or c1 <= c0:
            return None
        return sum(c0 < x <= c1 for x in ts) - sum(c0 < c <= c1 for c, _ in arr.get(k, []))

    late = {k: sum(x > t1 + a.tinst + src_hop[k] for x in ing.get(k, [])) for k in aff2}
    last_in = {k: max([x for x in ing.get(k, []) if x >= tf2] or [None]) if ing.get(k) else None for k in aff2}
    lost_aff = {k: lost_between(k, tf2 - 1e-3, None) for k in aff2}   # stopped at t1: no frame in flight at the end
    lost_un = {k: lost_between(k, tf2 - 1e-3, sim - 0.01) for k in unaff2 if ing.get(k)}
    res = {"arch": a.arch, "joint_inadmissible_skipped": n_joint_fail, "switches": a.switches, "seed": a.seed, "edge1": list(e), "edge2": list(e2), "regulator": a.regulator,
           "sync": a.sync, "eta": a.eta, "tdet_ms": a.tdet * 1e3, "tinst_ms": a.tinst * 1e3,
           "recompute_ms": a.recompute * 1e3, "Delta_ms": Delta * 1e3, "Delta2_ms": D2 * 1e3, "Q_ms": Q * 1e3,
           "Delta_r_ms": Dr * 1e3, "t_fail1": tf1, "t_last_step1": tau1, "t_fail2": tf2, "t_stop2": t1, "t_resume": t_res,
           "sim_time": sim, "affected1": len(affected), "shed1": len(fb.shed), "readmitted1": len(readm),
           "raised1": len(raised), "affected2": len(aff2), "affected2_moved_by_plan1": len(moved1),
           "replaced2": len(rp2), "shed2": len([k for k in fb2.shed]), "unaffected2": len(unaff2),
           "emergency": worst(unaff2, tf2, t_res, bX),
           "settled_X": worst(unaff2, tau1 + Delta, tf2, bX),
           "resumed": worst(list(X.flows) + clones, t_res, sim, bres),
           "whole_run": worst(list(arr), 0.0, sim, ball),
           "affected2_ingress_after_t1": sum(late.values()),
           "affected2_last_ingress_minus_t1_us": max(((x - t1) * 1e6 for x in last_in.values() if x is not None), default=None),
           "affected2_stopped_in_time": all(v == 0 for v in late.values()),
           "affected2_lost": sum(v for v in lost_aff.values() if v is not None),
           "affected2_lost_undetermined": sum(v is None for v in lost_aff.values()),
           "unaffected2_lost": sum(v for v in lost_un.values() if v is not None),
           "unaffected2_lost_undetermined": sum(v is None for v in lost_un.values()),
           "replaced2_with_packets": sum(1 for c in clones if arr.get(c))}
    print(json.dumps(res), flush=True)
    with open(a.out, "a") as fh:
        fh.write(json.dumps(res) + "\n")
