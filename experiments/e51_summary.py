"""E51 summary: per architecture and spacing arm, how often (a) the
per-configuration bound and (b) the bound of the union of two consecutive
configurations is exceeded, the worst ratios, and (c) the plan bound in the
delta arm. Writes results/e51/summary.json and prints tables."""
import collections, json, sys
from pathlib import Path
D = Path(__file__).resolve().parents[1] / "results" / "e51"
EPS = 1e-9
summ = {}
for arch in ("tas_sp", "tas_cbs"):
    f = D / f"e51_{arch}.jsonl"
    if not f.exists():
        continue
    R = [json.loads(l) for l in open(f)]
    scen = {}
    for r in R:
        scen.setdefault(r["index"], []).append(r)
    status = collections.Counter()
    for i, rs in scen.items():
        st = {r["status"] for r in rs}
        status["ok" if "ok" in st else sorted(st)[0]] += 1
    ok = {i: {r["arm"]: r for r in rs if r["status"] == "ok"} for i, rs in scen.items()}
    ok = {i: v for i, v in ok.items() if v}
    too_long = {i for i, rs in scen.items() if any(r["status"] == "sim_too_long" for r in rs)}
    complete = {i: v for i, v in ok.items() if "naive" in v and "drain" in v
                and ("delta" in v or not next(iter(v.values()))["plan_ok"] or i in too_long)}
    s_incomplete = sorted(set(ok) - set(complete))
    s = {"scenarios_drawn": len(scen), "status": dict(status), "scenarios_simulated": len(complete), "incomplete_dropped": len(s_incomplete),
         "plan_ok": sum(next(iter(v.values()))["plan_ok"] for v in complete.values()),
         "by_kind": dict(collections.Counter(next(iter(v.values()))["kind"] for v in complete.values())),
         "by_topo": dict(collections.Counter(next(iter(v.values()))["topo"] for v in complete.values())),
         "by_burst": dict(collections.Counter(next(iter(v.values()))["burst"] for v in complete.values())),
         "by_phase": dict(collections.Counter(next(iter(v.values()))["phase_mode"] for v in complete.values()))}
    for arm in ("naive", "drain", "delta"):
        rs = [v[arm] for v in complete.values() if arm in v]
        if not rs:
            continue
        x = {"runs": len(rs),
             "cfg_exceeded": sum(r["worst_cfg"] > 1 + EPS for r in rs),
             "uni_exceeded": sum(r["worst_uni"] > 1 + EPS for r in rs),
             "worst_cfg": max(r["worst_cfg"] for r in rs), "worst_uni": max(r["worst_uni"] for r in rs),
             "packets": sum(r["packets"] for r in rs),
             "cfg_viol_packets": sum(r["n_cfg_viol"] for r in rs), "uni_viol_packets": sum(r["n_uni_viol"] for r in rs)}
        pl = [r for r in rs if r.get("worst_plan") is not None]
        x["plan_ok_runs"] = len(pl)
        x["cfg_exceeded_plan_ok"] = sum(r["worst_cfg"] > 1 + EPS for r in pl)
        x["uni_exceeded_plan_ok"] = sum(r["worst_uni"] > 1 + EPS for r in pl)
        x["plan_exceeded"] = sum(r["worst_plan"] > 1 + EPS for r in pl)
        x["worst_plan"] = max((r["worst_plan"] for r in pl), default=None)
        if arm == "delta":
            x["pp_max_over_union_bound"] = max(r["pp_max_over_union_bound"] for r in rs)
            x["pp_over_union_bound"] = sum(r["pp_over_union_bound"] for r in rs)
            x["pp_flow_not_in_union"] = sum(r["pp_flow_not_in_union"] for r in rs)
        wc = max(rs, key=lambda r: r["worst_cfg"]); wu = max(rs, key=lambda r: r["worst_uni"])
        x["worst_cfg_at"] = {k: wc[k] for k in ("index", "topo", "kind", "burst", "phase_mode", "worst_cfg_flow", "dt_ms")}
        x["worst_uni_at"] = {k: wu[k] for k in ("index", "topo", "kind", "burst", "phase_mode", "worst_uni_flow", "dt_ms")}
        bykind = {}
        for r in rs:
            b = bykind.setdefault(r["kind"], [0, 0, 0])
            b[0] += 1; b[1] += r["worst_cfg"] > 1 + EPS; b[2] += r["worst_uni"] > 1 + EPS
        x["by_kind_runs_cfgexc_uniexc"] = bykind
        s[arm] = x
    summ[arch] = s
    print(arch, json.dumps(s, indent=1))
# E51b: randomized constructed hazard family (e48 machinery)
fb = D / "e51b_family.jsonl"
if fb.exists():
    B = [json.loads(l) for l in open(fb)]
    S = [json.loads(l) for l in open(D / "e51b_status.jsonl")]
    sb = {"scenarios_drawn": len(S), "status": dict(collections.Counter(x["status"].split(":")[0] for x in S))}
    for arch in ("tas_sp", "tas_cbs", "all"):
        for arm, lab in (("naive", "50us"), ("1", "drain"), ("delta", "delta")):
            rs = [r for r in B if (arch == "all" or r["arch"] == arch) and
                  ((r["arm"] == arm) if arm != "naive" else r["arm"] not in ("1", "delta"))]
            if not rs:
                continue
            sb[f"{arch}_{lab}"] = {
                "runs": len(rs),
                "cfg_exceeded": sum(r["worst_cfg"] > 1 + EPS for r in rs), "worst_cfg": max(r["worst_cfg"] for r in rs),
                "uni_exceeded": sum(r["worst_uni"] > 1 + EPS for r in rs), "worst_uni": max(r["worst_uni"] for r in rs),
                "victim_over_cfg": sum(r["v_over_cfg"] > 1 + EPS for r in rs), "worst_victim_over_cfg": max(r["v_over_cfg"] for r in rs),
                "plan_exceeded": sum(r["worst_plan"] > 1 + EPS for r in rs), "worst_plan": max(r["worst_plan"] for r in rs)}
    summ["e51b_family"] = sb
    print("e51b", json.dumps(sb, indent=1))
(D / "summary.json").write_text(json.dumps(summ, indent=1))
