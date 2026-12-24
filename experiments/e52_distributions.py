"""E52: distributions behind Table 1 (no new simulation).

(i) Interruption per rerouted flow, recovery runs of Table 1 (E16 scenarios,
certified arm, --fail, T_det + T_look = 1 ms) at T_inst = 0, 10, 50 ms: the
rows of results/e50_tinst<T>_<arch>.jsonl and their stored INET runs
(T_inst = 0: results/e16, TAS+CBS results/std_e16; T_inst > 0: results/e50).
Interruption of a flow = largest gap between consecutive arrivals at its sink
that ends after the cut t_fail = t_1 - T_det - T_look (as e16_recovery_inet.py),
for the flows that the scenario restarts on a new version in the step
(start, rerouted flows), i.e. affected and not shed. The rerouted flows are
read from scenario.xml: streams whose encoder entry moves to a fresh VLAN
(1000..3999) within [t_2, t_2 + T_inst + Delta/2], t_2 = t_1 + Delta + T_inst.
Each flow is also annotated with its source period (productionInterval of its
UdpSourceApp), its packets' delays before the cut and after the restart, and
the decomposition gap = (restart of the source) - (last arrival before the
gap) + (first delay after the restart).
(ii) Per-packet ratio delay / bound of the union U(sigma): from
results/e52/pp_<kind>_<arch>.npz (e52_ppdump.py).

usage: python experiments/e52_distributions.py
Outputs: results/e52/interruption_flows.jsonl, results/e52/summary.txt,
results/e52/summary.json, figures/e52_interruption.pdf,
figures/e52_interruption_ats.pdf."""
import json, re
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"
OUT = R / "e52"
OUT.mkdir(parents=True, exist_ok=True)
ARCHS = ("tas_sp", "tas_cbs", "tas_ats")
NAME = {"tas_sp": "TAS+SP", "tas_cbs": "TAS+CBS", "tas_ats": "TAS+ATS"}
WD0 = {"tas_sp": "e16", "tas_cbs": "std_e16", "tas_ats": "e16"}
T0, TDET = 0.05, 1e-3


def rundir(r, ti):
    arch = r["arch"]
    root = WD0[arch] if ti == 0 else "e50"
    reg = "ir" if r["regulator"] == "interleaved" else "pf"
    tag = (f"{root}_s{r['switches']}_seed{r['seed']}_{r['edge'][0]}-{r['edge'][1]}_{reg}{'_sync' if r['sync'] else ''}"
           f"{f'_ti{ti:g}' if ti else ''}_{arch}_certified")
    return R / root / tag


def restarted(wd, t2_lo, t2_hi):
    """Streams moved to a fresh VLAN in [t2_lo, t2_hi], from scenario.xml; and every stop time."""
    sc = (wd / "scenario.xml").read_text()
    first = {}
    for t, mod, val in re.findall(r"<at t='([\d.]+)s'><set-param module='\S+?\.(\w+)\.bridging\.streamCoder\.encoder' par='mapping' value='(.*?)'/>", sc):
        for s, v in re.findall(r'stream: "([^"]+)", pcp: \d+, vlan: (\d+)', val):
            if 1000 <= int(v) < 4000 and s not in first:
                first[s] = float(t)
    return {s: t for s, t in first.items() if t2_lo - 2e-6 <= t <= t2_hi}


def load_vec(wd):
    ini = (wd / "omnetpp.ini").read_text()
    names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    period = {}
    for h, i, iv in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.source\.productionInterval = ([\d.]+)ns', ini, re.M):
        n = names.get((h, int(i)))
        if n:
            period[n] = float(iv) * 1e-9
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
    return arr, period


def interruption_rows():
    rows = []
    for ti in (0, 10, 50):
        for arch in ARCHS:
            for r in (json.loads(l) for l in open(R / f"e50_tinst{ti}_{arch}.jsonl")):
                wd = rundir(r, ti)
                D = r["Delta_ms"] * 1e-3
                tin = ti * 1e-3
                t2 = T0 + D + tin
                rs = restarted(wd, t2, t2 + tin + D / 2)
                arr, period = load_vec(wd)
                tf = T0 - TDET
                exp_n = r["affected"] - r["shed"]
                got = []
                for k, t_rs in sorted(rs.items()):
                    k0 = k.split("~")[0]
                    pts = sorted(arr.get(k0, []))
                    ts = [t for t, _ in pts]
                    if not ts or ts[0] > tf:
                        continue
                    gaps = [(y - x, i) for i, (x, y) in enumerate(zip(ts, ts[1:])) if y > tf]
                    if not gaps:
                        continue
                    g, i = max(gaps)
                    (ta, da), (tb, db) = pts[i], pts[i + 1]
                    got.append({"arch": arch, "tinst_ms": ti, "switches": r["switches"], "seed": r["seed"], "edge": r["edge"],
                                "sync": r["sync"], "regulator": r["regulator"], "flow": k0, "Delta_ms": r["Delta_ms"],
                                "interruption_ms": g * 1e3, "period_ms": period.get(k0, float("nan")) * 1e3,
                                "restart_cmd_ms": (t_rs - tf) * 1e3,           # restart command after the cut
                                "last_before_ms": (ta - tf) * 1e3,             # last arrival before the gap, after the cut (<0: before)
                                "last_sent_ms": (ta - da - tf) * 1e3, "delay_before_us": da * 1e6,
                                "first_after_sent_ms": (tb - db - tf) * 1e3,   # sending time of the first packet after the gap
                                "delay_after_us": db * 1e6})
                if len(rs) != exp_n:
                    print("WARN restarted", len(rs), "expected", exp_n, wd.name)
                if r["outage_max_ms"] is not None and got:
                    mx = max(x["interruption_ms"] for x in got)
                    if abs(mx - r["outage_max_ms"]) > 1e-6:
                        print("WARN max mismatch", mx, r["outage_max_ms"], wd.name)
                rows += got
    return rows


