"""Merge the two extraction passes and give every field a calibrated confidence.

Confidence comes from evidence, not from a model's say-so:

* do the template pass and the generic pass agree on the value?
* is the layout known, is the page a scan, did the generic pass repair OCR characters?
* did the generic pass see an amount line it could not name (a possible unknown charge)?
* do validators pass: lines sum to the total, the fuel percentage is one the contract
  table can produce, the shipment exists for this carrier, weight / ship date / lane
  match Northlane's shipment record, the invoice date follows the ship date?

A logistic regression turns those features into a score; isotonic regression, fitted on
out-of-fold scores, turns the score into a probability that the field is right. The
reliability diagram in reports/figures/calibration.png shows how well that holds on the
held-out test set.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from .extract import GenericResult, PageText, generic_pass, template_pass
from .models import SCORED_FIELDS, Contract, ExtractedInvoice, Shipment
from .rating import money

FEATURES = ["agree", "only_template", "only_generic", "disagree", "layout_known", "is_scan",
            "field_repaired", "doc_repairs", "sum_ok", "val_pass", "val_fail", "unclassified_amounts"]


@dataclass
class Extraction:
    invoice: ExtractedInvoice
    layout: Optional[str]
    is_scan: bool
    features: dict[str, list[float]] = field(default_factory=dict)  # field -> feature vector
    present: dict[str, bool] = field(default_factory=dict)
    confidence: dict[str, float] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)

    @property
    def text_summary(self) -> dict:
        return {"layout": self.layout or "unknown", "scan": self.is_scan}


def _eq(a, b) -> bool:
    if isinstance(a, dict) or isinstance(b, dict):
        return (a or {}) == (b or {})
    return a == b


def _present(v) -> bool:
    return v is not None and v != {}


def validators(inv: ExtractedInvoice, contracts: dict[str, Contract],
               shipments: dict[str, Shipment]) -> dict[str, Optional[bool]]:
    """Per-field validator outcome: True pass, False fail, None not applicable."""
    out: dict[str, Optional[bool]] = {f: None for f in SCORED_FIELDS}
    shp = shipments.get(inv.shipment_id) if inv.shipment_id else None
    if inv.shipment_id:
        out["shipment_id"] = shp is not None and shp.carrier_id == inv.carrier_id
    if inv.carrier_id:
        out["carrier_id"] = inv.carrier_id in contracts
    if shp is not None:
        if inv.ship_date:
            out["ship_date"] = inv.ship_date == shp.ship_date
        if inv.origin:
            out["origin"] = inv.origin == shp.origin
        if inv.destination:
            out["destination"] = inv.destination == shp.destination
        if inv.weight_lb:
            out["weight_lb"] = abs(inv.weight_lb - shp.weight_lb) <= max(1, shp.weight_lb * 0.01)
    if inv.invoice_date and inv.ship_date:
        out["invoice_date"] = 0 <= (inv.invoice_date - inv.ship_date).days <= 60
    c = contracts.get(inv.carrier_id or "")
    if c and inv.fuel is not None and inv.linehaul:
        pct = inv.fuel / inv.linehaul * 100
        out["fuel"] = any(abs(pct - r.pct) < Decimal("0.06") for r in c.fuel_table)
    return out


def sum_ok(inv: ExtractedInvoice) -> Optional[bool]:
    if inv.linehaul is None or inv.total is None:
        return None
    s = money(inv.linehaul + (inv.fuel or 0) + sum(inv.accessorials.values(), Decimal("0")))
    return abs(s - inv.total) <= Decimal("0.02")


def extract(pt: PageText, contracts, shipments) -> Extraction:
    layout, t = template_pass(pt)
    g: GenericResult = generic_pass(pt)
    merged = ExtractedInvoice()
    ex = Extraction(merged, layout, pt.is_scan)
    for f in SCORED_FIELDS:
        tv, gv = getattr(t, f), getattr(g.inv, f)
        if _present(tv):
            setattr(merged, f, tv)
            ex.sources[f] = "both" if _eq(tv, gv) else "template"
        elif _present(gv):
            setattr(merged, f, gv)
            ex.sources[f] = "generic"
        else:
            ex.sources[f] = "none"
    vals = validators(merged, contracts, shipments)
    s_ok = sum_ok(merged)
    for f in SCORED_FIELDS:
        tv, gv = getattr(t, f), getattr(g.inv, f)
        tp, gp = _present(tv), _present(gv)
        ex.present[f] = tp or gp
        money_field = f in ("linehaul", "fuel", "accessorials", "total")
        v = vals[f]
        if money_field and f != "fuel":
            v = s_ok
        elif f == "fuel" and v is not None and s_ok is False:
            v = False if v is False else None
        ex.features[f] = [
            float(tp and gp and _eq(tv, gv)), float(tp and not gp), float(gp and not tp),
            float(tp and gp and not _eq(tv, gv)), float(layout is not None), float(pt.is_scan),
            float(g.repairs.get(f, 0) > 0), float(np.log1p(g.doc_repairs)),
            float(bool(s_ok)), float(v is True), float(v is False),
            float(min(g.unclassified_amounts, 3)) if money_field else 0.0,
        ]
    return ex


# ============================================================================ calibration

def field_matrix(exs: list[Extraction], fields=SCORED_FIELDS):
    X, keys = [], []
    for i, ex in enumerate(exs):
        for f in fields:
            if not ex.present[f]:
                continue
            onehot = [float(f == g) for g in SCORED_FIELDS]
            X.append(ex.features[f] + onehot)
            keys.append((i, f))
    return np.array(X), keys


class ConfidenceModel:
    """Logistic regression on evidence features, then isotonic calibration."""

    def __init__(self):
        self.lr = LogisticRegression(C=1.0, max_iter=2000)
        self.iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)

    def fit(self, X: np.ndarray, y: np.ndarray, groups: np.ndarray) -> "ConfidenceModel":
        oof = np.zeros(len(y))
        for tr, te in GroupKFold(n_splits=5).split(X, y, groups):
            m = LogisticRegression(C=1.0, max_iter=2000)
            if len(set(y[tr])) < 2:
                oof[te] = y[tr].mean()
                continue
            m.fit(X[tr], y[tr])
            oof[te] = m.predict_proba(X[te])[:, 1]
        self.iso.fit(oof, y)
        self.lr.fit(X, y)
        self.oof_raw = oof
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        if len(X) == 0:
            return np.array([])
        return self.iso.predict(self.lr.predict_proba(X)[:, 1])

    def apply(self, exs: list[Extraction]) -> None:
        X, keys = field_matrix(exs)
        p = self.predict(X)
        for (i, f), c in zip(keys, p):
            exs[i].confidence[f] = float(c)
        for ex in exs:
            for f in SCORED_FIELDS:
                ex.confidence.setdefault(f, 0.0)


def expected_calibration_error(conf: np.ndarray, correct: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf >= lo) & ((conf < hi) if hi < 1 else (conf <= hi))
        if m.any():
            ece += m.mean() * abs(conf[m].mean() - correct[m].mean())
    return float(ece)
