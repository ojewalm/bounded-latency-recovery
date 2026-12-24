"""Tables of fork A's per-architecture reruns -> docs/arch_results_A.md."""
import collections, glob, json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"
out = ["# Per-architecture reruns, part A (soundness and regulator memory)", ""]


def jl(p):
    p = Path(p)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


# E1
out += ["## E1 soundness of installed states (sim 1 s; rings 8x60 seeds 0-4, 20x200 seeds 0-1, zonal 6+2 seeds 0-2; random and synchronised phases)", "",
        "| arch | regulators | runs | flow-run pairs | over bound | max ratio | files |", "|---|---|---|---|---|---|---|"]
agg = collections.defaultdict(lambda: [0, 0, 0, 0.0])
for f in glob.glob(str(R / "e1_*tas_*/e1.json")):
    if "sim-time-limit = 1.0s" not in open(f.replace("e1.json", "omnetpp.ini")).read():
        continue
    d = json.load(open(f)); arch = "tas_" + f.split("_tas_")[1].split("/")[0]
    k = (arch, "IR (port groups)" if "irport" in f else ("per-flow" if arch == "tas_ats" else "none"))
    a = agg[k]; a[0] += 1; a[1] += sum(1 for r in d["rows"] if r["count"]); a[2] += d["summary"]["bound_violations"]
    a[3] = max(a[3], d["summary"]["max_over_bound_max"] or 0)
for k, v in sorted(agg.items()):
    out.append(f"| {k[0]} | {k[1]} | {v[0]} | {v[1]} | {v[2]} | {v[3]:.3f} | results/e1_*_{k[0]}/e1.json |")
# E10
out += ["", "## E10 probe (4-switch line, three regimes, bursts of 20 frames)", "",
        "| arch | regulator | eta | graded | regimes apart (ms) | max delay per regime (us) | bound per regime (us) | max / regime bound | plan bound (us) | max / plan bound |",
        "|---|---|---|---|---|---|---|---|---|---|"]
for f in sorted(glob.glob(str(R / "e10" / "*_tas_*" / "summary.json"))):
    r = json.load(open(f))
    out.append(f"| {r['arch']} | {r['regulator']} | {r['eta']} | {r['graded']} | {r['delta_s'] * 1e3:g} | "
               f"{', '.join(str(v) for v in r['max_delay_us'].values())} | {', '.join(str(v) for v in r['bound_regime_us'].values())} | "
               f"{r['max_over_bound']} | {r['bound_plan_us']} | {r['max_over_plan_bound']} |")
# E27 / E10b
out += ["", "## E10b/E27 probe sweep (lines of 4-10 switches, bursts 5-40 frames, regimes 20 ms apart)", "",
        "| arch | regulator | eta | runs | over regime bound | over union bound | max / union | over plan bound | max / plan | file |", "|---|---|---|---|---|---|---|---|---|---|"]
for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    rows = jl(R / f"e27_probe_sweep_{arch}.jsonl")
    for key in sorted({(r["regulator"], r["eta"]) for r in rows}):
        v = [r for r in rows if (r["regulator"], r["eta"]) == key]
        out.append(f"| {arch} | {key[0]} | {key[1]} | {len(v)} | {sum(r['max_over_regime_bound'] > 1 for r in v)} | "
                   f"{sum(r['max_over_union_bound'] > 1 for r in v)} | {max(r['max_over_union_bound'] for r in v):.3f} | "
                   f"{sum(r['max_over_plan_bound'] > 1 for r in v)} | {max(r['max_over_plan_bound'] for r in v):.3f} | results/e27_probe_sweep_{arch}.jsonl |")
# long probes
out += ["", "## Long probe lines (bursts of 40 frames, regimes 20 ms apart)", "",
        "| arch | switches | regulator | eta | regime bound (us) | union bound (us) | plan bound (us) | max delay (us) | max / regime | max / union | max / plan |",
        "|---|---|---|---|---|---|---|---|---|---|---|"]
for arch in ("tas_ats", "tas_sp", "tas_cbs"):
    for r in jl(R / f"e27_probe_long_{arch}.jsonl"):
        out.append(f"| {arch} | {r['switches']} | {r['regulator']} | {r['eta']} | {r['bound_regime_us']} | {r['bound_union_us']} | {r['bound_plan_us']} | "
                   f"{max(r['max_delay_us'])} | {r['max_over_regime_bound']} | {r['max_over_union_bound']} | {r['max_over_plan_bound']} |")
# E36
out += ["", "## E36 separation of the probe (eta 1% where regulators exist)", "", "| arch | Delta with Lambda (ms) | Delta refined (ms) | D (us) |", "|---|---|---|---|"]
for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    p = R / f"e36_probe_delta_{arch}.json"
    if p.exists():
        r = json.loads(p.read_text())
        out.append(f"| {arch} | {r['Delta_Lambda_ms']:.2f} | {r['Delta_refined_ms']:.2f} | {r['D_us']:.0f} |")
# E41
out += ["", "## E41 flow p (1% slack) behind flow g (no slack)", "",
        "| arch | arm | k | regimes apart (ms) | p max / regime bound | p max / union bound | p max / plan bound |", "|---|---|---|---|---|---|---|"]
for f in sorted(glob.glob(str(R / "e41" / "*_tas_*" / "summary.json"))):
    r = json.load(open(f))
    out.append(f"| {r['arch']} | {r['arm']} | {r['k']} | {r['delta_s'] * 1e3:g} | {r['p_max_over_bound']} | {r.get('p_max_over_union')} | {r.get('p_max_over_plan_bound')} |")
# E11 / E13
for name, sub in (("E11 random start/stop steps (12-switch ring, 16 steps 20 ms apart)", "e11"),
                  ("E13 random start/stop and slope steps (tas_cbs only)", "e13")):
    out += ["", f"## {name}", "", "| arch | arm | runs | packets | over stand-alone union bound | max / union | over plan bound | max / plan | deadline misses | max Delta (ms) |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    rows = [json.load(open(f)) for f in glob.glob(str(R / sub / "*_tas_*" / "summary.json"))]
    for key in sorted({(r["arch"], "graded 1%" if "graded" in r["tag"] else "no slack") for r in rows}):
        v = [r for r in rows if (r["arch"], "graded 1%" if "graded" in r["tag"] else "no slack") == key]
        out.append(f"| {key[0]} | {key[1]} | {len(v)} | {sum(r['packets'] for r in v)} | {sum(r['violations_of_union_bound'] for r in v)} | "
                   f"{max(r['max_delay_over_bound'] for r in v):.3f} | {sum(r['violations_of_plan_bound'] for r in v)} | "
                   f"{max(r['max_delay_over_plan_bound'] for r in v):.3f} | {sum(r['deadline_misses'] for r in v)} | {max(r['Delta_ms'] for r in v):.2f} |")
# E25
out += ["", "## E25 adversarial search over phases and step spacing (30 iterations per chain)", "",
        "| arch | chain | best max / config bound | best max / union bound | over config | over union |", "|---|---|---|---|---|---|"]
for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    for r in jl(R / f"e25_adversarial_{arch}.jsonl"):
        out.append(f"| {arch} | {r['chain']} | {r['best_cfg']} | {r['best_union']} | {r['over_config_bound']} | {r['over_union_bound']} |")
(ROOT / "docs" / "arch_results_A.md").write_text("\n".join(out) + "\n")
print("\n".join(out))
