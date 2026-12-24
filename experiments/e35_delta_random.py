"""E35: refined separation Delta (eta = 1%) of the random-step plans of E11/E13, recomputed
from their certified states without running INET. Usage: e35_delta_random.py <experiment> <seed>."""
import runpy, sys, inspect
from pathlib import Path
R = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, R + "/src")
import certnet.inet_transition as it
from certnet.transition import separation_time_decrease
class Stop(Exception): pass
G = {}
def stop(*a, **k):
    G.update(inspect.currentframe().f_back.f_globals); raise Stop()
it.export_transition = stop
exp, seed = sys.argv[1], sys.argv[2]
sys.argv = [exp, "--seed", seed]
try:
    runpy.run_path(f"{R}/experiments/{exp}.py", run_name="__main__")
except Stop:
    pass
net, states = G["net"], G["states"]
def mk(s):
    n = net.copy()
    if isinstance(s, tuple):
        fs, sl = s
        for l, v in sl.items():
            n.ports[l].idle_slope = {**n.ports[l].idle_slope, "A": v}
    else:
        fs = s
    n.flows = {k: net.flows[k] for k in fs}
    return n
if isinstance(states[0], tuple):
    us = [mk(states[0])] + [mk((states[k-1][0] | states[k][0], {l: min(states[k-1][1][l], states[k][1][l]) for l in states[k][1]})) for k in range(1, len(states))] + [mk(states[-1])]
else:
    us = [mk(states[0])] + [mk(states[k-1] | states[k]) for k in range(1, len(states))] + [mk(states[-1])]
d = separation_time_decrease(us, 0.01)
import json
print(json.dumps({"experiment": exp, "seed": int(seed), "Delta_ms": round(d["Delta"] * 1e3, 3)}))
