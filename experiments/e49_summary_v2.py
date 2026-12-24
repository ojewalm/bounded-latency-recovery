"""E49 summary v2: as e49_summary.py for TAS+SP, TAS+CBS and TAS+ATS (graded
rates eta = 1% per hop, interleaved regulators grouped per reception port and
class), plus the mapping parameters and per-class acceptance. Writes
results/e49_benchmark/summary_v2.json and summary_v2.txt (summary.txt and
summary.json are left as they are). Run with python -I (reads the untrusted
benchmark as text only, through e49_parse)."""
import json, statistics as st, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from e49_model import CLS, CYCLE, LMAX, build
OUT = Path(__file__).resolve().parents[1] / "results" / "e49_benchmark"
ARCHS = ("tas_sp", "tas_cbs", "tas_ats")
summ, lines = {}, []
P_ = lambda *x: lines.append(" ".join(str(v) for v in x))

net, G, cand, streams = build("tas_ats")
w = sorted(net.tas_win.values()); pos = [v for v in w if v > 0]
mm = lambda xs: [round(min(xs) * 1e6, 3), round(st.median(xs) * 1e6, 3), round(max(xs) * 1e6, 3)]
mapping = {"tas_cycle_us": CYCLE * 1e6, "directed_ports": len(w),
           "tc7_closed_window_us_min_med_max_all_ports": mm(w),
           "ports_with_tc7_window": len(pos), "tc7_closed_window_us_min_med_max_nonzero": mm(pos),
           "guard_band_frame_bits": LMAX, "guard_band_us": LMAX / 1e9 * 1e6,
           "closed_plus_guard_us_min_med_max": mm([v + LMAX / 1e9 for v in w]),
           "idle_slopes": {"tas_cbs": "class A 0.5 c, class B 0.25 c (c = 1 Gb/s), every port",
                           "tas_sp": "none", "tas_ats": "none (strict priority); ATS regulators at reserved rate graded by eta = 0.01 per hop"},
           "class_map": {f"TC{k}": v for k, v in sorted(CLS.items(), reverse=True)},
           "deadlines": "class A (TC6, TC5): period P; class B (TC4, TC3, TC2): 2P",
           "frame_convention": "maxFrameSize S bytes = tagged Ethernet frame incl. header and FCS; wire bits L = (S + 20) * 8 (preamble, SFD, IFG); one frame per period, LB (r = L/P, b = L), minFrameSize ignored",
           "tc7": "not admitted/simulated; per-port closed window = sum of TC7 frame times crossing the port, max over nominal routing and every single switch-to-switch failure"}
summ["mapping"] = mapping
P_("== Mapping parameters"); P_(json.dumps(mapping, indent=1))

P_("\n== Per-class acceptance (admitted / candidates)")
P_("arch     " + "  ".join(f"TC{k}" for k in (6, 5, 4, 3, 2)) + "  total")
for arch in ARCHS:
    adm = json.loads((OUT / f"admit_{arch}.json").read_text())[0]
    pt = adm["per_tc_total_admitted"]
    P_(f"{arch:8s} " + "  ".join(f"{pt[str(k)][1]}/{pt[str(k)][0]}" for k in (6, 5, 4, 3, 2)) + f"  {adm['admitted']}/{adm['candidates']}")

for arch in ARCHS:
    adm = json.loads((OUT / f"admit_{arch}.json").read_text())[0]
    Pl = [json.loads(l) for l in open(OUT / f"plan_{arch}.jsonl")]
    sw = {tuple(r["edge"]): r for r in Pl if r["kind"] == "switch-switch"}
    es = [r for r in Pl if r["kind"] == "end-station"]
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
         "es_links": len(es), "es_affected_admitted": sum(r["affected_admitted"] for r in es),
         "per_link": {f"{e[0]}-{e[1]}": {k: r[k] for k in ("affected", "rerouted", "shed", "union_only_shed", "plan_check_rejects_union_fallback", "Delta_ms", "drain_wait_ms")}
                      for e, r in sorted(sw.items())}}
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
    P_(f"\n== {arch}"); P_(json.dumps(s, indent=1))
(OUT / "summary_v2.json").write_text(json.dumps(summ, indent=1))
(OUT / "summary_v2.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
