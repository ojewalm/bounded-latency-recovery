"""Print the post-processed numbers of the paper's evaluation section from the
result files in results/ (no simulation, no analysis rerun). Each block names
the claim it reproduces and the files it reads. Usage:
    python3 experiments/paper_numbers.py
"""
import glob
import json
import statistics as st
from pathlib import Path

R = Path(__file__).resolve().parents[1] / "results"
ARCHS = ("tas_sp", "tas_cbs", "tas_ats")


def rows(name):
    p = R / name
    if not p.exists():
        return []
    txt = p.read_text()
    if name.endswith(".json"):
        return json.loads(txt)
    return [json.loads(l) for l in txt.splitlines() if l.strip()]


def head(s):
    print("\n== " + s)


head("Single configuration: max observed delay / bound (results/e1_*_<arch>/e1.json)")
for arch in ARCHS:
    runs = [json.loads(Path(f).read_text()) for f in glob.glob(str(R / f"e1_*_{arch}" / "e1.json"))]
    pairs = sum(1 for d in runs for r in d["rows"] if r["count"])
    print(arch, "runs", len(runs), "flow-run pairs", pairs,
          "max ratio %.3f" % max(d["summary"]["max_over_bound_max"] or 0 for d in runs))
print("(TAS+ATS: 20 runs with per-flow regulators and 20 with scheduler groups, directories *_irport_tas_ats)")

head("Slope-change check of the INET patch (results/e17_slope_check_grid.jsonl)")
g = rows("e17_slope_check_grid.jsonl")
print("runs", len(g), "frames", sum(r["frames"] for r in g), "max error ns", max(r["max_abs_error_ns"] for r in g))

head("Constructed transitions, Table 'constructed'")
for arch in ("tas_sp", "tas_cbs"):
    d = rows(f"e10d_tfa_probe_{arch}.jsonl")
    e = rows(f"e10e_separation_needed_{arch}.jsonl")
    print(arch, "50 us: over two-regime max %.2f, cases over %d/%d, over plan max %.3f"
          % (max(r["over_union"] for r in d), sum(r["over_union"] > 1 for r in d), len(d), max(r["over_plan"] for r in d)))
    e = [r for r in e if "_g300_v100_" not in r["tag"]]  # the g300/v100 case is not in the table
    print(arch, "neutral step:", sorted((r["eps_us"], r["over_union"]) for r in e), "Delta_us", sorted({round(r["Delta_us"], 1) for r in e}))
    dr = rows(f"e46_drain_cascade_{arch}.jsonl")
    so = rows(f"e46_stoehrmann_{arch}.jsonl")
    print(arch, "drain wait: v/cfg max %.2f, v/plan max %.3f, drain %.1f ms, Delta %.0f ms, plan/cfg %.1f"
          % (max(r["v_over_cfg"] for r in dr if r["arm"] == "drain"), max(r["v_over_plan"] for r in dr if r["arm"] == "drain"),
             dr[0]["drain_ms"], dr[0]["Delta_ms"], dr[0]["v_plan_us"] / dr[0]["v_cfg_us"]),
          "| Delta arm v/cfg max %.2f" % max(r["v_over_cfg"] for r in dr if r["arm"] == "certified"))
    for arm in ("stoe_oracle", "stoe_formula"):
        s = [r for r in so if r["arm"] == arm]
        print(arch, arm, "wait %.1f ms, v/cfg max %.2f, v/plan max %.3f" % (max(r["dt_ms"] for r in s),
              max(r["v_over_cfg"] for r in s), max(r["v_over_plan"] for r in s)))
dl = rows("e60/sim.jsonl")
for arch in ("tas_sp", "tas_cbs"):
    for arm, name in (("_stoeO", "measured"), ("_stoeF", "computed"), ("_delta", "Delta"), ("_drain", "drain wait")):
        s = [r for r in dl if r["arch"] == arch and r["tag_arm"] == arm]
        if s:
            print(arch, "deadlines at plan bounds,", name, "wait: cases", len(s), "over plan bound", sum(r["over_plan"] > 1 for r in s),
                  "max v/plan %.3f" % max(r["over_plan"] for r in s))

