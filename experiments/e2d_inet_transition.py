"""E2d: transitions executed in INET. Restore scenario (fallback paths ->
original paths) on a 12-switch meshed ring. Variants:
  planned     versioned, mixed MBB/BBM plan, one step every dt
  oneshot     versioned, all moving flows switch at the same instant
  unversioned per-node forwarding updates in the order of plan_sequence
Per flow: max delay vs deadline and vs certified bound, packets lost."""
import argparse, json, math, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e1_bound_vs_inet import parse_sca, run_inet, wire_be
from certnet.fallback import compute_fallback
from certnet.inet_export import snap_frames, wire_bits, payload_bytes
from certnet.inet_transition import export_transition
from certnet.nc_tsn import certify
from certnet.topology import default_port, random_flows, ring
from certnet.transition import nodes_to_update, oneshot_versioned_ok, plan_mixed, plan_sequence, plan_unions, separation_time, separation_time_decrease

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}
ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--flows", type=int, default=60)
ap.add_argument("--headroom", type=float, default=0.1)
ap.add_argument("--dt", default="0.002", help="seconds between steps, or 'auto' for the separation of Lemma W")
ap.add_argument("--slack", type=float, default=0.0, help="sources send at (1 - slack) of the regulated rate (A7)")
ap.add_argument("--be-rate", type=float, default=100e6)
ap.add_argument("--sync", action="store_true")
a = ap.parse_args()

port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
net, G = ring(12, port_factory=port, chords=3, chord_seed=a.seed)
random_flows(net, G, a.flows, random.Random(a.seed), frame_range=(1000, 12000), class_deadlines=DL, headroom=a.headroom)
snap_frames(net)
assert certify(net).accepted, "snapped set not certified"
chosen = None
for e in [x for x in sorted(G.edges()) if x[0][0] == "s" and x[1][0] == "s"]:
    fb = compute_fallback(net, G, e)
    kept = [k for k in net.flows if k not in fb.shed]
    cur = {k: fb.paths[k] for k in kept}; tgt = {k: list(net.flows[k].path) for k in kept}
    if not any(cur[k] != tgt[k] for k in kept):
        continue
    base = net.copy(); base.flows = {k: base.flows[k] for k in kept}
    steps, intr, _ = plan_mixed(base, cur, tgt)
    if intr and not oneshot_versioned_ok(base, cur, tgt):
        order = plan_sequence(base, cur, tgt)[0] if len(nodes_to_update(cur, tgt)) <= 7 else None
        order = order or sorted(nodes_to_update(cur, tgt))
        chosen = (e, base, cur, tgt, steps, intr, order)
        break
assert chosen, "no scenario with interruptions found"
e, base, cur, tgt, steps, intr, order = chosen
moving = [k for k in cur if cur[k] != tgt[k]]
print("edge", e, "flows", len(cur), "moving", moving, "plan", steps, "interrupted", intr, "node order", order)
bounds_cur = certify(base.__class__(base.ports, {k: f for k, f in base.flows.items()}, base.hosts)).flow_bounds
summary = {}
if a.dt in ("auto", "autodec"):
    assert a.slack > 0, "--dt auto needs --slack > 0"
    fn = separation_time if a.dt == "auto" else separation_time_decrease
    sep = fn(plan_unions(base, cur, tgt, steps), a.slack)
    dt = sep["Delta"]
    print("separation", {k: round(v * 1e3, 3) for k, v in sep.items()}, "ms", flush=True)
else:
    dt = float(a.dt)
variants = [("planned", "versioned", steps, None, dt),
            ("oneshot", "versioned", [("mbb", k) for k in moving], None, 0.0)]
if order:
    variants.append(("unversioned", "unversioned", [], order, dt))
for vname, mode, st, nodeord, dt in variants:
    n_steps = len(st) if mode == "versioned" else len(nodeord)
    t0 = 0.05; sim = t0 + n_steps * dt + 0.05
    tag = ("_sync" if a.sync else "") + (f"_slack{a.slack}" if a.slack else "") + (f"_dt{a.dt}" if a.dt in ("auto", "autodec") else "")
    wd = ROOT / "results" / f"e2d_seed{a.seed}{tag}_{vname}"
    for f in base.flows.values():
        f.path = list(cur[f.name])
    export_transition(base, cur, tgt, wd, mode, st, t0, dt, sim, seed=a.seed, be_rate=a.be_rate, node_order=nodeord, sync=a.sync, slack=a.slack)
    import re
    sca = run_inet(wd, sim)
    meas = {}
    ini = (wd / "omnetpp.ini").read_text()
    names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    txt = sca.read_text()
    for h, i, stat, v in re.findall(r'^scalar \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:(max|count) (\S+)', txt, re.M):
        nm = names.get((h, int(i)))
        if nm:
            meas.setdefault(nm, {})[stat] = float(v)
    offs = {n: float(o) for n, o in re.findall(r'display-name = "(\S+)"\n\*\.\S+\.io\.destAddress[^\n]*\n[^\n]*\n[^\n]*\n[^\n]*\n\*\.\S+initialProductionOffset = (\S+)ns', ini)}
    rows = []
    for k, f in base.flows.items():
        m = meas.get(k, {})
        interval = wire_bits(payload_bytes(f.max_packet)) / (f.rate * (1 - a.slack))
        expected = math.floor((sim - offs.get(k, 0) * 1e-9) / interval) + 1 if k in offs else None
        rows.append({"flow": k, "deadline_us": f.deadline * 1e6, "max_us": m.get("max", float("nan")) * 1e6,
                     "count": m.get("count", 0), "expected": expected, "moving": k in moving, "interrupted": k in intr})
    miss = [r for r in rows if r["max_us"] > r["deadline_us"]]
    lost = sum(max(0, (r["expected"] or 0) - r["count"]) for r in rows)
    summary[vname] = {"deadline_misses": len(miss), "miss_flows": [r["flow"] for r in miss],
                      "max_over_deadline": max(r["max_us"] / r["deadline_us"] for r in rows if r["count"]),
                      "packets_lost_approx": lost,
                      "lost_by_flow": {r["flow"]: (r["expected"] or 0) - r["count"] for r in rows if (r["expected"] or 0) - r["count"] > 1}}
    print(vname, json.dumps(summary[vname]), flush=True)
(ROOT / "results" / f"e2d_seed{a.seed}{tag}.json").write_text(json.dumps({"edge": e, "moving": moving, "plan": steps,
    "interrupted": intr, "order": order, "summary": summary}, indent=1, default=list))