def q(a, p):
    return float(np.quantile(np.asarray(a), p, method="inverted_cdf")) if len(a) else None


def main():
    rows = interruption_rows()
    with open(OUT / "interruption_flows.jsonl", "w") as fh:
        for x in rows:
            fh.write(json.dumps(x) + "\n")
    summ = {"interruption": {}, "per_packet": {}}
    lines = ["(i) Interruption per rerouted flow (ms), recovery runs of Table 1 (random and synchronous phases; TAS+ATS both regulators)",
             "arch | T_inst ms | flows (runs) | p50 | p90 | p99 | max | T_det+T_look+Delta median / max"]
    for arch in ARCHS:
        for ti in (0, 10, 50):
            v = [x for x in rows if x["arch"] == arch and x["tinst_ms"] == ti]
            I = [x["interruption_ms"] for x in v]
            runs = {(x["switches"], x["seed"], tuple(x["edge"]), x["sync"], x["regulator"]) for x in v}
            mod = [1 + x["Delta_ms"] for x in v]
            s = {"flows": len(I), "runs": len(runs), "p50": q(I, .5), "p90": q(I, .9), "p99": q(I, .99), "max": max(I),
                 "model_median": float(np.median(mod)), "model_max": max(mod)}
            summ["interruption"][f"{arch}_ti{ti}"] = s
            lines.append(f"{NAME[arch]} | {ti} | {s['flows']} ({s['runs']}) | {s['p50']:.2f} | {s['p90']:.2f} | {s['p99']:.2f} | {s['max']:.2f} | {s['model_median']:.2f} / {s['model_max']:.2f}")
    # gap decomposition at T_inst = 0
    lines += ["", "Decomposition at T_inst = 0 (times after the cut, ms). Model: gap = restart_cmd - last_before + wait for the next",
              "source release after the restart command (<= period) + delay of that packet. Largest 5 per arch:"]
    for arch in ARCHS:
        v = sorted([x for x in rows if x["arch"] == arch and x["tinst_ms"] == 0], key=lambda x: -x["interruption_ms"])
        for x in v[:5]:
            wait = x["first_after_sent_ms"] - x["restart_cmd_ms"]
            lines.append(f"  {NAME[arch]} s{x['switches']} seed{x['seed']} {x['edge']} sync={x['sync']} {x['regulator']} {x['flow']}: "
                         f"gap {x['interruption_ms']:.2f}, period {x['period_ms']:.2f}, Delta {x['Delta_ms']:.2f}, "
                         f"restart cmd {x['restart_cmd_ms']:.2f}, last arrival {x['last_before_ms']:.3f} (sent {x['last_sent_ms']:.3f}), "
                         f"first sent after restart +{wait:.3f}, its delay {x['delay_after_us']:.1f} us")
        ex = [x["interruption_ms"] - (x["restart_cmd_ms"] - x["last_before_ms"]) - (x["first_after_sent_ms"] - x["restart_cmd_ms"]) - x["delay_after_us"] * 1e-3 for x in v]
        over = [x["interruption_ms"] - (1 + x["Delta_ms"]) for x in v]
        okp = [x["interruption_ms"] <= 1 + x["Delta_ms"] + x["period_ms"] + x["delay_after_us"] * 1e-3 + 1e-6 for x in v]
        ok2 = [x["interruption_ms"] <= 1 + x["Delta_ms"] + 2 * x["period_ms"] + x["delay_after_us"] * 1e-3 + 1e-6 for x in v]
        notrs = [x for x in v if x["first_after_sent_ms"] - x["restart_cmd_ms"] > x["period_ms"] + 1e-6]
        wait_ok = [x["first_after_sent_ms"] - x["restart_cmd_ms"] <= x["period_ms"] + 1e-6 for x in v]
        lines.append(f"  {NAME[arch]}: identity residual max |.| {max(abs(e) for e in ex):.2e} ms; "
                     f"interruption - (T_det+T_look+Delta): median {np.median(over):.2f}, max {max(over):.2f} ms; "
                     f"flows with interruption <= 1+Delta+period+delay_after: {sum(okp)}/{len(okp)}, <= 1+Delta+2 period+delay_after: {sum(ok2)}/{len(ok2)}; "
                     f"largest gap not the restart gap (a later ordinary inter-arrival gap): {len(notrs)}; "
                     f"first release after restart within one period: {sum(wait_ok)}/{len(wait_ok)}; "
                     f"last arrival before the cut: {sum(x['last_before_ms'] <= 0 for x in v)}/{len(v)}")
        summ.setdefault("decomposition", {})[arch] = {"over_model_median_ms": float(np.median(over)), "over_model_max_ms": max(over),
                                                       "within_model_plus_period_plus_delay": [sum(okp), len(okp)],
                                                       "within_model_plus_2period_plus_delay": [sum(ok2), len(ok2)]}
    # (ii) per packet
    lines += ["", "(ii) Per-packet ratio delay / bound of the union U(sigma) (T_inst = 0)",
              "kind | arch | runs | packets | p50 | p99 | p99.9 | max"]
    for kind in ("restore", "recovery"):
        for arch in ARCHS:
            ps = [OUT / f"pp_{kind}_{arch}.npz"]
            if not ps[0].exists():
                ps = [p for p in sorted(OUT.glob(f"pp_{kind}_{arch}_part*.npz")) if not p.name.endswith(".partial.npz")]
                done = {p.name[:-4] for p in ps}
                part = [p for p in sorted(OUT.glob(f"pp_{kind}_{arch}_part*.partial.npz")) if p.name[:-12] not in done]
                ps += part                                              # parallel parts (e52_ppdump.py --part); partial = time-limited
            if not ps:
                lines.append(f"{kind} | {NAME[arch]} | missing"); continue
            zs = [np.load(p) for p in ps]
            a = np.concatenate([z[k] for z in zs for k in z.files])
            s = {"partial_parts": len(part) if not (OUT / f"pp_{kind}_{arch}.npz").exists() else 0, "runs": sum(len(z.files) for z in zs), "packets": int(a.size), "p50": q(a, .5), "p99": q(a, .99), "p999": q(a, .999), "max": float(a.max())}
            summ["per_packet"][f"{kind}_{arch}"] = s
            lines.append(f"{kind} | {NAME[arch]} | {s['runs']}{' (PARTIAL)' if s['partial_parts'] else ''} | {s['packets']} | {s['p50']:.3f} | {s['p99']:.3f} | {s['p999']:.3f} | {s['max']:.3f}")
    (OUT / "summary.txt").write_text("\n".join(lines) + "\n")
    (OUT / "summary.json").write_text(json.dumps(summ, indent=1))
    print("\n".join(lines))
    figure(rows)


