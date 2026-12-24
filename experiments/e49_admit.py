"""E49 step 1: nominal admission of the benchmark SR streams, per architecture
and idle-slope setting. Writes results/e49_benchmark/admit_<arch>.json."""
import argparse, json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from e49_model import ROOT, admit, build, nc

ap = argparse.ArgumentParser()
ap.add_argument("--arch", required=True, choices=["tas_sp", "tas_cbs", "tas_ats"])
ap.add_argument("--slopes", default="0.5:0.25", help="comma list of IA:IB fractions of c")
ap.add_argument("--tc7", default="max", choices=["max", "none"])
ap.add_argument("--tag", default="", help="suffix of the output file")
a = ap.parse_args()
out = ROOT / "results" / "e49_benchmark"
res = []
for s in a.slopes.split(","):
    IA, IB = map(float, s.split(":"))
    net, G, cand, st = build(a.arch, IA, IB, tc7=a.tc7)
    t = time.time()
    ok, bad = admit(net, cand)
    c = nc.certify(net)
    assert c.accepted
    by = {}
    for f in cand:
        k = st[f.name]["trafficClass"]
        by.setdefault(k, [0, 0])[0] += 1
        by[k][1] += f.name in ok
    r = {"arch": a.arch, "tc7": a.tc7, "IA": IA, "IB": IB, "candidates": len(cand), "admitted": len(ok), "rejected": bad,
         "admitted_names": ok, "per_tc_total_admitted": {str(k): v for k, v in sorted(by.items())},
         "utility_admitted": sum(st[n]["utility"] for n in ok), "utility_total": sum(st[f.name]["utility"] for f in cand),
         "max_bound_over_deadline": max(c.flow_bounds[n] / net.flows[n].deadline for n in ok) if ok else None,
         "seconds": time.time() - t}
    print(json.dumps({k: v for k, v in r.items() if k != "admitted_names"}), flush=True)
    res.append(r)
(out / f"admit_{a.arch}{'' if a.tc7 == 'max' else '_tc7' + a.tc7}{a.tag}.json").write_text(json.dumps(res, indent=1))
