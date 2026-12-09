"""Paths, seeds and the stated cost assumptions.

Every cost figure that comes out of this package is built from the numbers in this file.
They are assumptions, not measurements, and every report labels them Illustrative.
Replace them with a client's real numbers before trusting any dollar figure.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CONTRACTS_DIR = DATA_DIR / "contracts"
INVOICE_DIR = DATA_DIR / "invoices"
TMS_PATH = DATA_DIR / "tms_shipments.csv"
DIESEL_PATH = DATA_DIR / "diesel_weekly.csv"
TRUTH_PATH = DATA_DIR / "ground_truth.jsonl"
ARTIFACTS_DIR = ROOT / "artifacts"
REPORTS_DIR = ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
DISPUTES_DIR = REPORTS_DIR / "disputes"
AUDIT_DB = ARTIFACTS_DIR / "audit_log.sqlite"

SEED = 20261209
N_INVOICES = 400
N_TEST = 150  # the last 150 invoices by invoice date are the held-out test set

# ---- Cost assumptions (Illustrative) ---------------------------------------------------
LOADED_RATE_PER_HOUR = 30.0      # $ per hour for an AP clerk / auditor, assumed
REVIEW_MINUTES = 6.0             # minutes to review one routed invoice, assumed
MANUAL_KEY_MINUTES = 4.0         # minutes to key one invoice by hand today, assumed until timed
DISPUTE_RECOVERY_RATE = 1.0      # share of a confirmed overcharge the carrier credits back, assumed

REVIEW_COST = LOADED_RATE_PER_HOUR * REVIEW_MINUTES / 60.0
