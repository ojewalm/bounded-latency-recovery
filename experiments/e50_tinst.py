"""E50: installation-time sensitivity of the end-to-end recovery (Table 1
"Recovery"). Same scenarios as results/e16_recovery_fail_<arch>.jsonl: rings
of 8 switches (seeds 0-3) and 12 switches (seeds 0-1), 60 flows, no headroom,
first 3 switch-to-switch link failures per seed after which the fallback sheds
flows (18 failures), random and synchronous source phases; TAS+ATS with
per-flow and interleaved regulators. Certified arm only, --fail, T_det +
T_look = 1 ms. T_inst = 0 re-analyses the stored INET runs of Table 1
(--reuse); T_inst > 0 simulates anew under results/e50/.

usage: python experiments/e50_tinst.py [--workers 5] [--tinst 10,50] [--reuse0]
Output: results/e50_tinst<T>_<arch>.jsonl (T in ms)."""
import argparse, json, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
ap = argparse.ArgumentParser()
ap.add_argument("--workers", type=int, default=5)
ap.add_argument("--tinst", default="10,50", help="T_inst values in ms")
ap.add_argument("--archs", default="tas_sp,tas_cbs,tas_ats")
a = ap.parse_args()
# wdroot of the stored Table 1 runs (std_e16: TAS+CBS rerun with the 802.1Q guard-band credit)
WD0 = {"tas_sp": "e16", "tas_cbs": "std_e16", "tas_ats": "e16"}
jobs = []
for ti in [float(x) for x in a.tinst.split(",")]:
    for arch in a.archs.split(","):
        regs = ("per-flow", "interleaved") if arch == "tas_ats" else ("per-flow",)
        for sw, s in [(8, s) for s in range(4)] + [(12, s) for s in range(2)]:
            for sync in (False, True):
                for reg in regs:
                    j = ["e16_recovery_inet.py", "--arch", arch, "--switches", str(sw), "--flows", "60", "--seed", str(s),
                         "--regulator", reg, "--incidents", "3", "--fail", "--arms", "certified",
                         "--out", str(ROOT / "results" / f"e50_tinst{ti:g}_{arch}.jsonl")] + (["--sync"] if sync else [])
                    if ti == 0:
                        j += ["--reuse", "--wdroot", WD0[arch]]
                    else:
                        j += ["--tinst", f"{ti * 1e-3:g}", "--wdroot", "e50"]
                    jobs.append(j)
# longest first: large T_inst, TAS+ATS, 12 switches
jobs.sort(key=lambda j: (-float(j[j.index("--tinst") + 1]) if "--tinst" in j else 0, j[2] != "tas_ats", j[4] != "12"))
print(len(jobs), "jobs", flush=True)
log = ROOT / "results" / "e50_tinst.log"


def run(j):
    t = time.time()
    p = subprocess.run([PY, *j], cwd=ROOT / "experiments", capture_output=True, text=True)
    with open(log, "a") as fh:
        fh.write(("OK " if p.returncode == 0 else "FAIL ") + f"{time.time() - t:.0f}s " + " ".join(j) + "\n"
                 + ("" if p.returncode == 0 else p.stdout[-500:] + p.stderr[-1500:] + "\n"))


with ThreadPoolExecutor(a.workers) as ex:
    list(ex.map(run, jobs))
print("done", flush=True)
