"""E4d: sentence-level cross-check for conflicting instructions.
For each E4c item and LLM: translate every sentence separately, union the
atoms, run detect_conflicts on the union. Flag the instruction if the union
has a conflict or contains an atom contradicting the whole-text translation
(an app droppable in one and protected in the other). Final constraints:
whole-text translation, conservatively merged with the union's protections.
Metrics: flag rate per kind; unsafe = final lets an app be dropped that the
operator also said to protect, with no flag."""
import argparse, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from certnet.intent import detect_conflicts, llm_translate, normalise

CELLS = 5
ap = argparse.ArgumentParser()
ap.add_argument("--models", default="qwen2.5:7b-instruct,qwen2.5:14b-instruct")
MODELS = ap.parse_args().models.split(",")
src = [json.loads(l) for l in (ROOT / "results" / "e4c_conflicts.jsonl").read_text().splitlines()]
out = ROOT / "results" / "e4d_sentence.jsonl"
done = {(r["i"], r["translator"]) for r in map(json.loads, out.read_text().splitlines())} if out.exists() else set()
for model in MODELS:
    for r in [x for x in src if x["translator"] == model]:
        if (r["i"], model) in done:
            continue
        sents = [s for s in re.split(r"(?<=[.!?])\s+", r["text"]) if s.strip()]
        union = {"protect_apps": set(), "droppable_apps": set()}
        for s in sents:
            c = normalise(llm_translate(s, model=model)[0])
            for k in union:
                union[k] |= set(c.get(k, []))
        whole = normalise(r["raw"])
        _, cflags = detect_conflicts({k: sorted(v) for k, v in union.items() if v}, CELLS)
        disagree = (set(whole.get("droppable_apps", [])) & union["protect_apps"]) | \
                   (set(whole.get("protect_apps", [])) & union["droppable_apps"])
        _, wflags = detect_conflicts(whole, CELLS)
        flagged = bool(cflags or disagree or wflags)
        final_drop = set(whole.get("droppable_apps", [])) - union["protect_apps"] - set(whole.get("protect_apps", []))
        said_protect = set(r["truth"].get("protect_apps", []))
        unsafe_base = bool(set(whole.get("droppable_apps", [])) & said_protect) and not r["conflict_flagged"]
        unsafe_new = bool(final_drop & said_protect) and not flagged
        row = {"i": r["i"], "kind": r["kind"], "translator": model, "flagged": flagged,
               "unsafe_whole_only": unsafe_base, "unsafe_with_check": unsafe_new, "n_sent": len(sents)}
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
rows = [json.loads(l) for l in out.read_text().splitlines()]
summ = {}
for m in sorted({x["translator"] for x in rows}):
    for k in ("contradiction", "correction", "impossible"):
        rs = [x for x in rows if x["translator"] == m and x["kind"] == k]
        summ[f"{m}/{k}"] = {"n": len(rs), "flag_rate": sum(x["flagged"] for x in rs) / len(rs),
                            "unsafe_whole_only": sum(x["unsafe_whole_only"] for x in rs),
                            "unsafe_with_check": sum(x["unsafe_with_check"] for x in rs)}
print(json.dumps(summ, indent=1))
(ROOT / "results" / "e4d_summary.json").write_text(json.dumps(summ, indent=1))
