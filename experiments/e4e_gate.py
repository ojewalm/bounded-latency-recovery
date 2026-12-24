"""E4e: effect of the tighten_only gate on LLM translations: recompute the
repair with gated constraints and report compliance, value and flags, and
which true-intent fields are violated with and without the gate."""
import collections, copy, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import annotate, compliance, constrained_repair, normalise, tighten_only, true_value
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
net, G = ring(20, hosts_per_switch=2, chords=6)
random_flows(net, G, 200, random.Random(0), class_deadlines=DL)
cell_of, app_of = annotate(net, 20, 5, random.Random(0))
rows = [json.loads(l) for l in (ROOT / "results" / "e4e_intent.jsonl").read_text().splitlines()]
rows += [json.loads(l) for l in (ROOT / "results" / "e4e_parser.jsonl").read_text().splitlines()]
cache = {}
def ctx(e):
    e = tuple(e)
    if e not in cache:
        fb = compute_fallback(net, G, e)
        st = apply_failure(net, e); st.flows = {}
        for k, p in fb.paths.items():
            g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
        cache[e] = (st, fb, {k: net.flows[k] for k in fb.shed}, PathCache(G, e))
    return cache[e]
out = {}
for m in ("qwen2.5:7b-instruct", "qwen2.5:14b-instruct", "llama3.1:8b-instruct-q4_K_M", "parser_dev", "encoder", "oracle"):
    rs = [r for r in rows if r["method"] == m]
    viol0, viol1 = collections.Counter(), collections.Counter()
    comp1 = flagged = cert1 = 0; v0 = v1 = 0
    for r in rs:
        st, fb, cat, P = ctx(r["edge"])
        cons, flags = tighten_only(normalise(r["cons"]))
        flagged += bool(flags)
        res = constrained_repair(st, fb.shed, cat, P, cons, cell_of, app_of)
        c = compliance(st, res.state, r["truth"], cell_of, app_of)
        comp1 += all(c.values()); cert1 += certify(res.state).accepted
        for k, ok in r["comp"].items(): viol0[k] += not ok
        for k, ok in c.items(): viol1[k] += not ok
        v0 += r["gain"]; v1 += true_value(res.state, r["truth"], app_of) - true_value(st, r["truth"], app_of)
    out[m] = {"n": len(rs), "compliant_raw": sum(r["compliant"] for r in rs) / len(rs), "compliant_gated": comp1 / len(rs),
              "flagged": flagged, "certified_gated": cert1 == len(rs), "value_raw": v0, "value_gated": v1,
              "violations_raw": dict(viol0), "violations_gated": dict(viol1)}
    print(m, json.dumps(out[m]), flush=True)
(ROOT / "results" / "e4e_gate.json").write_text(json.dumps(out, indent=1))