def figure(rows):
    import matplotlib
    matplotlib.use("pdf")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 7, "font.family": "serif", "mathtext.fontset": "dejavuserif", "pdf.fonttype": 42, "axes.linewidth": 0.5,
                         "xtick.major.width": 0.5, "ytick.major.width": 0.5, "xtick.minor.width": 0.4,
                         "lines.linewidth": 1.0, "legend.frameon": False})
    style = {"tas_sp": ("-", "0.0"), "tas_cbs": ("--", "0.35"), "tas_ats": (":", "0.55")}
    for archs, path in ((("tas_sp", "tas_cbs"), ROOT / "figures" / "e52_interruption.pdf"),
                        (ARCHS, ROOT / "figures" / "e52_interruption_ats.pdf")):
        fig, ax = plt.subplots(figsize=(3.4, 2.0))
        for arch in archs:
            I = np.sort([x["interruption_ms"] for x in rows if x["arch"] == arch and x["tinst_ms"] == 0])
            y = np.arange(1, len(I) + 1) / len(I)
            ls, c = style[arch]
            ax.step(np.concatenate([[I[0]], I]), np.concatenate([[0], y]), where="post", ls=ls, color=c,
                    label=f"{NAME[arch]} ({len(I)})")
        ax.set_xscale("log")
        from matplotlib.ticker import FixedLocator, NullFormatter, NullLocator
        tk = [2, 3, 5, 10, 20] if len(archs) == 3 else [2, 3, 5, 10]
        ax.xaxis.set_major_locator(FixedLocator(tk)); ax.xaxis.set_minor_locator(NullLocator())
        ax.set_xticklabels([str(t) for t in tk]); ax.set_xlim(1.7, 20 if len(archs) == 3 else 10)
        ax.set_xlabel("Interruption (ms), $T_{\\mathrm{inst}} = 0$")
        ax.set_ylabel("Fraction of rerouted flows")
        ax.set_ylim(0, 1.02)
        ax.grid(True, which="major", lw=0.3, color="0.85")
        ax.legend(loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=len(archs), handlelength=1.8, columnspacing=0.8,
                  borderaxespad=0.2, fontsize=6.5)
        fig.tight_layout(pad=0.3)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path)
        plt.close(fig)
        print("wrote", path)


if __name__ == "__main__":
    main()
