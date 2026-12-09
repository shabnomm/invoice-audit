"""Figures for the README and case study (static PNG, light surface)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def calibration(conf, correct, raw, path: Path, ece: float, n: int, bins: int = 10):
    fig, (ax, axh) = plt.subplots(2, 1, figsize=(6.2, 6.4), gridspec_kw={"height_ratios": [3, 1]}, sharex=True)
    edges = np.linspace(0, 1, bins + 1)
    for scores, color, label, marker in ((raw, ORANGE, "Before isotonic (logistic score)", "s"),
                                         (conf, BLUE, f"After isotonic (ECE {ece:.3f})", "o")):
        xs, ys = [], []
        for lo, hi in zip(edges[:-1], edges[1:]):
            m = (scores >= lo) & ((scores < hi) if hi < 1 else (scores <= hi))
            if m.sum() >= 5:
                xs.append(scores[m].mean()); ys.append(correct[m].mean())
        ax.plot(xs, ys, marker=marker, color=color, linewidth=2, markersize=7, label=label)
    ax.plot([0, 1], [0, 1], color=INK2, linestyle="--", linewidth=1, label="Perfect calibration")
    ax.set_ylabel("Share of fields actually correct", color=INK)
    ax.set_title(f"Field confidence vs accuracy, held-out test ({n:,} fields)", color=INK, fontsize=11, loc="left")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax.set_xlim(0, 1.02); ax.set_ylim(0, 1.02)
    _style(ax)
    axh.hist(conf, bins=edges, color=BLUE, edgecolor="white", linewidth=2)
    axh.set_yscale("log")
    axh.set_xlabel("Calibrated confidence", color=INK)
    axh.set_ylabel("Fields (log)", color=INK)
    _style(axh)
    _save(fig, path)


def threshold_cost(sw_dev, sw_test, thr, path: Path, n_dev: int, n_test: int):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), sharey=False)
    for ax, sw, name, n in ((axes[0], sw_dev, "Development (threshold chosen here)", n_dev),
                            (axes[1], sw_test, "Held-out test (scored once)", n_test)):
        t = [r["threshold"] for r in sw]
        per100 = 100 / n
        ax.plot(t, [r["total_cost"] * per100 for r in sw], color="#bdbdbd", linewidth=6, label="Total",
                solid_capstyle="round")
        ax.plot(t, [r["review_cost"] * per100 for r in sw], color=BLUE, linewidth=2, label="Review time")
        ax.plot(t, [r["missed"] * per100 for r in sw], color=ORANGE, linewidth=2, label="Overcharges paid uncaught")
        ax.plot(t, [r["wrongful_disputes"] * 50 * per100 for r in sw], color=AQUA, linewidth=2,
                label="Wrongful disputes")
        best = min(sw, key=lambda r: abs(r["threshold"] - thr))
        ax.axvline(thr, color=INK2, linestyle=":", linewidth=1)
        ax.annotate(f"threshold {thr:.2f}\ntotal ${best['total_cost'] * per100:,.0f} per 100",
                    (thr, best["total_cost"] * per100), xytext=(0.3, 0.3), textcoords="axes fraction",
                    fontsize=9, color=INK, arrowprops={"arrowstyle": "-", "color": INK2})
        ax.set_title(f"{name}, n = {n}", color=INK, fontsize=10.5, loc="left")
        ax.set_xlabel("Confidence threshold (below it, a person reviews)", color=INK)
        ax.set_ylabel("$ per 100 invoices (Illustrative)", color=INK)
        _style(ax)
    axes[0].legend(frameon=False, fontsize=9, loc="upper left")
    fig.suptitle("Cost of each routing threshold: review time vs money missed", x=0.01, ha="left",
                 color=INK, fontsize=12)
    fig.tight_layout()
    _save(fig, path)


def audit_recall(e2e: dict, path: Path, n: int):
    names = ["wrong_weight_break", "outdated_fuel", "unapproved_accessorial", "math_error",
             "duplicate", "nonexistent_shipment"]
    labels = ["Wrong weight break", "Outdated fuel rate", "Unapproved accessorial", "Math error",
              "Duplicate billing", "Unknown shipment"]
    rec = [e2e[k]["recall"] or 0 for k in names]
    planted = [e2e[k]["planted"] for k in names]
    fig, ax = plt.subplots(figsize=(7, 3.4))
    y = np.arange(len(names))[::-1]
    ax.barh(y, rec, color=BLUE, height=0.6)
    for yi, r, p, k in zip(y, rec, planted, names):
        ax.text(r + 0.01, yi, f"{e2e[k]['caught']}/{p}", va="center", fontsize=9, color=INK)
    ax.set_yticks(y, labels)
    ax.set_xlim(0, 1.12)
    ax.set_xlabel("Recall: planted errors flagged", color=INK)
    ax.set_title(f"Errors caught end to end, held-out test ({n} invoices)", color=INK, fontsize=11, loc="left")
    _style(ax)
    ax.grid(axis="y", visible=False)
    _save(fig, path)


def discrepancy_example(pdf_path: Path, header: str, findings: list[str], footer: str, path: Path):
    """The invoice page beside the engine's explanation of what is wrong with it."""
    import textwrap

    import pypdfium2 as pdfium

    img = pdfium.PdfDocument(str(pdf_path))[0].render(scale=1.6).to_pil()
    w, h = img.size
    img = img.crop((0, 0, w, int(h * 0.62)))
    fig = plt.figure(figsize=(13, 5.6))
    ax = fig.add_axes([0.0, 0.0, 0.52, 1.0])
    ax.imshow(img)
    ax.axis("off")
    tx = fig.add_axes([0.54, 0.0, 0.46, 1.0])
    tx.axis("off")
    y = 0.95
    tx.text(0, y, header.replace("$", r"\$"), fontsize=12, color=INK, weight="bold", va="top")
    y -= 0.11
    for f in findings:
        wrapped = textwrap.fill(f, 62).replace("$", r"\$")
        tx.text(0.0, y, wrapped, fontsize=10, color=INK, va="top",
                bbox={"boxstyle": "round,pad=0.5", "facecolor": "#fdeceb", "edgecolor": "#ec4647"})
        y -= 0.06 * (wrapped.count("\n") + 1) + 0.07
    tx.text(0, y - 0.02, textwrap.fill(footer, 66).replace("$", r"\$"), fontsize=10, color=INK2, va="top")
    _save(fig, path)
