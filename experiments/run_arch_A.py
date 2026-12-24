"""Job queue of fork A's per-architecture reruns (2 jobs in parallel).
Skips E1 runs whose result exists with sim-time 1 s."""
import subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
jobs = []


def e1_dir(arch, ir, sync, sw, fl, seed, hosts=1, chords=0, zonal=False):
    name = ("e1_zonal" if zonal else "e1") + f"_s{sw}_f{fl}_seed{seed}" + ("_sync" if sync else "") \
        + (f"_h{hosts}c{chords}" if (hosts, chords) != (1, 0) else "") + ("_irport" if ir else "") + f"_{arch}"
    return ROOT / "results" / name


for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    for ir in ((False, True) if arch == "tas_ats" else (False,)):
        for sync in (False, True):
            cfgs = [(8, 60, s, 1, 0, False) for s in range(5)] + [(20, 200, s, 2, 6, False) for s in range(2)] \
                + [(6, 60, s, 4, 0, True) for s in range(3)]
            for sw, fl, seed, h, c, z in cfgs:
                d = e1_dir(arch, ir, sync, sw, fl, seed, h, c, z)
                if (d / "e1.json").exists() and "sim-time-limit = 1.0s" in (d / "omnetpp.ini").read_text():
                    continue
                args = ["--arch", arch, "--switches", str(sw), "--flows", str(fl), "--seed", str(seed),
                        "--hosts", str(h), "--chords", str(c)] + (["--topo", "zonal"] if z else []) \
                    + (["--ir"] if ir else []) + (["--sync"] if sync else [])
                jobs.append(["e1_bound_vs_inet.py", *args, "--run"])
# probes: E10 (4-switch line, three regimes)
for arch in ("tas_sp", "tas_cbs"):
    for d in (0.002, 0.005, 0.01, 0.02, 0.05):
        jobs.append(["e10_memory_inet.py", "--arch", arch, "--delta", str(d)])
for reg in ("per", "group"):
    jobs.append(["e10_memory_inet.py", "--arch", "tas_ats", "--regulator", reg, "--delta", "0.05"])
    for d in (0.002, 0.005, 0.01, 0.02, 0.05):
        jobs.append(["e10_memory_inet.py", "--arch", "tas_ats", "--regulator", reg, "--eta", "0.01", "--graded", "--delta", str(d)])
# E10b / E27 sweep: lines of 4-10 switches, bursts of 5-40 frames, 20 ms apart
for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    regs = ("per", "group") if arch == "tas_ats" else ("per",)
    for n in (4, 6, 8, 10):
        for k in (5, 10, 20, 40):
            for reg in regs:
                jobs.append(["e10b_long_probe.py", "--arch", arch, "--switches", str(n), "--k", str(k), "--regulator", reg,
                             "--wdroot", "e27", "--out", str(ROOT / "results" / f"e27_probe_sweep_{arch}.jsonl")])
    if arch == "tas_ats":
        for n in (6, 8, 10):
            jobs.append(["e10b_long_probe.py", "--arch", arch, "--switches", str(n), "--k", "20", "--eta", "0.01",
                         "--wdroot", "e27", "--out", str(ROOT / "results" / f"e27_probe_sweep_{arch}.jsonl")])
# E41: flow with slack behind a flow without slack
for arch in ("tas_sp", "tas_cbs"):
    for k in (10, 20):
        jobs.append(["e41_crossflow_inet.py", "--arch", arch, "--arm", "per", "--k", str(k)])
for arm in ("ir", "per", "ir-graded"):
    for k in (10, 20):
        jobs.append(["e41_crossflow_inet.py", "--arch", "tas_ats", "--arm", arm, "--k", str(k)])
    jobs.append(["e41_crossflow_inet.py", "--arch", "tas_ats", "--arm", arm, "--k", "20", "--delta", "0.01"])
# E11 random start/stop, E13 slope steps (tas_cbs only)
for arch in ("tas_sp", "tas_cbs", "tas_ats"):
    for seed in range(5):
        for sync in (False, True):
            arms = [[]] + ([["--slack", "0.01", "--graded"]] if arch == "tas_ats" else [])
            for arm in arms:
                jobs.append(["e11_random_reconfig.py", "--arch", arch, "--seed", str(seed), *arm] + (["--sync"] if sync else []))
for seed in range(5):
    for sync in (False, True):
        jobs.append(["e13_slope_reconfig.py", "--arch", "tas_cbs", "--seed", str(seed)] + (["--sync"] if sync else []))

only = sys.argv[1] if len(sys.argv) > 1 else None
if only:
    jobs = [j for j in jobs if j[0].startswith(only)]
log = ROOT / "results" / "arch_A.log"


def run(j):
    r = subprocess.run([PY, str(ROOT / "experiments" / j[0]), *j[1:]], cwd=ROOT, capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if l.startswith("{")]
    with open(log, "a") as fh:
        fh.write(("OK " if r.returncode == 0 else "FAIL ") + " ".join(j) + "\n" + (line[-1] if line else (r.stdout[-500:] + r.stderr[-1500:])) + "\n")


print(len(jobs), "jobs", flush=True)
with ThreadPoolExecutor(2) as ex:
    list(ex.map(run, jobs))
print("done")
