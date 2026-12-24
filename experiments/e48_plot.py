"""Figure of the E48 spacing sweep: largest maximum observed delay of the victim
over the 3 seeds, divided by its bound in its configuration (v_over_cfg),
against the step spacing in multiples of the drain wait (dt_ms / drain_ms),
up to the separation Delta (arm 'delta').
Writes figures/e48_spacing.pdf."""
import json
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, NullFormatter, NullLocator

ROOT = Path(__file__).resolve().parents[1]
plt.rcParams.update({"font.size": 7, "axes.labelsize": 7, "xtick.labelsize": 7, "ytick.labelsize": 7,
                     "legend.fontsize": 7, "pdf.fonttype": 42, "ps.fonttype": 42, "font.family": "serif", "mathtext.fontset": "dejavuserif",
                     "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6})
fig, ax = plt.subplots(figsize=(3.4, 2.0))
style = {"tas_sp": dict(color="black", marker="o", ls="-", label="TAS+SP", mfc="black"),
         "tas_cbs": dict(color="0.45", marker="s", ls="--", label="TAS+CBS", mfc="white")}
xdelta = []
for arch, st in style.items():
    pts = defaultdict(float)
    for l in open(ROOT / "results" / f"e48_spacing_sweep_{arch}.jsonl"):
        r = json.loads(l)
        x = round(r["dt_ms"] / r["drain_ms"], 3)
        pts[x] = max(pts[x], r["v_over_cfg"])
        if r["arm"] == "delta":
            xdelta.append(x)
    xs = sorted(pts)
    ax.plot(xs, [pts[x] for x in xs], lw=1.0, ms=3.5, mew=0.8, **st)
ax.axhline(1.0, color="0.5", ls=(0, (5, 3)), lw=0.6)
ax.set_xscale("log")
ax.set_xlim(0.9, 32)
ax.set_ylim(0, 8.2)
ticks = [1, 2, 3, 5, 10, 20, 27]
ax.xaxis.set_major_locator(FixedLocator(ticks))
ax.xaxis.set_minor_locator(NullLocator())
ax.set_xticklabels([str(t) for t in ticks])
ax.xaxis.set_minor_formatter(NullFormatter())
ax.set_xlabel("step spacing / drain wait")
ax.set_ylabel("max delay / bound")
ax.annotate("drain wait", xy=(1.0, 7.5), xytext=(1.35, 7.3), fontsize=7, va="center",
            arrowprops=dict(arrowstyle="-", lw=0.5, color="0.3"))
xd = max(xdelta)
ax.annotate(r"$\Delta$", xy=(xd, 0.25), xytext=(xd, 2.6), fontsize=7, ha="center",
            arrowprops=dict(arrowstyle="->", lw=0.5, color="0.3"))
ax.text(14, 1.15, "max delay = bound", fontsize=7, ha="right", va="bottom", color="0.3")
ax.legend(frameon=False, loc="upper right", bbox_to_anchor=(1.0, 0.95), handlelength=2.2)
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
fig.tight_layout(pad=0.2)
(ROOT / "figures").mkdir(parents=True, exist_ok=True)
fig.savefig(ROOT / "figures" / "e48_spacing.pdf")
print("saved")
