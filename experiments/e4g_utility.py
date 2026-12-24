"""E4g: compliance with 95% Wilson intervals and utility per translator.
Utility = re-admitted priority of compliant repairs only (a non-compliant
repair counts 0), as a share of the oracle's. Adds the do-nothing baseline
(no repair: always compliant, no utility) and recomputes the strict
ensembles per instruction (same rule as e4e_ensemble.py)."""
import collections, copy, json, math, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import annotate, compliance, constrained_repair, normalise, true_value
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


def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n; c = p + z * z / (2 * n)
    s = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - s) / d, (c + s) / d


DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
net, G = ring(20, hosts_per_switch=2, chords=6)
random_flows(net, G, 200, random.Random(0), class_deadlines=DL)
cell_of, app_of = annotate(net, 20, 5, random.Random(0))
rows = [json.loads(l) for f in ("e4e_intent.jsonl", "e4e_parser.jsonl") for l in (ROOT / "results" / f).read_text().splitlines()]
by = collections.defaultdict(dict)
for r in rows:
    by[r["method"]][r["iid"]] = r
iids = sorted(by["oracle"])
per = {m: {i: (d[i]["compliant"], d[i]["gain"]) for i in iids} for m, d in by.items()}
per["do nothing"] = {i: (True, 0) for i in iids}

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
for m1, m2 in ((Q14, L8), (Q14, Q7)):
    key = f"{m1} + {m2}, strict"
    per[key] = {}
    for i in iids:
        r1, r2 = by[m1][i], by[m2][i]
        cons = strict(normalise(r1["cons"]), normalise(r2["cons"]))
        st, fb, cat, P = ctx(r1["edge"])
        res = constrained_repair(st, fb.shed, cat, P, cons, cell_of, app_of)
        c = compliance(st, res.state, r1["truth"], cell_of, app_of)
        per[key][i] = (all(c.values()), true_value(res.state, r1["truth"], app_of) - true_value(st, r1["truth"], app_of))
    print("done", key, flush=True)

split = {i: by["oracle"][i]["split"] for i in iids}
out = {}
for scope, keep in (("all", lambda i: True), ("heldout", lambda i: split[i] != "dev")):
  G0 = sum(g for i, (_, g) in per["oracle"].items() if keep(i))
  for m, d0 in per.items():
    d = {i: v for i, v in d0.items() if keep(i)}
    n = len(d); k = sum(c for c, _ in d.values())
    lo, hi = wilson(k, n)
    util = sum(g for c, g in d.values() if c) / G0
    key = m if scope == "all" else f"{m} [heldout]"
    out[key] = {"n": n, "compliant": k / n, "ci95": [lo, hi], "utility_compliant": util,
                "value_all": sum(g for _, g in d.values()) / G0}
    print(f"{key:65} compl {100*k/n:5.1f} [{100*lo:4.1f}, {100*hi:4.1f}]  utility {100*util:5.1f}%  raw value {100*out[key]['value_all']:5.1f}%")
(ROOT / "results" / "e4g_utility.json").write_text(json.dumps(out, indent=1))
