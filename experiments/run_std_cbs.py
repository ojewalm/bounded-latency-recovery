"""Rerun every TAS+CBS simulation with the credit of 802.1Q 8.6.8.2, which
grows in the implicit guard band (INET accumulateCreditInGuardBand = true).
Results replace results/*_tas_cbs.jsonl; the runs with frozen credit are kept
in results/frozen_guard_tas_cbs/."""
import subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
PY = sys.executable
A = ["--arch", "tas_cbs"]
jobs = []
out = lambda name: ["--out", str(RES / f"{name}_tas_cbs.jsonl")]
SYNC = ([], ["--sync"])

# installed states (E1): rings of 8 and 20 switches, zonal topology
for y in SYNC:
    for sw, fl, s, h, c, z in [(8, 60, s, 1, 0, False) for s in range(5)] + [(20, 200, s, 2, 6, False) for s in range(2)] \
            + [(6, 60, s, 4, 0, True) for s in range(3)]:
        jobs.append(["e1_bound_vs_inet.py", *A, "--switches", str(sw), "--flows", str(fl), "--seed", str(s),
                     "--hosts", str(h), "--chords", str(c), *(["--topo", "zonal"] if z else []), *y, "--run"])
# restoration (Table 1), 19 scenarios x 2 phase settings
scen = [("ring12", s) for s in range(10)] + [("ring20", s) for s in range(4)] + [("zonal", s) for s in range(5)]
for topo, s in scen:
    for y in SYNC:
        jobs.append(["e15_transition_baselines.py", *A, "--topo", topo, "--seed", str(s), "--wdroot", "std_e15",
                     *y, *out("e15_baselines")])
# recovery, installation spread, chained restoration, second failure
cfg = [(8, s) for s in range(4)] + [(12, s) for s in range(2)]
for sw, s in cfg:
    for y in SYNC:
        base = ["--switches", str(sw), "--flows", "60", "--seed", str(s), "--incidents", "3", *y]
        jobs.append(["e16_recovery_inet.py", *A, *base, "--fail", "--arms", "certified,nosep", "--wdroot", "std_e16",
                     *out("e16_recovery_fail")])
        for ti in ("1e-3", "5e-3"):
            jobs.append(["e16_recovery_inet.py", *A, *base, "--fail", "--arms", "certified", "--tinst", ti,
                         "--wdroot", "std_e31", *out("e31_install")])
        jobs.append(["e16_recovery_inet.py", *A, *base, "--fail", "--chain", "--arms", "certified",
                     "--wdroot", "std_e32", *out("e32_chain")])
        jobs.append(["e42_second_failure_inet.py", *A, *base, "--wdroot", "std_e42", *out("e42_second_failure")])
for s in range(4):
    for y in SYNC:
        jobs.append(["e22_onestep_recovery.py", *A, "--switches", "8", "--flows", "60", "--seed", str(s), *y,
                     *out("e22_onestep")])
jobs.append(["e34_settle.py", *A])
# bursty restorations
for s in range(5):
    for b in (4, 8):
        for arm in ("naive", "certified"):
            for y in SYNC:
                jobs.append(["e19_bursty_restore.py", *A, "--seed", str(s), "--burst", str(b), "--arm", arm, *y,
                             *out("e19_bursty")])
# class B and longer gate windows
for s in range(5):
    for y in SYNC:
        jobs.append(["e18_classb.py", *A, "--seed", str(s), *y, *out("e18_classb")])
        for per, cl in (("500e-6", "25e-6"), ("1e-3", "60e-6")):
            for fl in ([], ["--flutter", "2e-3"]):
                jobs.append(["e33_classb_cdt.py", *A, "--seed", str(s), "--period", per, "--closed", cl, *y, *fl,
                             *out("e33_classb_cdt")])
jobs.append(["e30_classb_planner.py", *A])
# constructed transitions
for k in (40, 80, 160):
    for g, v in ((150, 300), (100, 350), (200, 250)):
        jobs.append(["e10d_tfa_probe.py", *A, "--fanin", "3", "--k", str(k), "--grate", f"{g}e6", "--vrate", f"{v}e6",
                     "--vpayload", "1000", "--wdroot", "std_e10d", *out("e10d_tfa_probe")])
for eps in ("50e-6", "3e-3", "7e-3", "15210e-6", "47.3e-3"):
    jobs.append(["e10e_separation_needed.py", *A, "--k", "80", "--grate", "100e6", "--vrate", "350e6", "--eps", eps,
                 "--wdroot", "std_e10e", *out("e10e_separation_needed")])
for N in (4, 6, 8, 10):
    for k in (5, 10, 20, 40):
        jobs.append(["e10c_fanin_probe.py", *A, "--eta", "0.0", "--switches", str(N), "--k", str(k), "--fanin", "3",
                     "--wdroot", "std_e10c", *out("e10c_sweep")])
for s in range(5):
    jobs.append(["e44_failure_construct.py", *A, "--k", "80", "--vrate", "1e8", "--seed", str(s),
                 "--wdroot", "std_e44", *out("e44_failure_construct")])
# random start/stop and slope steps (logged to results/std_cbs_arch.log)
for s in range(5):
    for y in SYNC:
        jobs.append(["e11_random_reconfig.py", *A, "--seed", str(s), *y])
        jobs.append(["e13_slope_reconfig.py", *A, "--seed", str(s), *y])
# adversarial search over phases and spacing
for sc in ("restore", "rebalance"):
    for s in (0, 1):
        jobs.append(["e25_adversarial.py", *A, "--scenario", sc, "--seed", str(s), "--arm", "naive",
                     *out("e25_adversarial")])
        if sc == "rebalance":
            jobs.append(["e25_adversarial.py", *A, "--scenario", sc, "--seed", str(s), "--arm", "oneshot",
                         *out("e25_adversarial")])

only = sys.argv[1] if len(sys.argv) > 1 else None
if only:
    jobs = [j for j in jobs if j[0].startswith(only)]
log = RES / "std_cbs.log"


def run(j):
    r = subprocess.run([PY, str(ROOT / "experiments" / j[0]), *j[1:]], cwd=ROOT, capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if l.startswith("{")]
    with open(log, "a") as fh:
        fh.write(("OK " if r.returncode == 0 else "FAIL ") + " ".join(j) + "\n"
                 + (line[-1] if line else (r.stdout[-300:] + r.stderr[-1200:])) + "\n")


print(len(jobs), "jobs", flush=True)
with ThreadPoolExecutor(6) as ex:
    list(ex.map(run, jobs))
print("done", flush=True)
