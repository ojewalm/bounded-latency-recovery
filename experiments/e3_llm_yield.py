"""E3 pilot: does counterexample feedback raise the yield of an open-weight
LLM proposer over binary accept/reject feedback?

Incident = single switch-switch link failure on a meshed ring; the starting
state is the greedy certified fallback (already a strong baseline). The LLM may
admit shed flows, reroute admitted flows and shed admitted flows. Episode: up
to --calls proposals, stop at the first certified proposal.

Value of a state = sum of priorities of admitted flows. Gain = value(accepted)
- value(fallback); a certified proposal may have negative gain (it is still
safe; the executor would keep the fallback if gain <= 0).
Output: one JSON line per (incident, mode) in results/e3_pilot.jsonl.
"""
import argparse
import copy
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from certnet.agent import describe_incident, run_loop  # noqa: E402
from certnet.fallback import apply_failure, compute_fallback  # noqa: E402
from certnet.llm import OllamaProposer  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.topology import random_flows, ring  # noqa: E402

DL = {3: 200e-6, 2: 400e-6, 1: 800e-6}


def value(net):
    return sum(f.priority for f in net.flows.values())


def incidents(n_switches, chords, n_flows, seeds):
    for seed in seeds:
        net, G = ring(n_switches, chords=chords, chord_seed=seed)
        random_flows(net, G, n_flows, random.Random(seed), class_deadlines=DL)
        for e in sorted(G.edges()):
            if not (e[0].startswith("s") and e[1].startswith("s")):
                continue
            fb = compute_fallback(net, G, e)
            if not fb.shed:
                continue
            st = apply_failure(net, e)
            st.flows = {}
            for k, p in fb.paths.items():
                g = copy.copy(net.flows[k])
                g.path = list(p)
                st.flows[k] = g
            assert certify(st).accepted
            yield seed, e, net, G, fb, st


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--switches", type=int, default=12)
    ap.add_argument("--chords", type=int, default=3)
    ap.add_argument("--flows", type=int, default=50)
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 1])
    ap.add_argument("--max-incidents", type=int, default=10)
    ap.add_argument("--calls", type=int, default=4)
    ap.add_argument("--out", default=str(ROOT / "results" / "e3_pilot.jsonl"))
    a = ap.parse_args()
    out = Path(a.out)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            done.add((r["seed"], tuple(r["edge"]), r["mode"]))
    n = 0
    for seed, e, net, G, fb, st in incidents(a.switches, a.chords, a.flows, a.seeds):
        if n >= a.max_incidents:
            break
        n += 1
        cat = {k: net.flows[k] for k in fb.shed}
        inc = describe_incident(st, G, e, fb.shed, cat)
        for mode in ("counterexample", "binary"):
            if (seed, tuple(e), mode) in done:
                continue
            P = OllamaProposer(seed=seed)
            t0 = time.perf_counter()
            res = run_loop(st, G, cat, inc, P, mode=mode, max_iters=a.calls, time_budget_s=1e9)
            fbk = [h["feedback"] for h in res.history]
            row = {"seed": seed, "edge": list(e), "mode": mode, "flows": len(net.flows),
                   "affected": len(fb.affected), "shed": len(fb.shed),
                   "accepted": res.accepted_state is not None, "calls": len(res.history),
                   "malformed": sum("malformed" in f for f in fbk),
                   "rejected_by_certifier": sum((not f.get("accepted")) and "malformed" not in f for f in fbk),
                   "gain": (value(res.accepted_state) - value(st)) if res.accepted_state else None,
                   "readmitted": (sorted(set(res.accepted_state.flows) & set(fb.shed)) if res.accepted_state else []),
                   "wall_s": time.perf_counter() - t0, "llm": P.calls, "history": res.history}
            with out.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
            print(seed, e, mode, "accepted" if row["accepted"] else "no", "gain", row["gain"],
                  "malformed", row["malformed"], f"{row['wall_s']:.0f}s", flush=True)
