"""Summarise E50 (installation-time sensitivity of the recovery, Table 1 scenarios).
Inputs: results/e50_tinst<T>_<arch>.jsonl (T = 0, 10, 50 ms; certified arm), and,
for comparison, the stored E31 runs results/e31_install_<arch>.jsonl (T = 1, 5 ms).
Settling: E34 analysis on the E16 networks (T_inst = 0, see below) plus T_inst, since the successive-plans condition measures from
tau' = t_last + T_inst.
Interruption model: T_det + T_look + Delta + 2 T_inst (worst case; the restart of
a flow is applied at a uniform time in [t_2, t_2 + T_inst], t_2 = t_1 + Delta + T_inst)."""
import json, statistics as st
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"
ARCHS = ("tas_sp", "tas_cbs", "tas_ats")


def load(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def f(x, n=2):
    return "-" if x is None else f"{x:.{n}f}"


# 8-switch incidents: results/e34_settle_<arch>.jsonl (same networks; e50_settle.py reproduces them);
# 12-switch incidents: e50_settle.py --sizes 12, with 60 flows as in E16 (E34 used 100)
# The paper uses e50_settle.py on 8- and 12-switch rings with 60 flows (results/e50cor_*).
settle = {a: [r["settle_ms"] for r in load(R / f"e50cor_settle_f12-60_sizes8-12_{a}.jsonl")] for a in ARCHS}
hdr = ("| arch | T_inst ms | runs | failures | interruption median / max ms | model 1+Delta+2T: median per run (max) ms "
       "| med interr. - (1+Delta+T): median | max interr. over model | settling median ms | ratio max (window) | ratio max (run) "
       "| per packet: union / deadline | misses (run/window) | Delta median ms |")
out = [hdr, "|" + "---|" * hdr.count("|")[:-1] if False else "|" + "|".join(["---"] * (hdr.count("|") - 1)) + "|"]
for a in ARCHS:
    srcs = [(0.0, R / f"e50_tinst0_{a}.jsonl"), (1.0, R / f"e31_install_{a}.jsonl"), (5.0, R / f"e31_install_{a}.jsonl"),
            (10.0, R / f"e50_tinst10_{a}.jsonl"), (50.0, R / f"e50_tinst50_{a}.jsonl")]
    for ti, p in srcs:
        v = [r for r in load(p) if abs(r["tinst_ms"] - ti) < 1e-9 and r["arm"] == "certified"]
        if not v:
            continue
        fails = {(r["switches"], r["seed"], tuple(r["edge"])) for r in v}
        om = [r["outage_median_ms"] for r in v if r["outage_median_ms"] is not None]
        ox = [r["outage_max_ms"] for r in v if r["outage_max_ms"] is not None]
        model = [r["tdet_ms"] + r["Delta_ms"] + 2 * ti for r in v]
        res_med = [r["outage_median_ms"] - (r["tdet_ms"] + r["Delta_ms"] + ti) for r in v if r["outage_median_ms"] is not None]
        over = [r["outage_max_ms"] / (r["tdet_ms"] + r["Delta_ms"] + 2 * ti) for r in v if r["outage_max_ms"] is not None]
        pp = [r for r in v if "pp_max_over_union_bound" in r]
        sm = st.median(settle[a]) + ti if settle[a] else None
        out.append(f"| {a} | {ti:g}{'' if 'e50' in p.name else ' (E31)'} | {len(v)} | {len(fails)} | {f(st.median(om))} / {f(max(ox))} | "
                   f"{f(st.median(model))} ({f(max(model))}) | {f(st.median(res_med))} | {f(max(over))} | {f(sm)} | "
                   f"{f(max(r['window_max_over_bound'] for r in v), 3)} | {f(max(r['max_over_bound'] for r in v), 3)} | "
                   f"{f(max(r['pp_max_over_union_bound'] for r in pp), 3) if pp else '-'} / {f(max(r['pp_max_over_deadline'] for r in pp), 3) if pp else '-'} | "
                   f"{sum(r['misses'] for r in v)}/{sum(r['window_misses'] for r in v)} | {f(st.median(r['Delta_ms'] for r in v))} |")
for a in ARCHS:
    if settle[a]:
        out.append(f"\nsettle {a} (T_inst=0, 60 flows on 8- and 12-switch rings): incidents {len(settle[a])}, median {st.median(settle[a]):.2f}, max {max(settle[a]):.2f} ms")
print("\n".join(out))
