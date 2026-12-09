"""Draw docs/architecture.png and docs/architecture.svg. Run: python scripts/draw_architecture.py"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

INK, INK2 = "#191919", "#666666"
PLAIN, ACCENT, STORE = "#f3f3f3", "#cce3fd", "#fff4d6"
OUT = Path(__file__).resolve().parents[1] / "docs"


def box(ax, x, y, w, h, title, sub="", fill=PLAIN, edge="#bdbdbd", lw=1.2):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                facecolor=fill, edgecolor=edge, linewidth=lw))
    ax.text(x + w / 2, y + h / 2 + (0.13 if sub else 0), title, ha="center", va="center", fontsize=10.5,
            color=INK, weight="bold")
    if sub:
        ax.text(x + w / 2, y + h / 2 - 0.2, sub, ha="center", va="center", fontsize=8.3, color=INK2)


def arrow(ax, x1, y1, x2, y2, label=""):
    ax.annotate("", (x2, y2), (x1, y1), arrowprops={"arrowstyle": "-|>", "color": INK2, "lw": 1.3})
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.12, label, ha="center", fontsize=8, color=INK2)


fig, ax = plt.subplots(figsize=(14.6, 6.9))
ax.set_xlim(0, 14.6); ax.set_ylim(0, 6.9); ax.axis("off")

box(ax, 0.2, 3.6, 1.8, 1.0, "Invoice PDFs", "text or scanned")
box(ax, 2.5, 3.6, 2.2, 1.0, "Extractor", "template pass + generic pass")
box(ax, 5.1, 3.6, 2.5, 1.0, "Validate + confidence", "agreement, checks, isotonic")
box(ax, 8.0, 3.6, 2.3, 1.0, "Re-rating engine", "contract math, no LLM", fill=ACCENT, edge="#257de0", lw=2)
box(ax, 10.8, 3.6, 2.9, 1.0, "Discrepancy explainer", "one sentence per finding")
box(ax, 10.8, 1.7, 2.9, 1.1, "Router", "cost-based threshold", fill=ACCENT, edge="#257de0", lw=2)
box(ax, 7.4, 0.3, 2.3, 0.9, "Approved", "pay as billed")
box(ax, 10.0, 0.3, 2.0, 0.9, "Auto-dispute", "pay contract amount")
box(ax, 12.3, 0.3, 1.6, 0.9, "Review queue", "Streamlit")
box(ax, 7.95, 5.1, 2.4, 0.85, "Contract store", "lanes, breaks, fuel, accessorials", fill=STORE)
box(ax, 5.0, 5.1, 2.7, 0.85, "Shipment records (TMS)", "id, weight, lane, services", fill=STORE)

arrow(ax, 2.0, 4.1, 2.5, 4.1)
arrow(ax, 4.7, 4.1, 5.2, 4.1)
arrow(ax, 7.5, 4.1, 8.0, 4.1)
arrow(ax, 10.3, 4.1, 10.8, 4.1)
arrow(ax, 12.25, 3.6, 12.25, 2.8)
arrow(ax, 9.15, 5.1, 9.15, 4.6)
arrow(ax, 6.35, 5.1, 6.35, 4.6, "")
arrow(ax, 7.7, 5.3, 8.1, 4.6)
arrow(ax, 10.8, 2.0, 8.6, 1.2)
ax.text(7.5, 1.45, "no findings, confident", fontsize=7.5, color=INK2)
arrow(ax, 11.6, 1.7, 11.0, 1.2)
arrow(ax, 13.0, 1.7, 13.1, 1.2)
ax.text(13.25, 1.35, "uncertain, large,\nwhole-invoice", fontsize=7.5, color=INK2)
ax.text(10.05, 1.35, "confident,\n≤ $250", fontsize=7.5, color=INK2)

ax.add_patch(FancyBboxPatch((0.2, 0.3), 6.7, 0.9, boxstyle="round,pad=0.02,rounding_size=0.12",
                            facecolor="white", edgecolor=INK2, linewidth=1, linestyle="--"))
ax.text(3.55, 0.75, "Audit log (hash-chained): extracted · re-rated · routed · reviewed · disputed",
        ha="center", va="center", fontsize=9, color=INK)
ax.text(0.2, 6.65, "Freight invoice audit engine", fontsize=13, color=INK, weight="bold")
ax.text(0.2, 6.35, "Built by Civion to demonstrate our approach. Company and data are illustrative.",
        fontsize=8.5, color=INK2)
fig.savefig(OUT / "architecture.png", dpi=150, bbox_inches="tight", facecolor="white")
fig.savefig(OUT / "architecture.svg", bbox_inches="tight", facecolor="white")
print("wrote", OUT / "architecture.png")