head("Spacing sweep and finite buffers (e48_spacing_sweep_*, e62_finite_buffers_*)")
for arch in ("tas_sp", "tas_cbs"):
    s = rows(f"e48_spacing_sweep_{arch}.jsonl")
    viol = sorted({float(r["arm"]) for r in s if r["arm"] != "delta" and r["v_over_cfg"] > 1})
    ok = sorted({float(r["arm"]) for r in s if r["arm"] != "delta" and r["v_over_cfg"] <= 1})
    print(arch, "largest violating multiple", viol[-1] if viol else None, "smallest safe multiple", ok[0] if ok else None,
          "= %.1f%% of Delta" % (100 * ok[0] * s[0]["drain_ms"] / s[0]["Delta_ms"]) if ok else "",
          "| max over own plan bound, any flow %.2f" % max(r["worst_plan"] for r in s))
    b = rows(f"e62_finite_buffers_{arch}.jsonl")
    print(arch, "finite buffers: runs", len(b), "drops", sum(r["drops"] for r in b), "buffers", sorted({r["buffer"] for r in b}))

head("Analysis-only pessimism sweep (e56_pessimism_sweep.jsonl)")
p = rows("e56_pessimism_sweep.jsonl")
lo = [r["delta_over_drain"] for r in p if r["rz"] <= 0.6]
hi = [r["delta_over_drain"] for r in p if r["rz"] == 0.8]
print("Delta/drain up to 60%%: %.1f to %.1f; at 80%%: %.1f to %.1f; plan/cfg %.1f to %.1f"
      % (min(lo), max(lo), min(hi), max(hi), min(r["plan_over_cfg"] for r in p), max(r["plan_over_cfg"] for r in p)))

head("Class B construction (e53_classb_construct_tas_cbs.jsonl)")
for r0 in sorted({(r["k"], r["plan"], r["arm"]) for r in rows("e53_classb_construct_tas_cbs.jsonl")}):
    s = [r for r in rows("e53_classb_construct_tas_cbs.jsonl") if (r["k"], r["plan"], r["arm"]) == r0]
    print(r0, "v/cfg max %.2f, v/plan max %.3f" % (max(r["v_over_cfg"] for r in s), max(r["v_over_plan"] for r in s)))

head("Fail-stop construction (e44_failure_construct_*)")
for arch in ("tas_sp", "tas_cbs"):
    s = rows(f"e44_failure_construct_{arch}.jsonl")
    for arm in ("nosep", "certified", "drain"):
        a = [r for r in s if r["arm"] == arm]
        print(arch, arm, "v/cfg max %.2f" % max(r["v_over_config_bound"] for r in a),
              "Delta %.0f ms drain %.0f ms plan bound %.1f ms (%.0fx cfg)" % (a[0]["Delta_ms"], a[0]["drain_ms"],
              a[0]["v_plan_bound_us"] / 1e3, a[0]["v_plan_bound_us"] / a[0]["v_config_bound_us"]))

head("Table 'Transitions in INET'")
for arch in ARCHS:
    c = [r for r in rows(f"e15_baselines_{arch}.jsonl") if r["arm"] == "certified"]
    D = [r["Delta_ms"] for r in c]
    pr = rows(f"e43_pp_restore_{arch}.jsonl")
    print(arch, "restoration runs", len(c), "Delta med/max %.1f/%.1f" % (st.median(D), max(D)),
          "per-packet max %.2f" % max(r["pp_max_over_union_bound"] for r in pr))
    rec = [r for t in (0, 10, 50) for r in rows(f"e50_tinst{t}_{arch}.jsonl")]
    print(arch, "recovery per-packet max over T_inst 0/10/50: %.2f" % max(r["pp_max_over_union_bound"] for r in rec),
          "| every shedding link: %.2f over %d links" % (max(r["pp_max_over_union_bound"] for r in rows(f"e54_recovery_all_{arch}.jsonl")),
                                                      len(rows(f"e54_recovery_all_{arch}.jsonl"))))
    e16 = rows(f"e16_recovery_fail_{arch}.jsonl")
    print(arch, "re-admitted flows over the 18 failures:",
          sum(r["readmitted"] for r in e16 if r["arm"] == "certified" and not r["sync"] and r["regulator"] == "per-flow"),
          "| median interruption without separation %.1f ms"
          % st.median(r["outage_median_ms"] for r in e16 if r["arm"] == "nosep" and r.get("outage_median_ms") is not None))
    se = [r["settle_ms"] for r in rows(f"e50cor_settle_f12-60_sizes8-12_{arch}.jsonl")]
    print(arch, "emergency-ready after the last step: median %.2f, max %.2f ms" % (st.median(se), max(se)))
    sf = rows(f"e42_second_failure_{arch}.jsonl")
    print(arch, "second failure: emergency phase, max delay / bound %.2f" % max(r["emergency"]["max_over_bound"] for r in sf))
    bi = rows(f"e49_benchmark/inet_{arch}.jsonl")
    bp = rows(f"e49_benchmark_cor/plan_{arch}.jsonl")
    print(arch, "benchmark: runs", len(bi), "per-packet max %.2f" % max(r["pp_max_over_union_bound"] for r in bi),
          "| Delta %.1f to %.1f ms, emergency-ready max %.1f ms" % (min(r["Delta_ms"] for r in bp), max(r["Delta_ms"] for r in bp),
                                                            max(r["settle_emergency_ms"] for r in bp)))
