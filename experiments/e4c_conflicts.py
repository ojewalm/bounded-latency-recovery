"""E4c: conflicting and self-correcting operator instructions.
60 items: 20 contradictions, 30 corrections, 10 impossible. Translators:
regex, TF-IDF, LLM 7B, LLM 14B (unchanged prompt). Post-processing:
normalise -> detect_conflicts -> tighten_only. Metrics: exact match of the
final constraints with the truth, conflict flagged when expected, false flags."""
import argparse, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.intent import (TfidfTranslator, atoms, detect_conflicts, llm_translate, normalise,
                            regex_translate, sample_conflict, tighten_only)

CELLS = 5
ap = argparse.ArgumentParser()
ap.add_argument("--models", default="qwen2.5:7b-instruct,qwen2.5:14b-instruct")
a = ap.parse_args()
rng = random.Random(7)
items = [sample_conflict(rng, CELLS, k) for k in ["contradiction"] * 20 + ["correction"] * 30 + ["impossible"] * 10]
kinds = ["contradiction"] * 20 + ["correction"] * 30 + ["impossible"] * 10
out = ROOT / "results" / "e4c_conflicts.jsonl"
done = set()
if out.exists():
    done = {(r["i"], r["translator"]) for r in map(json.loads, out.read_text().splitlines())}
tf = TfidfTranslator()
translators = [("regex", lambda t: (regex_translate(t), 0.0)), ("tfidf", lambda t: (tf(t), 0.0))]
translators += [(m, (lambda mm: (lambda t: llm_translate(t, model=mm)))(m)) for m in a.models.split(",") if m]
for name, fn in translators:
    for i, ((text, truth, conflict), kind) in enumerate(zip(items, kinds)):
        if (i, name) in done:
            continue
        raw, dt = fn(text)
        c = normalise(raw)
        c, cflags = detect_conflicts(c, CELLS)
        final, pflags = tighten_only(c)
        tr, _ = tighten_only(truth)
        row = {"i": i, "kind": kind, "translator": name, "text": text, "truth": truth, "raw": raw,
               "final": final, "exact": atoms(final) == atoms(tr),
               "missing": sorted(map(str, atoms(tr) - atoms(final))), "extra": sorted(map(str, atoms(final) - atoms(tr))),
               "conflict_expected": conflict, "conflict_flagged": bool(cflags), "latency_s": round(dt, 2)}
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
rows = [json.loads(l) for l in out.read_text().splitlines()]
summ = {}
for name, _ in translators:
    for kind in ("contradiction", "correction", "impossible"):
        rs = [r for r in rows if r["translator"] == name and r["kind"] == kind]
        if not rs:
            continue
        summ[f"{name}/{kind}"] = {"n": len(rs), "exact": sum(r["exact"] for r in rs) / len(rs),
                                  "flag_rate": sum(r["conflict_flagged"] for r in rs) / len(rs)}
print(json.dumps(summ, indent=1))
(ROOT / "results" / "e4c_summary.json").write_text(json.dumps(summ, indent=1))
