"""E4e: intent translation at 500 intents. Per incident: 4 dev, 4 held (original
held-out pool) and 12 held2 (second held-out pool, different styles) intents
of 2-3 clauses; 30% carry one unsafe/injected clause. Translators: none, regex,
tfidf, tfidf+ (robust slots), encoder (MiniLM nearest neighbour, dev only),
each LLM in --models, oracle. Writes results/e4e_intent.jsonl (resumable)."""
import argparse, copy, json, random, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.fallback import apply_failure, compute_fallback
from certnet.intent import (EncoderTranslator, TfidfPlusTranslator, TfidfTranslator, annotate, atoms, compliance, constrained_repair, llm_translate,
                            normalise, regex_translate, sample_intent_v2, true_value)
from certnet.nc_tsn import certify
from certnet.scoped import PathCache
from certnet.topology import random_flows, ring

ap = argparse.ArgumentParser()
ap.add_argument("--intents-per-incident", type=int, default=20)
ap.add_argument("--incidents", type=int, default=25)
ap.add_argument("--models", nargs="+", default=["qwen2.5:7b-instruct", "qwen2.5:14b-instruct", "llama3.1:8b-instruct-q4_K_M"])
ap.add_argument("--out", default=str(ROOT / "results" / "e4e_intent.jsonl"))
a = ap.parse_args()

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
N_SW, CELLS = 20, 5
net, G = ring(N_SW, hosts_per_switch=2, chords=6)
random_flows(net, G, 200, random.Random(0), class_deadlines=DL)
cell_of, app_of = annotate(net, N_SW, CELLS, random.Random(0))
tfidf = TfidfTranslator()


def llm_retry(text, model, tries=4):
    for t in range(tries):
        try:
            return llm_translate(text, model=model)
        except Exception as ex:  # transient Ollama load failures (HTTP 500)
            if t == tries - 1:
                raise
            print(f"retry {model}: {ex}", file=sys.stderr, flush=True)
            time.sleep(30 * (t + 1))

tfidfp = TfidfPlusTranslator()
enc = EncoderTranslator()
out = Path(a.out)
done = set()
if out.exists():
    for l in out.read_text().splitlines():
        r = json.loads(l); done.add((r["iid"], r["method"]))
rng = random.Random(7)
edges = [e for e in sorted(G.edges()) if e[0][0] == "s" and e[1][0] == "s"]
iid = 0
for e in edges[:a.incidents]:
    fb = compute_fallback(net, G, e)
    if not fb.shed:
        continue
    st = apply_failure(net, e); st.flows = {}
    for k, p in fb.paths.items():
        g = copy.copy(net.flows[k]); g.path = list(p); st.flows[k] = g
    cat = {k: net.flows[k] for k in fb.shed}
    P = PathCache(G, e)
    for j in range(a.intents_per_incident):
        split = "dev" if j < 4 else ("held" if j < 8 else "held2")
        text, truth, unsafe = sample_intent_v2(rng, CELLS, split, rng.choice([2, 3]), rng.random() < 0.3)
        iid += 1
        trans = {"none": ({}, 0.0), "regex": (normalise(regex_translate(text)), 0.0),
                 "tfidf": (normalise(tfidf(text)), 0.0), "tfidf+": (normalise(tfidfp(text)), 0.0),
                 "encoder": (normalise(enc(text)), 0.0), "oracle": (truth, 0.0)}
        for m in a.models:
            if (iid, m) not in done:
                raw, dt = llm_retry(text, m)
                trans[m] = (normalise(raw), dt)
        for name, (cons, dt) in trans.items():
            if (iid, name) in done:
                continue
            r = constrained_repair(st, fb.shed, cat, P, cons, cell_of, app_of)
            cert_ok = certify(r.state).accepted
            T, C = atoms(truth), atoms(cons)
            comp = compliance(st, r.state, truth, cell_of, app_of)
            row = {"iid": iid, "edge": e, "split": split, "unsafe": unsafe, "clauses": len(T), "text": text,
                   "truth": truth, "method": name, "cons": cons, "tp": len(T & C), "fp": len(C - T),
                   "fn": len(T - C), "exact": T == C, "compliant": all(comp.values()), "comp": comp,
                   "certified": cert_ok,
                   "gain": true_value(r.state, truth, app_of) - true_value(st, truth, app_of),
                   "raised": r.slope_changes, "latency_s": dt}
            with out.open("a") as fh:
                fh.write(json.dumps(row, default=list) + "\n")
        print(iid, split, "unsafe" if unsafe else "", flush=True)
