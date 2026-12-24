"""E25: adversarial search for naive transitions. Hill climbing over the phase
of every source (fraction of its period) and the spacing of the steps, on an
E19 scenario (bursty flows admitted without headroom; restore or rebalance),
without slack. Objective: largest measured delay over the bound of the
configuration in force when the packet was sent (per-configuration
certification). The ratio to the step-union bound is recorded as well.
Starts from synchronised phases; each iteration re-samples the phases of a
random subset of flows (always including the current worst flow) and, with
probability 0.3, the step spacing."""
import argparse, json, random, re, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("--scenario", default="restore", choices=["restore", "rebalance"])
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--flows", type=int, default=80)
ap.add_argument("--regulator", default="interleaved")
ap.add_argument("--arm", default="naive", choices=["naive", "oneshot"])
ap.add_argument("--iters", type=int, default=30)
ap.add_argument("--out", default=str(ROOT / "results" / "e25_adversarial.jsonl"))
ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
a = ap.parse_args()
chain = f"e25_{a.scenario}_s{a.seed}_{a.arm}_{'ir' if a.regulator == 'interleaved' else 'pf'}" + ("" if a.arch == "cbs_ats" else f"_{a.arch}")
if a.arch != "cbs_ats" and a.out == str(ROOT / "results" / "e25_adversarial.jsonl"):
    a.out = str(ROOT / "results" / f"e25_adversarial_{a.arch}.jsonl")
work = ROOT / "results" / "e25"; work.mkdir(parents=True, exist_ok=True)
rng = random.Random(1000 + a.seed)
DTS = [0.1, 0.2, 0.5, 1.0, 2.0, 5.0]

def run(phases, dt):
    pf = work / f"{chain}_phases.json"; pf.write_text(json.dumps(phases))
    cmd = [sys.executable, str(ROOT / "experiments" / "e19_bursty_restore.py"), "--seed", str(a.seed), "--flows", str(a.flows),
           "--scenario", a.scenario, "--arm", a.arm, "--regulator", a.regulator, "--phases", str(pf), "--tag", chain,
           "--out", str(work / f"{chain}_runs.jsonl"), "--arch", a.arch]
    if a.arm == "naive":
        cmd += ["--dt-ms", str(dt)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if l.startswith("{")]
    if not line:
        raise RuntimeError(r.stdout[-2000:] + r.stderr[-2000:])
    return json.loads(line[-1])

# flows: names from a first run with synchronised phases
res = run({}, 1.0)
ini = (ROOT / "results" / "e19" / chain / "omnetpp.ini").read_text()
flows = sorted(set(re.findall(r'display-name = "(f\d+)"', ini)))
phases = {f: 0.0 for f in flows}; dt = 1.0
best = run(phases, dt); best_ph, best_dt = dict(phases), dt
hist = [best["max_over_config_bound"]]
for it in range(a.iters):
    ph = dict(best_ph); d = best_dt
    sub = rng.sample(flows, max(1, int(len(flows) * rng.choice([0.1, 0.2, 0.3]))))
    if best.get("worst_flow_cfg"):
        sub.append(best["worst_flow_cfg"])
    for f in sub:
        ph[f] = rng.random()
    if a.arm == "naive" and rng.random() < 0.3:
        d = rng.choice(DTS)
    r = run(ph, d)
    if r["max_over_config_bound"] > best["max_over_config_bound"]:
        best, best_ph, best_dt = r, ph, d
    hist.append(best["max_over_config_bound"])
    print(it, r["max_over_config_bound"], r["max_over_union_bound"], "best", best["max_over_config_bound"], flush=True)
row = {"arch": a.arch, "chain": chain, "scenario": a.scenario, "seed": a.seed, "arm": a.arm, "regulator": a.regulator, "runs": a.iters + 2,
       "start_cfg": hist[0], "best_cfg": best["max_over_config_bound"], "best_union": best["max_over_union_bound"],
       "best_dt_ms": best_dt, "over_config_bound": best["over_config_bound"], "over_union_bound": best["over_union_bound"],
       "moving": best["moving"], "flows": best["flows"], "packets": best["packets"], "history": hist}
(work / f"{chain}_best_phases.json").write_text(json.dumps({"phases": best_ph, "dt_ms": best_dt}))
print(json.dumps(row), flush=True)
with open(a.out, "a") as fh:
    fh.write(json.dumps(row) + "\n")
