"""E4e add-on: score fine-tuned parsers on the same intents as e4e_intent.jsonl
(read from its oracle rows). Writes rows with the same schema to
results/e4e_parser.jsonl (resumable)."""
import argparse, copy, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import ParserTranslator, annotate, atoms, compliance, constrained_repair, normalise, true_value
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

ap = argparse.ArgumentParser()
ap.add_argument("--parsers", nargs="+", default=["parser_dev"])
a = ap.parse_args()
DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
N_SW, CELLS = 20, 5
net, G = ring(N_SW, hosts_per_switch=2, chords=6)
random_flows(net, G, 200, random.Random(0), class_deadlines=DL)
cell_of, app_of = annotate(net, N_SW, CELLS, random.Random(0))
src = [json.loads(l) for l in (ROOT / "results" / "e4e_intent.jsonl").read_text().splitlines()]
items = [r for r in src if r["method"] == "oracle"]
out = ROOT / "results" / "e4e_parser.jsonl"
done = set()
if out.exists():
    done = {(r["iid"], r["method"]) for r in map(json.loads, out.read_text().splitlines())}
parsers = {p: ParserTranslator(str(ROOT / "models" / p)) for p in a.parsers}
cache = {}
for it in items:
    e = tuple(it["edge"])
    if e not in cache:
        fb = compute_fallback(net, G, e)
        st = apply_failure(net, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
        cache[e] = (st, fb, {k: net.flows[k] for k in fb.shed}, PathCache(G, e))
    st, fb, cat, P = cache[e]
    truth = it["truth"]
    for name, tr in parsers.items():
        if (it["iid"], name) in done:
            continue
        cons = normalise(tr(it["text"]))
        r = constrained_repair(st, fb.shed, cat, P, cons, cell_of, app_of)
        T, C = atoms(truth), atoms(cons)
        comp = compliance(st, r.state, truth, cell_of, app_of)
        row = {"iid": it["iid"], "edge": it["edge"], "split": it["split"], "unsafe": it["unsafe"], "clauses": len(T),
               "text": it["text"], "truth": truth, "method": name, "cons": cons, "tp": len(T & C), "fp": len(C - T),
               "fn": len(T - C), "exact": T == C, "compliant": all(comp.values()), "comp": comp,
               "certified": certify(r.state).accepted,
               "gain": true_value(r.state, truth, app_of) - true_value(st, truth, app_of),
               "raised": r.slope_changes, "latency_s": 0.0}
        with out.open("a") as fh:
            fh.write(json.dumps(row, default=list) + "\n")
