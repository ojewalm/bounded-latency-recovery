"""E49 summary: per architecture, the plan results (switch-to-switch links)
and the INET runs, grouped by T_inst. Prints a table and writes
results/e49_benchmark/summary.json."""
import json, statistics as st, sys
from pathlib import Path
OUT = Path(__file__).resolve().parents[1] / "results" / "e49_benchmark"
summ = {}
for arch in ("tas_cbs", "tas_sp"):
    adm = json.loads((OUT / f"admit_{arch}.json").read_text())[0]
    P = [json.loads(l) for l in open(OUT / f"plan_{arch}.jsonl")]
    sw = {tuple(r["edge"]): r for r in P if r["kind"] == "switch-switch"}
    es = [r for r in P if r["kind"] == "end-station"]
    I = [json.loads(l) for l in open(OUT / f"inet_{arch}.jsonl")] if (OUT / f"inet_{arch}.jsonl").exists() else []
    s = {"admitted": adm["admitted"], "candidates": adm["candidates"], "per_tc_total_admitted": adm["per_tc_total_admitted"],
         "ss_links": len(sw), "affected": sum(r["affected"] for r in sw.values()),
         "rerouted": sum(r["rerouted"] for r in sw.values()), "shed": sum(r["shed"] for r in sw.values()),
         "union_only_shed": sum(r["union_only_shed"] for r in sw.values()),
         "plan_check_rejects_union_fallback": sum(r["plan_check_rejects_union_fallback"] for r in sw.values()),
         "plans_certified": sum(r["plan_ok"] for r in sw.values()),
         "Delta_ms_min_med_max": [min(r["Delta_ms"] for r in sw.values()), st.median(r["Delta_ms"] for r in sw.values()), max(r["Delta_ms"] for r in sw.values())],
         "drain_ms_max": max(r["drain_wait_ms"] for r in sw.values()),
         "plan_over_single_max": max(r["plan_over_single_max"] for r in sw.values()),
         "settle_emergency_ms_med_max": [st.median(r["settle_emergency_ms"] for r in sw.values()), max(r["settle_emergency_ms"] for r in sw.values())],
         "es_links": len(es), "es_affected_admitted": sum(r["affected_admitted"] for r in es)}
    for ti in sorted({r["tinst_ms"] for r in I}):
        R = [r for r in I if r["tinst_ms"] == ti]
        s[f"inet_ti{ti:g}"] = {
            "runs": len(R), "max_over_plan_bound": max(r["max_over_plan_bound"] for r in R),
            "over_plan_bound": sum(r["over_plan_bound"] for r in R),
            "window_max_over_plan_bound": max(r["window_max_over_plan_bound"] for r in R),
            "pp_max_over_union_bound": max(r["pp_max_over_union_bound"] for r in R),
            "pp_over_union_bound": sum(r["pp_over_union_bound"] for r in R),
            "pp_max_over_deadline": max(r["pp_max_over_deadline"] for r in R),
            "pp_packets": sum(r["pp_packets"] for r in R), "pp_flow_not_in_union": sum(r["pp_flow_not_in_union"] for r in R),
            "misses": sum(r["misses"] for r in R), "max_over_deadline": max(r["max_over_deadline"] for r in R),
            "rerouted_after_restart_max_over_Y_alone": max((r["rerouted_after_restart_max_over_Y_alone"] or 0) for r in R),
            "outage_ms_median_of_run_medians": st.median(r["outage_median_ms"] for r in R if r["outage_median_ms"] is not None) if any(r["outage_median_ms"] for r in R) else None,
            "outage_ms_max": max((r["outage_max_ms"] or 0) for r in R),
            "interruption_analytic_ms_median": st.median(r["interruption_analytic_ms"] for r in R)}
    summ[arch] = s
    print(arch, json.dumps(s, indent=1))
(OUT / "summary.json").write_text(json.dumps(summ, indent=1))
