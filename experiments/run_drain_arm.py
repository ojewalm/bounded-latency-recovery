"""Drain-wait baseline: rerun the restorations of Table 1 with steps the largest
bound of a single configuration apart (arm 'drain'), for all three architectures."""
import subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
scen = [("ring12", s) for s in range(10)] + [("ring20", s) for s in range(4)] + [("zonal", s) for s in range(5)]
jobs = []
for arch, regs in (("tas_sp", ["per-flow"]), ("tas_cbs", ["per-flow"]), ("tas_ats", ["per-flow", "interleaved"])):
    for reg in regs:
        for topo, s in scen:
            for y in ([], ["--sync"]):
                jobs.append(["e15_transition_baselines.py", "--arch", arch, "--topo", topo, "--seed", str(s),
                             "--regulator", reg, "--arms", "drain", "--wdroot", "drain_e15", *y,
                             "--out", str(RES / f"e15_drain_{arch}.jsonl")])
log = RES / "drain_arm.log"
def run(j):
    r = subprocess.run([sys.executable, str(ROOT / "experiments" / j[0]), *j[1:]], cwd=ROOT, capture_output=True, text=True)
    with open(log, "a") as fh:
        fh.write(("OK " if r.returncode == 0 else "FAIL ") + " ".join(j) + "\n" + (r.stdout[-200:] if r.returncode == 0 else r.stderr[-800:]) + "\n")
print(len(jobs), "jobs", flush=True)
with ThreadPoolExecutor(5) as ex:
    list(ex.map(run, jobs))
print("done", flush=True)
