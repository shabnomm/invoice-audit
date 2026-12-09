"""Extraction, generator consistency, routing, audit log, dispute drafts."""
import random
from datetime import date
from decimal import Decimal as D

import pytest

from freightaudit import config
from freightaudit.auditlog import AuditLog
from freightaudit.extract import generic_pass, parse_date, parse_money, read_pdf, repair_token, template_pass
from freightaudit.generator import generate
from freightaudit.models import SCORED_FIELDS, ExtractedInvoice
from freightaudit.northlane import CARRIER_LAYOUT, load_contracts, load_diesel, load_shipments
from freightaudit.rating import History, rerate
from freightaudit.render import ocr_noise, render_invoice
from freightaudit.routing import decide, evaluate_policy


@pytest.mark.parametrize("s,v", [("1,234.56", "1234.56"), ("$88.00", "88.00"), ("1.234,56", "1234.56"),
                                 ("12.5", None), ("abc", None), (None, None)])
def test_parse_money(s, v):
    assert parse_money(s) == (D(v) if v else None)


@pytest.mark.parametrize("s", ["2026-03-04", "03/04/2026", "04 Mar 2026", "March 4, 2026", "04-MAR-26", "2026.03.04"])
def test_parse_date_formats(s):
    assert parse_date(s) == date(2026, 3, 4)


def test_parse_date_rejects_garbage():
    assert parse_date("20Z6-O3-04") is None and parse_date("") is None


def test_repair_token():
    assert repair_token("1,2O4.5B") == ("1,204.58", 2)
    assert repair_token("Bluewater") == ("Bluewater", 0)


def test_ocr_noise_is_deterministic_and_changes_text():
    s = "Total 1,250.80 BOL NL-100001"
    a = ocr_noise(s, random.Random(1), 0.5, 0.05)
    assert a == ocr_noise(s, random.Random(1), 0.5, 0.05) and a != s


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    d = tmp_path_factory.mktemp("world")
    rows = generate(out_dir=d, render_pdfs=False)
    return d, rows


def test_generator_ground_truth_is_consistent_with_engine(world):
    """With perfect extraction, the engine finds exactly the planted overcharge on every invoice."""
    d, rows = world
    contracts, shipments, diesel = load_contracts(d), load_shipments(d), load_diesel(d)
    h = History()
    for r in rows:
        t = ExtractedInvoice.model_validate(r["truth"])
        res = rerate(t, contracts, shipments, diesel, h, ref=r["file"])
        assert res.overcharge == D(r["planted_overcharge"]), r
        assert bool(res.findings) == bool(r["errors"]), r


def test_generator_split_and_rates(world):
    _, rows = world
    assert len(rows) == config.N_INVOICES
    assert sum(r["split"] == "test" for r in rows) == config.N_TEST
    assert [r["truth"]["invoice_date"] for r in rows] == sorted(r["truth"]["invoice_date"] for r in rows)
    types = {e["type"] for r in rows for e in r["errors"]}
    assert types == {"wrong_weight_break", "outdated_fuel", "unapproved_accessorial", "math_error",
                     "duplicate", "nonexistent_shipment"}


@pytest.mark.parametrize("layout", list("ABCDEF"))
def test_each_layout_extracts_exactly_when_clean(world, tmp_path, layout):
    d, rows = world
    contracts = load_contracts(d)
    r = next(r for r in rows if r["layout"] == layout and not r["errors"])
    truth = ExtractedInvoice.model_validate(r["truth"])
    pdf = tmp_path / "x.pdf"
    render_invoice(truth, contracts[truth.carrier_id], layout, pdf, rng=random.Random(3))
    pt = read_pdf(pdf)
    key, t = template_pass(pt)
    g = generic_pass(pt).inv
    if layout == "F":  # held out: no template; generic pass misses only fields with unseen labels
        assert key is None
        for f in ("carrier_id", "shipment_id", "origin", "destination", "weight_lb", "linehaul", "total"):
            assert getattr(g, f) == getattr(truth, f), f
    else:
        assert key == layout
        for f in SCORED_FIELDS:
            assert getattr(t, f) == getattr(truth, f), f
            assert getattr(g, f) == getattr(truth, f), f


