"""Fairness control for graded rates (TAS+ATS): the arm without slack with the
source rate of the graded arm, (1 - eta)^M r, and every regulator at r."""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
arch = "tas_ats"
jobs, seen = [], set()
for l in open(ROOT / "results" / f"e15_baselines_{arch}.jsonl"):
    r = json.loads(l)
    key = (r["topo"], r["seed"], r["sync"], r["regulator"])
    if r["arm"] != "certified" or key in seen:
        continue
    seen.add(key)
    jobs.append(["e15_transition_baselines.py", "--arch", arch, "--topo", r["topo"], "--seed", str(r["seed"]),
                 "--regulator", r["regulator"], "--arms", "noslack_samesrc", "--wdroot", "e45"] + (["--sync"] if r["sync"] else [])
                + ["--out", str(ROOT / "results" / f"e45_fair_restore_{arch}.jsonl")])
seen = set()
for l in open(ROOT / "results" / f"e16_recovery_fail_{arch}.jsonl"):
    r = json.loads(l)
    key = (r["switches"], r["seed"], r["sync"], r["regulator"])
    if r["arm"] != "certified" or key in seen:
        continue
    seen.add(key)
    jobs.append(["e16_recovery_inet.py", "--arch", arch, "--switches", str(r["switches"]), "--flows", "60",
                 "--seed", str(r["seed"]), "--regulator", r["regulator"], "--fail", "--arms", "noslack_samesrc",
                 "--incidents", "3", "--wdroot", "e45"] + (["--sync"] if r["sync"] else [])
                + ["--out", str(ROOT / "results" / f"e45_fair_recovery_{arch}.jsonl")])
print(len(jobs), "jobs", flush=True)


def run(j):
    p = subprocess.run([PY, *j], cwd=ROOT / "experiments", capture_output=True, text=True)
    if p.returncode:
        print("FAIL", " ".join(j), p.stderr[-400:], flush=True)


with ThreadPoolExecutor(4) as ex:
    list(ex.map(run, jobs))
print("done", flush=True)