print("Interruption medians and the T_inst rows: python3 experiments/e50_summary.py")

head("Cost of the plan check (results/r8net/e46_plan_check_*_f12-60.jsonl, no headroom)")
for arch in ("tas_sp", "tas_cbs"):
    s = [r for r in rows(f"r8net/e46_plan_check_{arch}_f12-60.jsonl") if r["affected"] > 0]
    s0 = [r for r in s if r["headroom"] == 0.0]
    aff = sum(r["affected"] for r in s0)
    print(arch, "failures", len(s0), "rejected", sum(not r["union_fb_passes_plan"] for r in s0),
          "shed per-config %d of %d, plan check adds %d (%.1f%% of affected)" % (sum(r["shed_union"] for r in s0), aff,
          sum(r["shed_plan"] - r["shed_union"] for r in s0), 100 * sum(r["shed_plan"] - r["shed_union"] for r in s0) / aff),
          "| plan/union bound max %.4f (all headrooms)" % max(r["ratio_max"] for r in s))
for arch in ARCHS:
    s = [r for r in rows(f"e54_population_{arch}_f60.jsonl") if r["kind"] == "link"]
    print(arch, "shedding links whose plan with repair passes the check: %d of %d" % (sum(r["plan_passes"] for r in s), len(s)))

head("Computation time (e63_compute_*, e65_table_time, e6_costs_s50_*)")
for arch in ARCHS:
    s = [r for r in rows(f"e63_compute_{arch}.jsonl") if r["switches"] == 50]
    print(arch, "50 switches: admission median per seed (ms)", [round(r["certify_ms"]) for r in s],
          "| table ESTIMATE (median entry x links, min)", [round(r["table_estimate_s"] / 60, 1) for r in s],
          "| largest median of entry/plan/check/repair %.1f s" % max(max(r[k] for r in s) for k in
                                                                ("fallback_entry_median_s", "plan_median_s", "check_median_s", "repair_median_s")))
    m = rows(f"e6_costs_s50_{arch}.json")
    print(arch, "50 switches: MEASURED full table (min)", [round(r["table_total_s"] / 60, 1) for r in m])
    t = [r for r in rows("e65_table_time.jsonl") if r["arch"] == arch]
    print(arch, "8/12-switch recovery rings: full table %.1f to %.1f s" % (min(r["table_s"] for r in t), max(r["table_s"] for r in t)))

head("Separation on restoration plans (e9d, e9e) and load sweep (e57)")
for arch, sfx in (("tas_sp", ""), ("tas_cbs", "_v2")):
    d = rows(f"e9d_plan_pessimism_{arch}{sfx}.jsonl")
    e = rows(f"e9e_drain_vs_delta_{arch}{sfx}.jsonl")
    print(arch, "plans", len(d), "all planned", all(r["plan"] for r in d), "stopped %.0f%%" % (100 * sum(r["stopped"] for r in d) / sum(r["moving"] for r in d)),
          "| Delta max %.1f ms, Delta/drain median %.1f" % (max(r["Delta_ms"] for r in e), st.median(r["Delta_ms"] / r["drain_ms"] for r in e)))
e = rows("e9e_drain_vs_delta_tas_ats.jsonl")
print("tas_ats plans", len(e), "Delta median with Lambda' %.1f ms" % st.median(r["Delta_ms"] for r in e),
      "| with Lambda (e9b, eta 1%%) %.1f ms" % rows("e9b_eta_sweep_tas_ats.json")["0.01"]["global_median_ms"])
print("e57 (arch topo rate: link utilization max, median and max Delta/drain, median and max Delta ms):")
for f in sorted(glob.glob(str(R / "e57" / "e57_*.jsonl"))):
    s = [json.loads(l) for l in open(f)]
    net = [r for r in s if r["kind"] == "net"][0]
    L = [r for r in s if r["kind"] == "link" and r.get("Delta_ms") and r.get("drain_ms")]
    q = [r["Delta_ms"] / r["drain_ms"] for r in L]
    print("  %-26s util %.2f  ratio %.1f / %.1f  Delta %.1f / %.1f" % (Path(f).stem[4:], net["util_max"], st.median(q), max(q),
          st.median(r["Delta_ms"] for r in L), max(r["Delta_ms"] for r in L)))

