"""Re-analyse the stored INET runs of Table 1 (restoration E15, recovery E16)
with the per-packet union check of perpacket.py (no new simulation).
TAS+CBS reads the runs with the 802.1Q guard-band credit (wdroot std_e15, std_e16,
written by run_std_cbs.py)."""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
jobs = []
for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    seen = set()
    for l in open(ROOT / "results" / f"e15_baselines_{arch}.jsonl"):
        r = json.loads(l)
        key = (r["topo"], r["seed"], r["sync"], r["regulator"])
        if r["arm"] != "certified" or key in seen:
            continue
        seen.add(key)
        jobs.append(["e15_transition_baselines.py", "--arch", arch, "--topo", r["topo"], "--seed", str(r["seed"]),
                     "--regulator", r["regulator"], "--reuse", "--arms", "certified"] + (["--sync"] if r["sync"] else [])
                    + (["--wdroot", "std_e15"] if arch == "tas_cbs" else [])
                    + ["--out", str(ROOT / "results" / f"e43_pp_restore_{arch}.jsonl")])
    seen = set()
    for l in open(ROOT / "results" / f"e16_recovery_fail_{arch}.jsonl"):
        r = json.loads(l)
        key = (r["switches"], r["seed"], r["sync"], r["regulator"])
        if r["arm"] != "certified" or key in seen:
            continue
        seen.add(key)
        jobs.append(["e16_recovery_inet.py", "--arch", arch, "--switches", str(r["switches"]), "--flows", "60",
                     "--seed", str(r["seed"]), "--regulator", r["regulator"], "--fail", "--reuse", "--arms", "certified",
                     "--incidents", "3"] + (["--sync"] if r["sync"] else [])
                    + (["--wdroot", "std_e16"] if arch == "tas_cbs" else [])
                    + ["--out", str(ROOT / "results" / f"e43_pp_recovery_{arch}.jsonl")])
print(len(jobs), "jobs", flush=True)


def run(j):
    p = subprocess.run([PY, *j], cwd=ROOT / "experiments", capture_output=True, text=True)
    if p.returncode:
        print("FAIL", " ".join(j), p.stderr[-400:], flush=True)


with ThreadPoolExecutor(4) as ex:
    list(ex.map(run, jobs))
print("done", flush=True)
