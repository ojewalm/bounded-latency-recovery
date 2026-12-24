"""E14: how close can INET get to the certified bound? Black-box search over
source phases (every class-A source's first-frame offset and every best-effort
source's offset, best effort periodic) on the E1 network, maximising
max_f (measured max delay of f) / (bound of f). Random sampling, then
coordinate hill climbing. Writes results/e14/<tag>/search.jsonl."""
import argparse, json, random, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments")); sys.path.insert(0, str(ROOT / "src"))
from e1_bound_vs_inet import build, parse_sca, run_inet
from certnet.inet_export import export
from certnet.topology import M

ap = argparse.ArgumentParser()
ap.add_argument("--switches", type=int, default=4)
ap.add_argument("--flows", type=int, default=6)
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--random", type=int, default=40)
ap.add_argument("--climb", type=int, default=80)
ap.add_argument("--sim-time", type=float, default=0.2)
ap.add_argument("--init", choices=["random", "sync"], default="random", help="sync: first point has every offset 0")
a = ap.parse_args()
net, G, cert = build(a.switches, a.flows, a.seed, 100 * M)
tag = f"s{a.switches}_f{a.flows}_seed{a.seed}" + ("_sync" if a.init == "sync" else "")
wd = ROOT / "results" / "e14" / tag
export(net, wd, sim_time=a.sim_time, seed=a.seed, be_rate=100 * M, sync=True)
base = (wd / "omnetpp.ini").read_text()
# periods of each source app, from the exported ini
src = re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.source\.productionInterval = ([\d.]+)ns$', base, re.M)
period = {(h, int(k)): float(p) for h, k, p in src}
keys = sorted(period)
rng = random.Random(a.seed)

def run(x):
    ini = re.sub(r'^\*\.\S+?\.app\[\d+\]\.source\.initialProductionOffset = .*\n', "", base, flags=re.M)
    ini += "".join(f"*.{h}.app[{k}].source.initialProductionOffset = {x[(h, k)]:.3f}ns\n" for h, k in keys)
    (wd / "omnetpp.ini").write_text(ini)
    meas = parse_sca(run_inet(wd, a.sim_time), net)
    r = {n: meas[n]["max"] / cert.flow_bounds[n] for n in net.flows if n in meas and meas[n].get("count")}
    return max(r.values()), r

log = (wd / "search.jsonl").open("w")
best, bx, bres = -1.0, None, None
for it in range(a.random + a.climb):
    if it == 0 and a.init == "sync":
        x = {k: 0.0 for k in keys}
        phase = "sync"
    elif it < a.random or bx is None:
        x = {k: rng.uniform(0, period[k]) for k in keys}
        phase = "random"
    else:
        x = dict(bx)
        for k in rng.sample(keys, rng.choice([1, 2])):
            x[k] = (x[k] + rng.gauss(0, period[k] * (0.2 if rng.random() < 0.5 else 0.02))) % period[k]
        phase = "climb"
    v, res = run(x)
    if v > best:
        best, bx, bres = v, x, res
    log.write(json.dumps({"it": it, "phase": phase, "obj": v, "best": best, "per_flow": res}) + "\n"); log.flush()
    print(it, phase, round(v, 4), "best", round(best, 4), flush=True)
summary = {"tag": tag, "evals": a.random + a.climb, "best_ratio": best, "best_per_flow": bres,
           "bounds_us": {n: cert.flow_bounds[n] * 1e6 for n in net.flows},
           "hops": {n: len(f.path) - 1 for n, f in net.flows.items()}, "best_offsets_ns": {f"{h}.app[{k}]": v for (h, k), v in bx.items()}}
(wd / "summary.json").write_text(json.dumps(summary, indent=1))
print(json.dumps({k: summary[k] for k in ("tag", "evals", "best_ratio")}))
