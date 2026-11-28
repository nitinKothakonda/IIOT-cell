"""Chart a simulated shift from simdata_out/*.csv:  python plot_shift.py  ->  simdata_out/shift_oee.png"""
import csv
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt

d = Path(__file__).resolve().parent / "simdata_out"
snap = [r for r in csv.DictReader(open(d / "oee_snapshots.csv")) if int(r["parts"]) >= 5]  # skip the first few parts
stops = list(csv.DictReader(open(d / "stops.csv")))
t = [datetime.fromisoformat(r["time"]) for r in snap]
fig, ax = plt.subplots(figsize=(11, 4.2), dpi=160)
for key, col, lw in [("oee", "#1f2937", 2.6), ("availability", "#2f8f5b", 1.4),
                     ("performance", "#c98a12", 1.4), ("quality", "#c8463d", 1.4)]:
    ax.plot(t, [float(r[key]) for r in snap], color=col, lw=lw, label=key.upper() if key == "oee" else key.capitalize())
for s in stops:
    a, b = datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])
    ax.axvspan(a, b, color="#9ca3af", alpha=0.25, lw=0)
    ax.text(a, 0.02, s["reason"].split()[0], fontsize=6.5, rotation=90, va="bottom", color="#4b5563")
f = snap[-1]
ax.set_ylim(0, 1.02)
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
ax.set_title(f"Simulated 8 h shift, sorting line (timing from a recorded Factory I/O run)   "
             f"final OEE {float(f['oee']):.0%}, {f['parts']} parts", fontsize=10, loc="left", pad=22)
ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), fontsize=8, ncol=4, frameon=False)
ax.grid(alpha=0.25)
for side in ("top", "right"):
    ax.spines[side].set_visible(False)
ax.set_xlabel("time (UTC)   grey bands = stops", fontsize=8)
fig.tight_layout()
fig.savefig(d / "shift_oee.png")
print("Saved", d / "shift_oee.png")
