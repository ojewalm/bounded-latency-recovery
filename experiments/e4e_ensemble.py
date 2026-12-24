"""E4e: strict ensemble of two translators: union of avoid/no-raise/protect,
intersection of droppable, min cap, priority overrides only where both agree.
Recomputes the repair; reports compliance and value against single models."""
import copy, itertools, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import annotate, compliance, constrained_repair, normalise, true_value
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

def strict(a, b):
    out = {}
    for k in ("avoid_cells", "no_raise_cells", "protect_apps"):
        v = sorted(set(a.get(k, [])) | set(b.get(k, [])))
        if v: out[k] = v
    if "droppable_apps" in a and "droppable_apps" in b:
        out["droppable_apps"] = sorted(set(a["droppable_apps"]) & set(b["droppable_apps"])) or ["__none__"]
    elif "droppable_apps" in a or "droppable_apps" in b:
        out["droppable_apps"] = a.get("droppable_apps") or b.get("droppable_apps")
    caps = [c["max_raised_ports"] for c in (a, b) if "max_raised_ports" in c]
    if caps: out["max_raised_ports"] = min(caps)
    pa, pb = a.get("priority_override", {}), b.get("priority_override", {})
    po = {k: v for k, v in pa.items() if pb.get(k) == v}
    if po: out["priority_override"] = po
    return out

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
net, G = ring(20, hosts_per_switch=2, chords=6)
random_flows(net, G, 200, random.Random(0), class_deadlines=DL)
cell_of, app_of = annotate(net, 20, 5, random.Random(0))
rows = [json.loads(l) for l in (ROOT / "results" / "e4e_intent.jsonl").read_text().splitlines()]
by = {(r["iid"], r["method"]): r for r in rows}
iids = sorted({r["iid"] for r in rows})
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
Q7, Q14, L8 = "qwen2.5:7b-instruct", "qwen2.5:14b-instruct", "llama3.1:8b-instruct-q4_K_M"
out = {}
for m1, m2 in ((Q14, L8), (Q14, Q7), (Q7, L8)):
    comp = val = cert = 0; viol = {}
    for i in iids:
        r1, r2 = by[(i, m1)], by[(i, m2)]
        cons = strict(normalise(r1["cons"]), normalise(r2["cons"]))
        st, fb, cat, P = ctx(r1["edge"])
        res = constrained_repair(st, fb.shed, cat, P, cons, cell_of, app_of)
        c = compliance(st, res.state, r1["truth"], cell_of, app_of)
        comp += all(c.values()); cert += certify(res.state).accepted
        for k, ok in c.items(): viol[k] = viol.get(k, 0) + (not ok)
        val += true_value(res.state, r1["truth"], app_of) - true_value(st, r1["truth"], app_of)
    key = f"{m1} + {m2}"
    out[key] = {"compliant": comp / len(iids), "value": val, "certified": cert == len(iids), "violations": viol}
    print(key, json.dumps(out[key]), flush=True)
(ROOT / "results" / "e4e_ensemble.json").write_text(json.dumps(out, indent=1))
