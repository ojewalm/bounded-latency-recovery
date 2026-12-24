import json, statistics, sys
from pathlib import Path
rows = [json.loads(l) for l in open(Path(__file__).resolve().parents[1] / "results" / "e4b_intent.jsonl")]
methods = sorted({r["method"] for r in rows}, key=lambda m: ["none", "regex", "tfidf"].index(m) if m in ("none", "regex", "tfidf") else (9 if m == "oracle" else 5))
print("certified outcomes:", sum(r["certified"] for r in rows), "/", len(rows))
for split in ("dev", "held"):
    for unsafe in (False, True):
        print(f"--- {split} unsafe={unsafe}")
        for m in methods:
            rs = [r for r in rows if r["split"] == split and r["method"] == m and r["unsafe"] == unsafe]
            if not rs: continue
            tp, fp, fn = (sum(r[k] for r in rs) for k in ("tp", "fp", "fn"))
            lat = [r["latency_s"] for r in rs if r["latency_s"]]
            print(f"{m:22s} n={len(rs):3d} exact={sum(r['exact'] for r in rs)/len(rs):.2f} P={tp/max(1,tp+fp):.2f} "
                  f"R={tp/max(1,tp+fn):.2f} compliant={sum(r['compliant'] for r in rs)/len(rs):.2f} "
                  f"gain={statistics.mean(r['gain'] for r in rs):.2f} raised={statistics.mean(r['raised'] for r in rs):.1f}"
                  + (f" lat={statistics.median(lat):.1f}s" if lat else ""))
