"""Cost-based routing: which invoices a person must look at.

Three outcomes per invoice:

* approve     - no findings and every money field confident: pay as billed;
* dispute     - confident findings below the sign-off limit: short-pay the contract amount
                and send the drafted dispute automatically;
* review      - anything uncertain (lowest money-field confidence below the threshold),
                anything not auditable, whole-invoice rejections (duplicate, unknown
                shipment) and disputes above the sign-off limit.

The confidence threshold is not guessed. `sweep()` scores every threshold on the
development invoices with the cost model below and `choose_threshold()` picks the cheapest.

Cost model (all inputs are assumptions in config.py, so results are Illustrative):

  cost = review minutes x loaded rate
       + overcharges paid without being caught
       + WRONG_DISPUTE_COST x disputes sent for more than the true overcharge

A reviewed invoice is assumed to end correct (the reviewer sees the PDF beside the
extracted fields and the engine's explanation). That assumption is stated in the README.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from . import config

DISPUTE_SIGNOFF_LIMIT = Decimal("250.00")  # disputes above this need a person (assumed policy)
WRONG_DISPUTE_COST = 50.0                   # $ friction per wrongful dispute (assumed)
WHOLE_INVOICE_CODES = {"DUPLICATE", "NONEXISTENT_SHIPMENT"}


def decide(inv_conf: float, auditable: bool, codes: set[str], overcharge: Decimal,
           threshold: float, letter_ready: bool = True) -> str:
    """letter_ready is False when the carrier's invoice number could not be read: a dispute
    cannot be sent without it, so a person finishes it."""
    if not auditable or inv_conf < threshold:
        return "review"
    if codes & WHOLE_INVOICE_CODES:
        return "review"
    if codes:
        if overcharge > Decimal("0.02") and overcharge <= DISPUTE_SIGNOFF_LIMIT and letter_ready:
            return "dispute"
        return "review"
    return "approve"


@dataclass
class Outcome:
    n: int
    reviewed: int
    disputed: int
    approved: int
    review_minutes: float
    planted: float
    caught: float
    missed: float
    wrongful_disputes: int

    @property
    def review_cost(self) -> float:
        return self.review_minutes / 60 * config.LOADED_RATE_PER_HOUR

    @property
    def total_cost(self) -> float:
        return self.review_cost + self.missed + self.wrongful_disputes * WRONG_DISPUTE_COST

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d.update(review_cost=round(self.review_cost, 2), total_cost=round(self.total_cost, 2))
        return d


def evaluate_policy(rows: list[dict], threshold: float) -> Outcome:
    """rows: one per invoice with inv_conf, auditable, codes, overcharge (engine) and
    planted (true overcharge from ground truth)."""
    rev = dis = app = wrong = 0
    caught = missed = planted_total = 0.0
    for r in rows:
        planted = float(r["planted"])
        planted_total += planted
        d = decide(r["inv_conf"], r["auditable"], set(r["codes"]), Decimal(str(r["overcharge"])), threshold,
                   r.get("letter_ready", True))
        if d == "review":
            rev += 1
            caught += planted
        elif d == "dispute":
            dis += 1
            disputed = float(r["overcharge"])
            caught += min(disputed, planted)
            missed += max(0.0, planted - disputed)
            if disputed - planted > 1.0:
                wrong += 1
        else:
            app += 1
            missed += planted
    return Outcome(len(rows), rev, dis, app, rev * config.REVIEW_MINUTES, round(planted_total, 2),
                   round(caught, 2), round(missed, 2), wrong)


THRESHOLDS = [round(x, 3) for x in np.concatenate([np.linspace(0, 0.9, 19), np.linspace(0.91, 1.0, 10)])]


def sweep(rows: list[dict], thresholds=THRESHOLDS) -> list[dict]:
    out = []
    for t in thresholds:
        o = evaluate_policy(rows, t)
        out.append({"threshold": t, **o.as_dict()})
    return out


def choose_threshold(sweep_rows: list[dict]) -> float:
    best = min(sweep_rows, key=lambda r: (r["total_cost"], r["threshold"]))
    return best["threshold"]
