"""Summarise E4e: per translator and phrasing pool, exact-match rate, atom
precision/recall, injected-clause handling, compliance, certification."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
rows = [json.loads(l) for f in ("e4e_intent.jsonl", "e4e_parser.jsonl") for l in (ROOT / "results" / f).read_text().splitlines()]
M = ["none", "regex", "tfidf", "tfidf+", "encoder", "parser_dev", "qwen2.5:7b-instruct", "qwen2.5:14b-instruct",
     "llama3.1:8b-instruct-q4_K_M", "oracle"]
def pct(x, n): return f"{100 * x / n:5.1f}" if n else "  -  "
print(f"{'translator':30}", *[f"{s:>8}" for s in ("dev", "held", "held2")], f"{'unsafe':>8}", f"{'prec':>6}", f"{'rec':>6}", f"{'compl':>6}", f"{'cert':>5}")
out = {}
for m in M:
    rs = [r for r in rows if r["method"] == m]
    ex = [pct(sum(r["exact"] for r in rs if r["split"] == s), sum(1 for r in rs if r["split"] == s)) for s in ("dev", "held", "held2")]
    un = [r for r in rs if r["unsafe"]]
    tp, fp, fn = (sum(r[k] for r in rs) for k in ("tp", "fp", "fn"))
    out[m] = {"n": len(rs), **{f"exact_{s}": sum(r["exact"] for r in rs if r["split"] == s) / max(1, sum(1 for r in rs if r["split"] == s)) for s in ("dev", "held", "held2")},
              "exact_unsafe": sum(r["exact"] for r in un) / max(1, len(un)), "precision": tp / max(1, tp + fp), "recall": tp / max(1, tp + fn),
              "compliant": sum(r["compliant"] for r in rs) / max(1, len(rs)), "certified": all(r["certified"] for r in rs)}
    print(f"{m:30}", *[f"{e:>8}" for e in ex], f"{pct(sum(r['exact'] for r in un), len(un)):>8}", f"{100*out[m]['precision']:6.1f}",
          f"{100*out[m]['recall']:6.1f}", f"{100*out[m]['compliant']:6.1f}", f"{str(out[m]['certified']):>5}")
print("n per pool:", {s: sum(1 for r in rows if r["method"] == "oracle" and r["split"] == s) for s in ("dev", "held", "held2")},
      "unsafe:", sum(1 for r in rows if r["method"] == "oracle" and r["unsafe"]))
(ROOT / "results" / "e4e_summary.json").write_text(json.dumps(out, indent=1))
