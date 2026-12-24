"""E16: end-to-end recovery in INET: failure, fallback, repair with slope raises.

A switch-to-switch link fails. The plan installed is the one of Theorem 2
followed by a repair plan:
  step 0  (stop, affected flows)        union X, the pre-failure state
  step 1  (start, re-placed flows)      union Y_fb, the fallback state
  step 2  (raise idle slopes)           union Y_fb (lower slopes)
  step 3  (start, re-admitted flows)    union Y_rep, the repaired state
The failed link keeps forwarding the affected flows until step 0, which only
adds load downstream of the failure. Repair: greedy capped repair (K ports).
Arms: certified (graded rates eta per hop, steps Delta apart), noslack (no
grading, same spacing), nosep (graded, all steps at the same instant).
Per flow: maximum delay against its deadline and against its largest bound
over the unions that contain it."""
import argparse, copy, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import run_inet, wire_be
from certnet.engine import _joint_ok, greedy_capped, readmitted_value
from certnet.fallback import apply_failure, compute_fallback
from certnet.inet_export import snap_frames
from certnet.inet_transition import export_transition
from perpacket import per_packet, union_flow_bounds
from certnet.nc_tsn import certify, plan_certs
from certnet.scoped import PathCache
from certnet.topology import ARCHS, configure, default_port, random_flows, ring
from certnet.transition import certified_separation, plan_mixed, plan_unions, separation_time, separation_time_decrease, slope_union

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
ap.add_argument("--incidents", type=int, default=3, help="incidents per seed (repairs that raise slopes)")
ap.add_argument("--k", type=int, default=4)
ap.add_argument("--eta", type=float, default=0.01)
ap.add_argument("--regulator", default="per-flow", choices=["per-flow", "interleaved"])
ap.add_argument("--sync", action="store_true")
ap.add_argument("--be-rate", type=float, default=100e6)
ap.add_argument("--fail", action="store_true", help="cut the link in INET at t_fail = t_stop - T_det - T_look")
ap.add_argument("--tdet", type=float, default=1e-3, help="T_det + T_look (s)")
ap.add_argument("--arms", default="certified,noslack,nosep",
                help="also: onestep (stop and start in one step, union X plus the new versions)")
ap.add_argument("--reuse", action="store_true", help="analyse existing INET output instead of simulating")
ap.add_argument("--tinst", type=float, default=0.0,
                help="E31: each device applies its part of a step at a uniform time in [t_k, t_k + tinst]; steps Delta + tinst apart")
ap.add_argument("--chain", action="store_true",
                help="E32: after the recovery, restore the link and run a certified restore plan back to the pre-failure state")
ap.add_argument("--wdroot", default="e16")
ap.add_argument("--ir-grouping", default="ijk", choices=["ijk", "port"],
                help="port: one IR group per reception port and class (802.1Q-2022 8.6.5.6), in the certifier and INET")
ap.add_argument("--out", default=None)
ap.add_argument("--arch", default="cbs_ats", choices=ARCHS)
ap.add_argument("--all-links", action="store_true",
                help="E54: every link whose failure sheds flows and whose plan passes the check (no incident cap; in TAS+CBS also without a slope raise)")
ap.add_argument("--cleanup", action="store_true", help="delete the INET result files after parsing")
a = ap.parse_args()
sfx = "" if a.arch == "cbs_ats" else f"_{a.arch}"
a.out = a.out or str(ROOT / "results" / f"e16_recovery{sfx}.jsonl")
TFA = a.arch in ("tas_sp", "tas_cbs")
CBS = a.arch in ("cbs_ats", "tas_cbs")      # idle slopes exist; the repair may raise them
if TFA:
    a.regulator = "per-flow"                 # no regulators; the exporter ignores it
if a.arch == "tas_ats":
    a.ir_grouping = "port"                   # 802.1Q 8.6.5.6

port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(a.switches, port_factory=port, chords=3, chord_seed=a.seed)
configure(net, a.arch)
net.ir_grouping = a.ir_grouping
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=0.0)
snap_frames(net)
assert certify(net).accepted

