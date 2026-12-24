"""E52 helper: re-analyse the stored INET runs of Table 1 (restoration: E15
certified arm; recovery: E16 certified arm with --fail, T_inst = 0) and dump the
per-packet ratio delay / bound of the union U(sigma), with the same assignment
as perpacket.per_packet. No new simulation (--reuse).

TAS+CBS uses the reruns with the 802.1Q credit (std_e15, std_e16), as
e50_tinst.py; TAS+SP and TAS+ATS use e15 and e16.

usage: python experiments/e52_ppdump.py --kind recovery|restore --arch tas_sp [--job i]
Writes results/e52/pp_<kind>_<arch>.npz (ratios, float64) and
results/e52/pp_<kind>_<arch>_rows.jsonl (one row per run, as the source script)."""
import argparse, json, runpy, sys
from bisect import bisect_right
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "experiments"
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(EXP))
import perpacket

OUT = ROOT / "results" / "e52"
OUT.mkdir(parents=True, exist_ok=True)
CAP = []          # one array of ratios per per_packet call
_orig = perpacket.per_packet


def per_packet(arr, bounds_seq, t_steps, t_inst, Delta, deadlines):
    n = len(t_steps)
    edges = [t_steps[0] - Delta / 2] + [t + t_inst + Delta / 2 for t in t_steps]
    rr = []
    for k, pts in arr.items():
        if k not in deadlines:
            continue
        for t, d in pts:
            b = bounds_seq[bisect_right(edges, t - d)].get(k)
            if b is not None:
                rr.append(d / b)
    CAP.append(np.array(rr))
    return _orig(arr, bounds_seq, t_steps, t_inst, Delta, deadlines)


perpacket.per_packet = per_packet


def jobs(kind, arch):
    """Same job list as run_perpacket.py (one job per scenario and phase setting)."""
    out = []
    if kind == "restore":
        src = ROOT / "results" / f"e15_baselines_{arch}.jsonl"
        seen = set()
        for l in open(src):
            r = json.loads(l)
            key = (r["topo"], r["seed"], r["sync"], r["regulator"])
            if r["arm"] != "certified" or key in seen:
                continue
            seen.add(key)
            out.append(["e15_transition_baselines.py", "--arch", arch, "--topo", r["topo"], "--seed", str(r["seed"]),
                        "--regulator", r["regulator"], "--reuse", "--arms", "certified",
                        "--wdroot", "std_e15" if arch == "tas_cbs" else "e15"] + (["--sync"] if r["sync"] else []))
    else:
        src = ROOT / "results" / f"e50_tinst0_{arch}.jsonl"
        seen = set()
        for l in open(src):
            r = json.loads(l)
            key = (r["switches"], r["seed"], r["sync"], r["regulator"])
            if key in seen:
                continue
            seen.add(key)
            out.append(["e16_recovery_inet.py", "--arch", arch, "--switches", str(r["switches"]), "--flows", "60",
                        "--seed", str(r["seed"]), "--regulator", r["regulator"], "--fail", "--reuse", "--arms", "certified",
                        "--incidents", "3", "--wdroot", "std_e16" if arch == "tas_cbs" else "e16"] + (["--sync"] if r["sync"] else []))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True, choices=["recovery", "restore"])
    ap.add_argument("--arch", required=True)
    ap.add_argument("--part", default=None, help="i/n: every n-th job from i (parallel parts)")
    a = ap.parse_args()
    sfx = "" if not a.part else "_part" + a.part.replace("/", "of")
    rows_p = OUT / f"pp_{a.kind}_{a.arch}{sfx}_rows.jsonl"
    rows_p.write_text("")
    J = jobs(a.kind, a.arch)
    if a.part:
        i, n = map(int, a.part.split("/"))
        J = J[i::n]
    for j in J:
        before = len(CAP)
        sys.argv = [str(EXP / j[0])] + j[1:] + ["--out", str(rows_p)]
        try:
            runpy.run_path(str(EXP / j[0]), run_name="__main__")
        except SystemExit as e:
            if e.code not in (None, 0):
                print("FAIL", j, e.code, flush=True)
        print(" ".join(j[1:]), "runs", len(CAP) - before, flush=True)
        np.savez_compressed(OUT / f"pp_{a.kind}_{a.arch}{sfx}.partial.npz", *CAP)   # incremental, for a time-limited run
    rows = [json.loads(l) for l in open(rows_p)]
    assert len(rows) == len(CAP), (len(rows), len(CAP))
    np.savez_compressed(OUT / f"pp_{a.kind}_{a.arch}{sfx}.npz", *CAP)
    allr = np.concatenate(CAP)
    print(a.kind, a.arch, "runs", len(rows), "packets", allr.size, "max", allr.max(),
          "row max", max(r["pp_max_over_union_bound"] for r in rows), flush=True)