head("Successive plans (e61_alternate_*, 200 plans x 10 failures)")
for arch in ARCHS:
    s = rows(f"e61_alternate_{arch}.jsonl")
    print(arch, "plans", len(s), "all pass", all(r["status"] == "ok" for r in s),
          "final-state bound over own, max %.4f" % max(r["final_over_own_max"] or 1 for r in s))

head("Repair, greedy with K = 4 (e12_engine_k4_*)")


def share(files, keep=lambda r: True):
    s = [r for f in files for r in rows(f) if keep(r)]
    return len(s), sum(r["greedy"] for r in s) / sum(r["shed_value"] for r in s)


cbs0 = [Path(f).name for f in glob.glob(str(R / "e12_engine_k4_tas_cbs_v2_n*.jsonl"))]
cbs1 = [Path(f).name for f in glob.glob(str(R / "e12_engine_k4_tas_cbs_h0.1_v2_n*.jsonl"))]
sp0 = [r for r in rows("e12_engine_k4_tas_sp.jsonl") if r["n"] == 8] + rows("e12_engine_k4_tas_sp_r12s01.jsonl") + rows("e12_engine_k4_tas_sp_r12s23.jsonl")
print("tas_cbs headroom 0: %d failures, %.1f%%" % (lambda n, x: (n, 100 * x))(*share(cbs0)))
print("tas_cbs headroom 0.1: %d failures, %.1f%%" % (lambda n, x: (n, 100 * x))(*share(cbs1)))
print("tas_sp headroom 0: %d failures, %.1f%%" % (len(sp0), 100 * sum(r["greedy"] for r in sp0) / sum(r["shed_value"] for r in sp0)))
print("tas_sp headroom 0.1: %d failures, %.1f%%" % (lambda n, x: (n, 100 * x))(*share(["e12_engine_k4_tas_sp_h0.1.jsonl"])))
print("tas_ats headroom 0 / 0.1: %d / %d failures, %.1f%% / %.1f%%" % (share(["e12_engine_k4_tas_ats.jsonl"])[0], share(["e12_engine_k4_tas_ats_h0.1.jsonl"])[0],
      100 * share(["e12_engine_k4_tas_ats.jsonl"])[1], 100 * share(["e12_engine_k4_tas_ats_h0.1.jsonl"])[1]))

head("Separation against path length (e48_delta_sensitivity.jsonl)")
for r in rows("e48_delta_sensitivity.jsonl"):
    if r["arch"] != "tas_ats" and r["N"] in (4, 16) or r["arch"] == "tas_ats" and r["eta"] in (0.01, 0.05) and r["N"] in (4, 16):
        print(r["arch"], "N", r["N"], "eta", r["eta"], "Delta %.1f ms" % r["Delta_ms"])

head("TAS+ATS rate slack (e9c_tradeoff_tas_ats.json) and the no-slack corollary (e21_histmax_tas_ats.jsonl, 10% headroom)")
for r in rows("e9c_tradeoff_tas_ats.json")["rows"]:
    if r["eta"] in (0.001, 0.01):
        print("eta", r["eta"], "cost median %.1f%%, plan median %.0f ms" % (r["cost_median_pct"], r["plan_median_ms"]))
h = [r for r in rows("e21_histmax_tas_ats.jsonl") if r["headroom"] == 0.1]
print("no slack: plans %d, Delta median %.2f ms, inflation max %.2f" % (len(h), st.median(r["Delta_histmax_ms"] for r in h if r.get("Delta_histmax_ms")),
      max(r["inflation_max"] for r in h if r.get("inflation_max"))))

head("TAS+ATS probe, Fig. e10_memory (e10c_sweep_tas_ats.jsonl, 6 switches, bursts of 20 frames)")
for r in rows("e10c_sweep_tas_ats.jsonl") + rows("e10c_sweep_tas_sp.jsonl"):
    if r["switches"] == 6 and r["k"] == 20:
        print(r["arch"], "eta", r["eta"], "over regime bound %.2f, over two-regime bound %.2f, regime bound %.0f us"
              % (r["max_over_regime_bound"], r["max_over_union_bound"], r["bound_regime_us"]))