def test_scanned_invoice_has_image_and_noisy_text(world, tmp_path):
    d, rows = world
    contracts = load_contracts(d)
    r = rows[0]
    truth = ExtractedInvoice.model_validate(r["truth"])
    pdf = tmp_path / "scan.pdf"
    render_invoice(truth, contracts[truth.carrier_id], CARRIER_LAYOUT[truth.carrier_id], pdf, scanned=True,
                   rng=random.Random(11))
    pt = read_pdf(pdf)
    assert pt.is_scan and pt.text.strip()


def test_decide_rules():
    assert decide(0.99, True, set(), D("0"), 0.9) == "approve"
    assert decide(0.5, True, set(), D("0"), 0.9) == "review"
    assert decide(0.99, False, {"MISSING_FIELDS"}, D("0"), 0.9) == "review"
    assert decide(0.99, True, {"FUEL"}, D("12.00"), 0.9) == "dispute"
    assert decide(0.99, True, {"FUEL"}, D("12.00"), 0.9, letter_ready=False) == "review"
    assert decide(0.99, True, {"FUEL"}, D("900.00"), 0.9) == "review"   # above sign-off limit
    assert decide(0.99, True, {"DUPLICATE"}, D("300.00"), 0.9) == "review"
    assert decide(0.99, True, {"WEIGHT_MISMATCH"}, D("0"), 0.9) == "review"


def test_policy_accounting():
    rows = [
        {"inv_conf": 1.0, "auditable": True, "codes": [], "overcharge": "0", "planted": "20.00"},       # missed
        {"inv_conf": 1.0, "auditable": True, "codes": ["FUEL"], "overcharge": "30.00", "planted": "10.00"},  # wrongful
        {"inv_conf": 0.1, "auditable": True, "codes": [], "overcharge": "0", "planted": "5.00"},        # reviewed
    ]
    o = evaluate_policy(rows, 0.5)
    assert (o.approved, o.disputed, o.reviewed) == (1, 1, 1)
    assert o.missed == 20.0 and o.caught == 15.0 and o.wrongful_disputes == 1
    assert o.total_cost == pytest.approx(config.REVIEW_COST + 20 + 50)


def test_audit_log_detects_tampering(tmp_path):
    db = tmp_path / "log.sqlite"
    log = AuditLog(db)
    log.record("a.pdf", "extracted", {"x": 1})
    log.record("a.pdf", "routed", {"decision": "approve"})
    assert log.verify() and len(log.events("a.pdf")) == 2
    log.db.execute("UPDATE events SET details = '{\"decision\": \"dispute\"}' WHERE id = 2")
    log.db.commit()
    assert not log.verify()
    log.close()


def test_dispute_letter_mentions_amounts(world):
    from freightaudit.dispute import dispute_letter
    d, rows = world
    contracts, shipments, diesel = load_contracts(d), load_shipments(d), load_diesel(d)
    r = next(r for r in rows if any(e["type"] == "unapproved_accessorial" for e in r["errors"]))
    t = ExtractedInvoice.model_validate(r["truth"])
    res = rerate(t, contracts, shipments, diesel)
    text = dispute_letter(t, res, contracts[t.carrier_id], r["file"], today=date(2026, 7, 1))
    assert "DRAFT" in text and f"${res.overcharge:,.2f}" in text and "fictional" in text


def test_timing_kit_and_report(tmp_path, monkeypatch):
    if not config.TRUTH_PATH.exists():
        pytest.skip("needs generated data")
    import csv
    from freightaudit import timing
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path)
    sheet = timing.make_kit(path=tmp_path / "sheet.csv")
    rows = list(csv.DictReader(open(sheet)))
    assert len(rows) == 20
    for r in rows:
        r["minutes"], r["overcharge_spotted"] = "3.5", "no"
    with open(sheet, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=timing.COLS)
        w.writeheader()
        w.writerows(rows)
    out = timing.report(sheet)
    assert out["minutes_per_invoice"] == 3.5 and out["spotted_unaided"] == 0
