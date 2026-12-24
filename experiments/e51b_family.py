"""E51b: randomized search inside the constructed hazard family of E46/E48
(cross bursts -> bunched chain flows -> victim started by a second step).

Scenario i (rng = random.Random(i)): chains J ~ U{1,2,3}, fan-in F ~ U{1..6},
burst k ~ U{4..80} frames of 12000 bits, rz, ry ~ U(0.05, 0.5), rv ~ U(0.05, 0.4)
(fractions of the service rate), victim L2 or L3 (prob 1/2), arch tas_sp or
tas_cbs (prob 1/2). Every configuration is admitted per configuration by
e48_spacing_sweep.py (it asserts this and the plan check; scenarios failing
either are counted, not run). Arms: steps 50 us apart, the drain wait (1 x
drain) and Delta. e48 reports per packet the worst ratio to (a) the bound of
the configuration in force at sending, (b) the union in force, (c) the plan
bound. Output: results/e51/e51b_family.jsonl (one line per arm, from e48) and
results/e51/e51b_status.jsonl (one line per scenario)."""
import json, random, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "e51"
lo, hi = int(sys.argv[1]), int(sys.argv[2])
py = sys.executable
for i in range(lo, hi):
    r = random.Random(10_000 + i)
    arch = r.choice(["tas_sp", "tas_cbs"])
    p = {"--chains": r.randint(1, 3), "--fanin": r.randint(1, 6), "--k": r.randint(4, 80),
         "--rz": round(r.uniform(0.05, 0.5), 3), "--ry": round(r.uniform(0.05, 0.5), 3),
         "--rv": round(r.uniform(0.05, 0.4), 3), "--victim": r.choice(["L2", "L3"]), "--seed": i}
    args = [py, str(ROOT / "experiments" / "e48_spacing_sweep.py"), "--arch", arch] + [str(x) for kv in p.items() for x in kv]
    st = {"index": i, "arch": arch, **{k.strip("-"): v for k, v in p.items()}}
    d = subprocess.run(args + ["--dry"], capture_output=True, text=True)
    if d.returncode != 0:
        st["status"] = ("config_not_admissible" if "configuration of the plan is not admissible" in d.stderr
                        else "plan_not_admissible" if "plan not admissible" in d.stderr else "error:" + d.stderr.strip().splitlines()[-1][:200])
    else:
        info = json.loads(d.stdout.strip().splitlines()[0])
        st.update(info)
        m50 = 50e-3 / info["drain_ms"]                  # 50 us as a multiple of the drain wait
        if info["Delta_ms"] > 2000:
            st["status"] = "delta_too_long"; arms = f"{m50:.6g},1"
        else:
            st["status"] = "ok"; arms = f"{m50:.6g},1,delta"
        rr = subprocess.run(args + ["--arms", arms, "--wdroot", "e51b", "--out", str(OUT / "e51b_family.jsonl")],
                            capture_output=True, text=True)
        if rr.returncode != 0:
            st["status"] = "run_error:" + rr.stderr.strip().splitlines()[-1][:200]
    with open(OUT / "e51b_status.jsonl", "a") as fh:
        fh.write(json.dumps(st) + "\n")
    print(json.dumps(st), flush=True)
