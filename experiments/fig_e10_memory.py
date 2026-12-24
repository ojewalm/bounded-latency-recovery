"""Figure e10_memory.pdf: delay of the probe flow across regimes (fan-in probe, 6 switches,
three cross hosts per regime, bursts of 20 frames), from results/e10c_sweep."""
import json, re
from pathlib import Path
import matplotlib
matplotlib.use("pdf")
import matplotlib.pyplot as plt
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "figures"
OUT.mkdir(parents=True, exist_ok=True)
NOSLACK, SLACK, SP = "#f47230", "#257de0", "#5c5c5c"
TEXT, GRID = "#333333", "#dddddd"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
                     "font.size": 8, "axes.edgecolor": "#888888", "axes.linewidth": 0.6,
                     "xtick.color": TEXT, "ytick.color": TEXT, "axes.labelcolor": TEXT,
                     "xtick.major.width": 0.6, "ytick.major.width": 0.6, "pdf.fonttype": 42})


def probe(tag):
    d = ROOT / "results" / "e10c_sweep" / tag
    vec = next((d / "results").glob("*.vec")).read_text().splitlines()
    vid = next(m.group(1) for ln in vec if (m := re.match(r'vector (\d+) Mem\.D\.app\[0\]\.sink packetLifeTime:vector', ln)))
    t, y = [], []
    for ln in vec:
        p = ln.split()
        if len(p) == 4 and p[0] == vid:
            t.append(float(p[2]) * 1e3); y.append(float(p[3]) * 1e6)
    return t, y


def row(arch, eta):
    for ln in (ROOT / "results" / f"e10c_sweep_{arch}.jsonl").read_text().splitlines():
        r = json.loads(ln)
        if r["switches"] == 6 and r["k"] == 20 and r["eta"] == eta:
            return r


ra, rg, rs = row("tas_ats", 0.0), row("tas_ats", 0.01), row("tas_sp", 0.0)
fig, ax = plt.subplots(figsize=(3.45, 1.7))
for tag, col in (("n6_F3_eta0.0_per_k20_d0.02_tas_ats", NOSLACK), ("n6_F3_eta0.01_per_k20_d0.02_tas_ats", SLACK),
                 ("n6_F3_eta0.0_per_k20_d0.02_tas_sp", SP)):
    t, y = probe(tag)
    ax.plot(t, y, color=col, lw=1.0, solid_joinstyle="round")
b, u = ra["bound_regime_us"], ra["bound_union_us"]
ax.axhline(b, color=TEXT, lw=0.8, ls=(0, (4, 2)))
ax.axhline(u, color=TEXT, lw=0.8, ls=(0, (1, 1.5)))
ax.text(1, b + 40, f"bound of each regime ({b:.0f} $\\mu$s)", color=TEXT, fontsize=6.5, va="bottom")
ax.text(1, u + 40, f"bound of two consecutive regimes ({u:.0f} $\\mu$s)", color=TEXT, fontsize=6.5, va="bottom")
for i in range(5):
    ax.axvline(20 + 20 * i, color=GRID, lw=0.6, zorder=0)
ax.text(119, 2500, "TAS+ATS, no slack", color=TEXT, fontsize=7, ha="right", va="bottom")
ax.text(119, 690, "TAS+ATS, 1% per hop", color=TEXT, fontsize=7, ha="right", va="bottom")
ax.text(119, 330, "TAS+SP", color=TEXT, fontsize=7, ha="right", va="top")
ax.set_xlim(0, 120); ax.set_ylim(0, 2900)
ax.set_xlabel("time (ms)"); ax.set_ylabel("delay ($\\mu$s)")
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", color=GRID, lw=0.5); ax.set_axisbelow(True)
fig.tight_layout(pad=0.2)
fig.savefig(OUT / "e10_memory.pdf")
print(ra["max_delay_us"], rg["max_delay_us"], rs["max_delay_us"], rs["bound_regime_us"])
