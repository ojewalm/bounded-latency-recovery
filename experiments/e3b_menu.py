"""E3b pilot: menu interface. LLM (counterexample vs binary feedback, 4 calls)
vs menu local search at 4 calls and at 2000 calls. Gain = total priority
admitted minus fallback's. One JSON line per (incident, method)."""
import argparse, json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments"))
from e3_llm_yield import incidents  # noqa: E402
from certnet.llm import OllamaMenuProposer  # noqa: E402
from certnet.menu import MenuSearch, build_menu, run_menu_loop  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--max-incidents", type=int, default=10)
ap.add_argument("--calls", type=int, default=4)
ap.add_argument("--seeds", type=int, nargs="+", default=[0, 1])
ap.add_argument("--no-llm", action="store_true")
ap.add_argument("--model", default="qwen2.5:7b-instruct")
ap.add_argument("--tag", default="")
ap.add_argument("--out", default=str(ROOT / "results" / "e3b_menu.jsonl"))
a = ap.parse_args()
out = Path(a.out)
done = {(r["seed"], tuple(r["edge"]), r["method"]) for r in map(json.loads, out.read_text().splitlines())} if out.exists() else set()
n = 0
for seed, e, net, G, fb, st in incidents(12, 3, 50, a.seeds):
    if n >= a.max_incidents:
        break
    n += 1
    menu = build_menu(st, G, e, fb.shed, {k: net.flows[k] for k in fb.shed})
    methods = [("search@%d" % a.calls, lambda: MenuSearch(menu, st), "binary", a.calls),
               ("search@2000", lambda: MenuSearch(menu, st), "binary", 2000)]
    if not a.no_llm:
        methods += [("llm-cex" + a.tag, lambda: OllamaMenuProposer(model=a.model, seed=seed), "counterexample", a.calls),
                    ("llm-binary" + a.tag, lambda: OllamaMenuProposer(model=a.model, seed=seed), "binary", a.calls)]
    for name, mk, mode, budget in methods:
        if (seed, tuple(e), name) in done:
            continue
        P = mk(); t0 = time.perf_counter()
        r = run_menu_loop(st, menu, P, mode, budget)
        fbk = [h["feedback"] for h in r.history]
        row = {"seed": seed, "edge": list(e), "method": name, "shed": len(fb.shed), "movable": len(menu.movable),
               "gain": r.best_value - r.base_value, "calls": r.certify_calls, "first_accept": r.first_accept_call,
               "accepted_calls": sum(bool(f.get("accepted")) for f in fbk),
               "malformed": sum("malformed" in f for f in fbk), "wall_s": time.perf_counter() - t0,
               "llm": getattr(P, "calls", None), "history": r.history if name.startswith("llm") else None}
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        print(seed, e, name, "gain", row["gain"], "acc", row["accepted_calls"], "malf", row["malformed"],
              f"{row['wall_s']:.1f}s", flush=True)
