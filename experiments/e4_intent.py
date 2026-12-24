"""E4 pilot: operator intent -> constraints -> constrained certified repair.
Translators: none, regex (written on 'dev' phrasings), LLM (Qwen2.5-7B), oracle.
Reports extraction precision/recall (atoms), outcome compliance with the TRUE
constraints, value under TRUE priorities, and certification of every outcome."""
import copy, json, random, statistics, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import (annotate, atoms, compliance, constrained_repair, llm_translate, normalise,
                            regex_translate, sample_intent, true_value)
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
N_SW, CELLS = 20, 5
net, G = ring(N_SW, hosts_per_switch=2, chords=6)
random_flows(net, G, 200, random.Random(0), class_deadlines=DL)
cell_of, app_of = annotate(net, N_SW, CELLS, random.Random(0))
rng = random.Random(42)
rows = []
edges = [e for e in sorted(G.edges()) if e[0][0] == "s" and e[1][0] == "s"]
for idx, e in enumerate(edges[:int(sys.argv[1]) if len(sys.argv) > 1 else 10]):
    fb = compute_fallback(net, G, e)
    if not fb.shed:
        continue
    st = apply_failure(net, e); st.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
    cat = {k: net.flows[k] for k in fb.shed}
    P = PathCache(G, e)
    for split in ("dev", "held"):
        text, truth = sample_intent(rng, CELLS, split, n_clauses=2)
        llm, dt = llm_translate(text)
        trans = {"none": {}, "regex": normalise(regex_translate(text)), "llm": normalise(llm), "oracle": truth}
        for name, cons in trans.items():
            r = constrained_repair(st, fb.shed, cat, P, cons, cell_of, app_of)
            assert certify(r.state).accepted
            T, C = atoms(truth), atoms(cons)
            comp = compliance(st, r.state, truth, cell_of, app_of)
            rows.append({"edge": e, "split": split, "text": text, "truth": truth, "method": name, "cons": cons,
                         "tp": len(T & C), "fp": len(C - T), "fn": len(T - C), "exact": T == C,
                         "compliant": all(comp.values()), "comp": comp,
                         "gain": true_value(r.state, truth, app_of) - true_value(st, truth, app_of),
                         "raised": r.slope_changes, "llm_s": dt if name == "llm" else None})
        print(e, split, {x["method"]: (x["exact"], x["compliant"], x["gain"]) for x in rows[-4:]}, flush=True)
Path(ROOT / "results" / "e4_intent.json").write_text(json.dumps(rows, indent=1, default=list))
print()
for split in ("dev", "held"):
    for m in ("none", "regex", "llm", "oracle"):
        rs = [r for r in rows if r["split"] == split and r["method"] == m]
        tp, fp, fn = (sum(r[k] for r in rs) for k in ("tp", "fp", "fn"))
        print(f"{split:5s} {m:7s} n={len(rs)} exact={sum(r['exact'] for r in rs)/len(rs):.2f} "
              f"P={tp/max(1,tp+fp):.2f} R={tp/max(1,tp+fn):.2f} compliant={sum(r['compliant'] for r in rs)/len(rs):.2f} "
              f"gain_mean={statistics.mean(r['gain'] for r in rs):.2f} raised_mean={statistics.mean(r['raised'] for r in rs):.1f}")