done = 0
n_joint_fail = 0
for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
    if done >= a.incidents and not a.all_links:
        break
    fb = compute_fallback(net, G, e)
    if not fb.shed:
        continue
    st = apply_failure(net, e); st.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
    cat = {k: net.flows[k] for k in fb.shed}
    rep = greedy_capped(st, list(fb.shed), cat, PathCache(G, e), a.k)
    if TFA and not _joint_ok(st, rep):      # as engine.repair: no repair if [state, result] is not jointly admissible
        rep = st.copy()
    readm = [k for k in fb.shed if k in rep.flows]
    raised = [(l, rep.ports[l].idle_slope["A"]) for l in rep.ports if rep.ports[l].idle_slope["A"] > st.ports[l].idle_slope["A"] + 1e-6]
    if not CBS:
        # strict priority: no idle slope to raise; the repair can only re-route.
        # Every incident that sheds flows is used, with or without re-admission.
        raised = []
        for l in rep.ports:
            rep.ports[l].idle_slope = dict(st.ports[l].idle_slope)
    elif (not readm or not raised) and not a.all_links:
        continue
    assert certify(rep).accepted
    done += 1
    affected = list(fb.affected)
    replaced = [k for k in affected if k not in fb.shed]
    # versions: current = pre-failure path, target = fallback or repair path
    cur = {k: list(f.path) for k, f in net.flows.items()}
    tgt = {k: (list(rep.flows[k].path) if k in rep.flows else list(cur[k])) for k in net.flows}
    # unions (Section III): X, Y_fb, Y_fb (raise step, lower slopes), Y_rep
    X = net.copy()
    Yfb = net.copy(); Yfb.flows = {k: copy.copy(f) for k, f in st.flows.items()}
    Yrep = net.copy(); Yrep.flows = {k: copy.copy(f) for k, f in rep.flows.items()}
    for l, s in raised:
        Yrep.ports[l].idle_slope["A"] = s
    for u in (X, Yfb, Yrep):
        assert certify(u).accepted
    unions = [X, Yfb, Yfb, Yrep] if raised else [X, Yfb, Yrep]
    if TFA and certified_separation(unions, a.eta) is None:
        # without regulators the fallback and the repair are admitted state by
        # state, not as a joint fixed point over the plan: skip and count
        n_joint_fail += 1
        done -= 1
        continue
    Delta = separation_time_decrease(unions, a.eta)["Delta"]
    bound = {}
    pcerts = plan_certs([u.copy() for u in unions], radius=1)
    useq = union_flow_bounds(pcerts)
    for c in pcerts:
        for n, v in c.flow_bounds.items():
            bound[n] = max(bound.get(n, 0.0), v)
    steps = [("stop", affected), ("start", replaced)] + ([("slopes", raised)] if raised else []) + ([("start", readm)] if readm else [])
    chain = None
    if a.chain:
        # restore plan from the repaired state back to X once the link is repaired
        Xr = net.copy()
        for l, s_ in raised:
            Xr.ports[l].idle_slope["A"] = s_
        assert certify(Xr).accepted
        cur2 = {k: list(tgt[k]) for k in rep.flows}
        tgt2 = {k: list(cur[k]) for k in rep.flows}
        st2, intr2, _ = plan_mixed(Xr, cur2, tgt2)
        if st2 is None or (TFA and certified_separation(plan_unions(Xr, cur2, tgt2, st2), a.eta) is None):
            continue
        un2 = plan_unions(Xr, cur2, tgt2, st2)
        notre = [k for k in fb.shed if k not in readm]
        lower = [(l, net.ports[l].idle_slope["A"]) for l, _ in raised]
        steps2 = [("back" if act in ("mbb", "start") else "stop", k) for act, k in st2]
        if notre:
            steps2.append(("start", notre))
        if raised:
            steps2.append(("slopes", lower))
            un2 = un2 + [Xr, slope_union(Xr, X), X]
        else:
            un2 = un2 + [Xr]
        for u in un2:
            assert certify(u).accepted
        chain = {"steps": steps2, "unions": un2, "interrupted": len(intr2)}
    arms = [x for x in [("certified", Delta, a.eta), ("noslack", Delta, 0.0), ("noslack_samesrc", Delta, 0.0), ("nosep", 0.0, a.eta)]
            if x[0] in a.arms.split(",")]
    if TFA:      # no regulators: no graded rates, no slack arm
        arms = [(n_, d_, 0.0) for n_, d_, _ in arms if not n_.startswith("noslack")]
    if chain is not None:
        un1 = unions
        D2 = _sep2(separation_time_decrease, un1, chain["unions"], a.eta, TFA)["Delta"]   # running maxima over both plans
        sa = _sep2(separation_time, un1, chain["unions"], a.eta, TFA)
        Q = sa["D"] + sa["W_max"] + sa["Lambda_max"]      # Lambda = dhat/eta with regulators
        s1 = separation_time(un1, a.eta)
        D2s = max(D2, 2 * (s1["D"] + s1["W_max"]))      # effective separation Delta* of the later plan
        chain.update(Delta2=D2s, Delta2_raw=D2, Q=Q, cond=s1["D"] + s1["W_max"] <= D2s / 2,
                     cond_raw=s1["D"] + s1["W_max"] <= D2 / 2)
        for c_ in plan_certs([u.copy() for u in chain["unions"]], radius=1):
            for n_, v in c_.flow_bounds.items():
                k_ = n_.split("#")[0]
                bound[k_] = max(bound.get(k_, 0.0), v)
    one = None
    if "onestep" in a.arms.split(","):
        # Q4: stop the affected flows and start the re-placed flows in one step;
        # its union is X plus the new version of every re-placed flow, as a distinct flow
        U0 = X.copy()
        for k in replaced:
            g = copy.copy(st.flows[k]); g.name = k + "'"; U0.flows[g.name] = g
        c0 = certify(U0)
        one = {"union_certifies": c0.accepted}
        if c0.accepted:
            D1 = separation_time_decrease([U0, Yfb, Yrep], a.eta)["Delta"]
            one["Delta"] = D1
            bound1 = dict(bound)
            for n, v in plan_certs([U0.copy(), Yfb.copy(), Yrep.copy()], radius=1)[0].flow_bounds.items():
                k = n.rstrip("'"); bound1[k] = max(bound1.get(k, 0.0), v)
            arms.append(("onestep", D1, a.eta))
    tag = f"{a.wdroot}_s{a.switches}_seed{a.seed}_{e[0]}-{e[1]}_{'ir' if a.regulator == 'interleaved' else 'pf'}{'_sync' if a.sync else ''}{f'_ti{a.tinst*1e3:g}' if a.tinst else ''}{sfx}"
    print(tag, "affected", len(affected), "shed", len(fb.shed), "readmitted", len(readm), "raised", len(raised),
          "Delta ms", round(Delta * 1e3, 3), "onestep", one, flush=True)
    for arm, dt, eta in arms:
        t0 = 0.05
        dt = dt + a.tinst if dt > 0 else dt
        sim = t0 + len(steps) * max(dt, 1e-3) + 0.05
        wd = ROOT / "results" / a.wdroot / f"{tag}_{arm}"
        allsteps, restore_t, win2 = steps, None, None
        times = None
        if chain is not None:
            tau1 = t0 + (len(steps) - 1) * dt + a.tinst
            T2 = tau1 + Delta / 2 + chain["Delta2"] + chain["Q"] + a.tinst
            dt2 = chain["Delta2"] + a.tinst
            times = [t0 + k * dt for k in range(len(steps))] + [T2 + j * dt2 for j in range(len(chain["steps"]))]
            allsteps = steps + chain["steps"]
            restore_t = tau1 + Delta
            win2 = (T2, T2 + (len(chain["steps"]) - 1) * dt2 + a.tinst + chain["Delta2"])
            sim = win2[1] + 0.05
        base = net.copy()
        if arm == "onestep":   # stop and start at t0, then the repair steps dt apart
            sim = t0 + len(steps) * max(dt, 1e-3) + 0.05
            times = [t0, t0] + [t0 + j * dt for j in range(1, len(steps) - 1)]
        if a.reuse and list((wd / "results").glob("*.vec")):
            ini = (wd / "omnetpp.ini").read_text()
            sca = next((wd / "results").glob("*.sca"))
        else:
            if a.reuse:
                raise SystemExit(f"no INET output to reuse in {wd}")
            export_transition(base, cur, tgt, wd, "versioned", allsteps, t0, dt, sim, seed=a.seed, be_rate=a.be_rate,
                              sync=a.sync, eta_hop=eta, regulator=a.regulator, initially_stopped=[], ir_grouping=a.ir_grouping,
                              fail=(t0 - a.tdet, e) if a.fail else None, times=times, install=a.tinst,
                              restore=restore_t, src_eta=a.eta if arm == "noslack_samesrc" else None)
            ini = (wd / "omnetpp.ini").read_text()
            ini = ini.replace("**.app[*].sink.packetLifeTime.result-recording-modes = max,count",
                              "**.app[*].sink.packetLifeTime.result-recording-modes = max,count,vector\n"
                              "**.app[*].sink.packetLifeTime:vector.vector-recording = true\n**.vector-recording = false")
            (wd / "omnetpp.ini").write_text(ini)
            sca = run_inet(wd, sim)
        names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
        meas = {}
        for h, i, stat, v in re.findall(r'^scalar \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:(max|count) (\S+)', sca.read_text(), re.M):
            nm = names.get((h, int(i)))
            if nm:
                meas.setdefault(nm, {})[stat] = float(v)
        bd = bound1 if arm == "onestep" else bound
        rows = [(k, meas[k]["max"], f.deadline, bd[k]) for k, f in net.flows.items() if meas.get(k, {}).get("count")]
        outage = {}
        vec = next((wd / "results").glob("*.vec")).read_text().splitlines()
        vid = {}
        for ln in vec:
            mm = re.match(r'vector (\d+) \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:vector', ln)
            if mm and (mm.group(2), int(mm.group(3))) in names:
                vid[mm.group(1)] = names[(mm.group(2), int(mm.group(3)))]
        arr = {}
        for ln in vec:
            pp = ln.split()
            if len(pp) == 4 and pp[0] in vid:
                arr.setdefault(vid[pp[0]], []).append((float(pp[2]), float(pp[3])))
        tf = t0 - a.tdet if a.fail else t0
        t_end = (times[len(steps) - 1] if times is not None else t0 + (len(steps) - 1) * dt) + a.tinst + max(dt, Delta)
        # transition window: packets sent from the failure (or first step) to the last step plus Delta
        win = {k: max((d for t, d in v if tf <= t - d <= t_end), default=None) for k, v in arr.items()}
        wrows = [(k, win[k], net.flows[k].deadline, (bound1 if arm == "onestep" else bound)[k])
                 for k in win if win[k] is not None and k in net.flows]
        if a.fail:
            for k in replaced:   # outage: largest gap between consecutive arrivals that ends after the failure
                ts = sorted(t for t, _ in arr.get(k, []))
                gaps = [y - x for x, y in zip(ts, ts[1:]) if y > tf and (win2 is None or y < win2[0])]
                if ts and ts[0] <= tf and gaps:
                    outage[k] = max(gaps)
        res = {"arch": a.arch, "joint_inadmissible_skipped": n_joint_fail, "fail": a.fail, "tdet_ms": a.tdet * 1e3,
               "outage_max_ms": max(outage.values()) * 1e3 if outage else None,
               "outage_median_ms": sorted(outage.values())[len(outage) // 2] * 1e3 if outage else None,
               "switches": a.switches, "seed": a.seed, "edge": list(e), "regulator": a.regulator, "sync": a.sync, "arm": arm,
               "eta": eta, "Delta_ms": (dt if arm == "onestep" else Delta) * 1e3,
               "onestep_union_certifies": None if one is None else one["union_certifies"], "affected": len(affected), "shed": len(fb.shed),
               "readmitted": len(readm), "raised": len(raised), "flows": len(rows),
               "readmitted_with_packets": sum(1 for k in readm if meas.get(k, {}).get("count")),
               "misses": sum(m > d for _, m, d, _ in rows),
               "over_bound": sum(m > b * (1 + 1e-9) for _, m, _, b in rows),
               "max_over_deadline": max(m / d for _, m, d, _ in rows),
               "max_over_bound": max(m / b for _, m, _, b in rows),
               "window_s": [tf, t_end], "window_flows": len(wrows),
               "window_over_bound": sum(m > b * (1 + 1e-9) for _, m, _, b in wrows),
               "window_misses": sum(m > d for _, m, d, _ in wrows),
               "window_max_over_bound": max((m / b for _, m, _, b in wrows), default=None),
               "window_max_over_deadline": max((m / d for _, m, d, _ in wrows), default=None),
               "tinst_ms": a.tinst * 1e3, "ir_grouping": a.ir_grouping}
        if arm == "certified" and chain is None:
            tst = times[:len(steps)] if times is not None else [t0 + j * dt for j in range(len(steps))]
            nst = len(steps)          # Y0 = X (the first union), unions of the steps, final = the last union
            res.update(per_packet(arr, [useq[0]] + useq[:nst] + [useq[-1]], tst, a.tinst, Delta, {k: f.deadline for k, f in net.flows.items()}))
        if chain is not None:
            w2 = {k: max((d for t, d in v if win2[0] <= t - d <= win2[1]), default=None) for k, v in arr.items()}
            w2r = [(w2[k], net.flows[k].deadline, bound[k]) for k in w2 if w2[k] is not None and k in net.flows]
            res.update({"chain_steps": len(chain["steps"]), "chain_interrupted": chain["interrupted"],
                        "Delta2_ms": chain["Delta2"] * 1e3, "Delta2_raw_ms": chain["Delta2_raw"] * 1e3, "chain_condition_raw": chain["cond_raw"], "Q_ms": chain["Q"] * 1e3, "chain_condition": chain["cond"],
                        "window2_s": list(win2), "window2_flows": len(w2r),
                        "window2_over_bound": sum(m > b * (1 + 1e-9) for m, _, b in w2r),
                        "window2_misses": sum(m > d for m, d, _ in w2r),
                        "window2_max_over_bound": max((m / b for m, _, b in w2r), default=None)})
        print(json.dumps(res), flush=True)
        with open(a.out, "a") as fh:
            fh.write(json.dumps(res) + "\n")
        if a.cleanup:
            import shutil
            shutil.rmtree(wd / "results", ignore_errors=True)

print("E16 done: incidents", done, "joint-inadmissible skipped", n_joint_fail, flush=True)
