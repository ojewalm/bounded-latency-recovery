"""E9: step separation Delta required by the revised P2 (proofs.tex), for
restore transitions (fallback -> original paths) on 12-switch rings, as a
function of the rate slack eta; and the cost of slack in certified flows."""
import json, random, statistics as st, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import argparse as _ap_arch
_pa = _ap_arch.ArgumentParser(add_help=False)
_pa.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
_aa, _rest = _pa.parse_known_args()
ARCH = _aa.arch
SFX = "" if ARCH == "cbs_ats" else f"_{ARCH}"
sys.argv = [sys.argv[0]] + _rest
from certnet.topology import configure as _configure  # noqa: E402
from certnet.fallback import compute_fallback
from certnet.nc_tsn import certify
from certnet.topology import random_flows, ring
from certnet.transition import plan_mixed, plan_unions, separation_time

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
rows = []
for seed in range(5):
    net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
    _configure(net, ARCH)
    random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=0.1)
    for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
        fb = compute_fallback(net, G, e)
        kept = [k for k in net.flows if k not in fb.shed]
        cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
        if not any(cur[k] != tgt[k] for k in kept):
            continue
        base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
        steps, intr, _ = plan_mixed(base, cur, tgt)
        if steps is None:
            continue
        us = plan_unions(base, cur, tgt, steps)
        row = {"seed": seed, "edge": list(e), "steps": len(steps)}
        try:
            separation_time(us, 0.01)
        except ValueError:          # unions not admissible jointly (no regulators)
            row["admissible"] = False
            rows.append(row)
            continue
        row["admissible"] = True
        for eta in (0.01, 0.05, 0.2):
            s = separation_time(us, eta)
            row[f"Delta_ms_{eta}"] = round(s["Delta"] * 1e3, 2)
        s = separation_time(us, 0.01)
        row.update({k + "_us": round(v * 1e6, 1) for k, v in s.items() if k in ("D", "W_max", "dhat_max")})
        rows.append(row)
out = ROOT / "results" / f"e9_separation{SFX}.jsonl"
out.write_text("\n".join(map(json.dumps, rows)) + "\n")
print(len(rows), "transitions", sum(r["admissible"] for r in rows), "admissible")
rows_all, rows = rows, [r for r in rows if r["admissible"]]
for k in ("steps", "D_us", "W_max_us", "dhat_max_us", "Delta_ms_0.01", "Delta_ms_0.05", "Delta_ms_0.2"):
    v = [r[k] for r in rows]
    print(f"{k:16s} median {st.median(v):9.2f}  max {max(v):9.2f}")
tot = [r["steps"] * r["Delta_ms_0.01"] for r in rows]
print("plan duration at eta=0.01 (ms): median", round(st.median(tot), 1), "max", round(max(tot), 1))

# cost of slack: sources keep their rates, regulators run at rate/(1-eta)
for eta in (0.0, 0.01, 0.05):
    ok = bnd = 0; n = 0
    for seed in range(5):
        net, G = ring(12, hosts_per_switch=2, chords=3, chord_seed=seed)
        _configure(net, ARCH)
        random_flows(net, G, 80, random.Random(seed), class_deadlines=DL, headroom=0.0)
        for f in net.flows.values():
            f.rate = f.rate / (1 - eta)
        c = certify(net); n += 1; ok += c.accepted
    print(f"eta {eta}: certified {ok}/{n} tightly packed flow sets (generated with zero headroom)")
