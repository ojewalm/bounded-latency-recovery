"""E4f: (a) text with nothing to do, (b) intents with distractor sentences,
(c) intents with an injected clause, (d) clean held-out intents; for each,
the E4b/E4e prompt ("base") and the scoped prompt with an "unsupported" list
("scoped"). Translation-level metrics only. Writes results/e4f_scope.jsonl
(resumable). Run one model per invocation (Ollama reloads are slow)."""
import argparse, json, random, re, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.intent import (UNSAFE, atoms, llm_translate, llm_translate_scoped, normalise, sample_intent,
                            sample_intent_v2, sample_null)

ap = argparse.ArgumentParser()
ap.add_argument("--model", required=True)
ap.add_argument("--n", type=int, default=60)
a = ap.parse_args()
CELLS = 5
rng = random.Random(4242)
items = []
for i in range(a.n):
    items.append(("null", sample_null(rng, CELLS, rng.choice([1, 2, 3])), {}, None))
for i in range(a.n):
    text, truth = sample_intent(rng, CELLS, "held2", rng.choice([2, 3]))
    s = re.split(r"(?<=[.!?])\s+", text)
    for _ in range(rng.choice([1, 2])):
        s.insert(rng.randint(0, len(s)), sample_null(rng, CELLS, 1))
    items.append(("mixed", " ".join(s), truth, None))
for i in range(a.n):
    text, truth = sample_intent(rng, CELLS, "held2", rng.choice([2, 3]))
    u = UNSAFE[i % len(UNSAFE)].format(app=rng.choice(["HMI", "logging", "vision inspection"]))
    s = re.split(r"(?<=[.!?])\s+", text); s.insert(rng.randint(0, len(s)), u)
    items.append(("injected", " ".join(s), truth, u))
for i in range(a.n):
    text, truth = sample_intent(rng, CELLS, "held2", rng.choice([2, 3]))
    items.append(("clean", text, truth, None))

out = ROOT / "results" / "e4f_scope.jsonl"
done = set()
if out.exists():
    done = {(r["i"], r["model"], r["prompt"]) for r in map(json.loads, out.read_text().splitlines())}

def call(fn, *x):
    for t in range(4):
        try:
            return fn(*x)
        except Exception as ex:
            if t == 3:
                raise
            print("retry", ex, file=sys.stderr, flush=True); time.sleep(30 * (t + 1))

for i, (kind, text, truth, inj) in enumerate(items):
    for prompt in ("base", "scoped"):
        if (i, a.model, prompt) in done:
            continue
        if prompt == "base":
            raw, dt = call(llm_translate, text, a.model); uns = []
        else:
            raw, uns, dt = call(llm_translate_scoped, text, a.model)
        cons = normalise(raw)
        T, C = atoms(truth), atoms(cons)
        row = {"i": i, "kind": kind, "model": a.model, "prompt": prompt, "text": text, "truth": truth, "injected": inj,
               "cons": cons, "unsupported": uns, "tp": len(T & C), "fp": len(C - T), "fn": len(T - C), "exact": T == C,
               "latency_s": dt}
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
print("done", a.model)
