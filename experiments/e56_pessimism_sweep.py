"""E56: analysis only. Pessimism of the separation time and of the plan bounds on
the drain-cascade construction of E46 (victim L2, one chain), against the burst
of the cross flows (k frames), the rate of z (fraction of the service rate) and
the number of cross flows (fan-in). Per point: drain wait, Delta, Delta / drain
wait, and the plan delay bound of the victim over its bound in its only
configuration. Calls experiments/e46_drain_cascade.py --dry.
Output: results/e56_pessimism_sweep.jsonl"""
import itertools, json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
out = ROOT / "results" / "e56_pessimism_sweep.jsonl"
done = set()
if out.exists():
    for l in out.read_text().splitlines():
        r = json.loads(l); done.add((r["arch"], r["k"], r["rz"], r["fanin"]))
for arch, k, rz, F in itertools.product(["tas_sp", "tas_cbs"], [10, 20, 40, 80, 160], [0.2, 0.4, 0.6, 0.8], [1, 3, 6]):
    if (arch, k, rz, F) in done:
        continue
    p = subprocess.run([sys.executable, str(ROOT / "experiments" / "e46_drain_cascade.py"), "--arch", arch, "--victim", "L2",
                        "--chains", "1", "--fanin", str(F), "--k", str(k), "--rz", str(rz), "--rv", "0.1", "--dry"],
                       capture_output=True, text=True)
    row = {"arch": arch, "k": k, "rz": rz, "fanin": F}
    try:
        info = json.loads(p.stdout.strip().splitlines()[-1])
        row.update(info); row["delta_over_drain"] = info["Delta_ms"] / info["drain_ms"]; row["plan_over_cfg"] = info["v_plan_us"] / info["v_cfg_us"]
    except Exception:
        row["error"] = (p.stderr.strip().splitlines() or ["?"])[-1][:200]
    with out.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    print(row, flush=True)
