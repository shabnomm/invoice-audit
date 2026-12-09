"""Stopwatch kit for the "before" measurement.

The spec's before-measure is a person keying 20 invoices into a spreadsheet by hand, the way
Northlane does today, timing each one and noting any overcharge they spot unaided.
Nobody has done that yet, so the README uses an assumed 4 minutes per invoice (labelled).

    freightaudit timing-kit      -> timing/timing_sheet.csv (20 invoices to key)
    (key them, fill minutes and overcharge_spotted)
    freightaudit timing-report   -> measured minutes per invoice, overcharges caught unaided
"""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from . import config

SHEET = config.ROOT / "timing" / "timing_sheet.csv"
COLS = ["file", "invoice_number_keyed", "total_keyed", "minutes", "overcharge_spotted", "note"]


def make_kit(n: int = 20, path: Path = SHEET) -> Path:
    gts = [json.loads(l) for l in open(config.TRUTH_PATH, encoding="utf-8")]
    test = [g for g in gts if g["split"] == "test"]
    rng = random.Random(config.SEED)
    with_err = [g for g in test if g["errors"]]
    clean = [g for g in test if not g["errors"]]
    k = round(n * len(with_err) / len(test))  # same error share as the test set
    pick = rng.sample(with_err, k) + rng.sample(clean, n - k)
    rng.shuffle(pick)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for g in pick:
            w.writerow([g["file"], "", "", "", "", ""])
    return path


def report(path: Path = SHEET) -> dict:
    gts = {g["file"]: g for g in (json.loads(l) for l in open(config.TRUTH_PATH, encoding="utf-8"))}
    rows = list(csv.DictReader(open(path)))
    timed = [r for r in rows if r["minutes"].strip()]
    if not timed:
        raise SystemExit(f"No minutes filled in {path} yet.")
    mins = [float(r["minutes"]) for r in timed]
    planted = [r for r in timed if gts[r["file"]]["errors"]]
    spotted = [r for r in planted if r["overcharge_spotted"].strip().lower() in ("y", "yes", "1", "true")]
    false_spots = [r for r in timed if not gts[r["file"]]["errors"]
                   and r["overcharge_spotted"].strip().lower() in ("y", "yes", "1", "true")]
    out = {"invoices_timed": len(timed), "minutes_per_invoice": round(sum(mins) / len(mins), 2),
           "invoices_with_planted_errors": len(planted), "spotted_unaided": len(spotted),
           "false_spots": len(false_spots),
           "planted_dollars": round(sum(float(gts[r["file"]]["planted_overcharge"]) for r in planted), 2),
           "spotted_dollars": round(sum(float(gts[r["file"]]["planted_overcharge"]) for r in spotted), 2)}
    (config.REPORTS_DIR / "timing_measured.json").write_text(json.dumps(out, indent=2))
    return out
