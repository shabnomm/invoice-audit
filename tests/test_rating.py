"""Re-rating engine: every rule checked against numbers worked out by hand."""
from datetime import date
from decimal import Decimal as D

import pytest

from freightaudit.models import Amendment, Contract, ExtractedInvoice, FuelRow, LaneRate, Shipment
from freightaudit.rating import (FINDING_TO_ERROR, History, break_for, fuel_charge, fuel_pct, linehaul,
                                 money, rate_multiplier, rerate, week_start)

MON = date(2026, 3, 2)  # a Monday


@pytest.fixture
def contract():
    return Contract(
        contract_id="T-1", carrier_id="C1", carrier_name="Test Carrier", scac="TEST",
        effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31),
        lanes={"CHI-ATL": LaneRate(min_charge=D("100.00"), rates={
            0: D("50.00"), 500: D("40.00"), 1000: D("30.00"), 2000: D("25.00"), 5000: D("20.00"), 10000: D("15.00")})},
        amendments=[Amendment(amendment_id="A1", effective_from=date(2026, 4, 1), rate_multiplier=D("1.05"))],
        fuel_table=[FuelRow(min_price=D("0"), max_price=D("3.00"), pct=D("20.0")),
                     FuelRow(min_price=D("3.00"), max_price=D("3.05"), pct=D("20.0")),
                     FuelRow(min_price=D("3.05"), max_price=D("3.10"), pct=D("20.5")),
                     FuelRow(min_price=D("3.10"), max_price=D("3.15"), pct=D("21.0"))],
        accessorials={"LFG": D("85.00"), "APT": D("30.00"), "RES": D("100.00")},
        included_on_lanes={"CHI-ATL": ["APT"]},
    )


@pytest.fixture
def diesel():
    return {date(2026, 2, 16): D("3.12"), date(2026, 2, 23): D("3.07"), MON: D("3.02"),
            date(2026, 4, 6): D("3.02")}


def shp(**kw):
    base = dict(shipment_id="NL-100001", carrier_id="C1", ship_date=MON, origin="CHI", destination="ATL",
                weight_lb=600, pieces=2, accessorials_requested=["LFG"])
    base.update(kw)
    return Shipment(**base)


def inv(**kw):
    base = dict(invoice_number="X1", carrier_id="C1", shipment_id="NL-100001", ship_date=MON,
                origin="CHI", destination="ATL", weight_lb=600, linehaul=D("240.00"), fuel=D("48.00"),
                accessorials={"LFG": D("85.00")}, total=D("373.00"))
    base.update(kw)
    return ExtractedInvoice(**base)


# ---------------------------------------------------------------- basic rules

def test_money_rounds_half_up():
    assert money("1.005") == D("1.01")
    assert money(D("2.344")) == D("2.34")


@pytest.mark.parametrize("w,b", [(1, 0), (499, 0), (500, 500), (999, 500), (1000, 1000), (12000, 10000)])
def test_break_for(w, b):
    assert break_for(w) == b


def test_break_for_rejects_zero():
    with pytest.raises(ValueError):
        break_for(0)


def test_linehaul_own_break(contract):
    lh = linehaul(contract, "CHI-ATL", 600, MON)  # 40.00 x 6 = 240.00; 1000 lb deficit = 300.00
    assert lh.amount == D("240.00") and lh.rated_break == 500 and not lh.minimum_applied


def test_linehaul_deficit_rating(contract):
    lh = linehaul(contract, "CHI-ATL", 800, MON)  # own 40 x 8 = 320; deficit 30 x 10 = 300
    assert lh.amount == D("300.00") and lh.rated_break == 1000 and lh.rated_weight == 1000
    assert "deficit-rated at 1,000 lb" in lh.explain(800)


def test_linehaul_minimum_charge(contract):
    lh = linehaul(contract, "CHI-ATL", 150, MON)  # 50 x 1.5 = 75 < minimum 100
    assert lh.amount == D("100.00") and lh.minimum_applied
    assert "minimum" in lh.explain(150)


def test_amendment_applies_from_effective_date(contract):
    assert rate_multiplier(contract, date(2026, 3, 31)) == 1
    assert rate_multiplier(contract, date(2026, 4, 1)) == D("1.05")
    assert linehaul(contract, "CHI-ATL", 600, date(2026, 4, 6)).amount == D("252.00")  # 42.00 x 6


def test_fuel_table_lookup(contract):
    assert fuel_pct(contract, D("2.50")) == D("20.0")
    assert fuel_pct(contract, D("3.07")) == D("20.5")
    assert fuel_pct(contract, D("9.99")) == D("21.0")  # above the table: top row
    assert fuel_charge(contract, D("240.00"), D("3.02")) == D("48.00")


def test_fuel_below_first_row():
    c = Contract(contract_id="x", carrier_id="c", carrier_name="n", scac="s", effective_from=MON,
                 effective_to=MON, lanes={}, accessorials={},
                 fuel_table=[FuelRow(min_price=D("3.00"), max_price=D("3.05"), pct=D("18.0"))])
    assert fuel_pct(c, D("2.00")) == D("18.0")


def test_week_start():
    assert week_start(date(2026, 3, 6)) == MON


# ---------------------------------------------------------------- rerate

def run(i, contract, diesel, s=None, history=None):
    s = s or shp()
    return rerate(i, {"C1": contract}, {s.shipment_id: s}, diesel, history)


def test_clean_invoice_has_no_findings(contract, diesel):
    res = run(inv(), contract, diesel)
    assert res.findings == [] and res.overcharge == 0 and res.expected_total == D("373.00")


def test_wrong_weight_break(contract, diesel):
    # billed at the under-500 rate: 50 x 6 = 300, fuel 20% of 300 = 60
    res = run(inv(linehaul=D("300.00"), fuel=D("60.00"), total=D("445.00")), contract, diesel)
    assert res.codes == {"WEIGHT_BREAK", "FUEL_FOLLOWS_LINEHAUL"}
    assert res.overcharge == D("72.00")
    assert "under-500 lb (no break) rate" in res.findings[0].message
    assert {FINDING_TO_ERROR[c] for c in res.codes} == {"wrong_weight_break"}


def test_linehaul_mismatch_unexplained(contract, diesel):
    res = run(inv(linehaul=D("250.00"), fuel=D("50.00"), total=D("385.00")), contract, diesel)
    assert "LINEHAUL_MISMATCH" in res.codes


def test_outdated_fuel(contract, diesel):
    # 2 weeks earlier diesel was 3.12 -> 21.0% -> 50.40 instead of 48.00
    res = run(inv(fuel=D("50.40"), total=D("375.40")), contract, diesel)
    assert res.codes == {"FUEL"} and res.overcharge == D("2.40")
    assert "outdated" in res.findings[0].message


def test_fuel_wrong_without_explanation(contract, diesel):
    res = run(inv(fuel=D("70.00"), total=D("395.00")), contract, diesel)
    assert res.codes == {"FUEL"} and "outdated" not in res.findings[0].message


def test_accessorial_not_in_contract(contract, diesel):
    res = run(inv(accessorials={"LFG": D("85.00"), "HAZ": D("65.00")}, total=D("438.00")), contract, diesel)
    assert res.codes == {"ACCESSORIAL_NOT_IN_CONTRACT"} and res.overcharge == D("65.00")


def test_accessorial_included_on_lane(contract, diesel):
    s = shp(accessorials_requested=["LFG", "APT"])
    res = run(inv(accessorials={"LFG": D("85.00"), "APT": D("30.00")}, total=D("403.00")), contract, diesel, s)
    assert res.codes == {"ACCESSORIAL_INCLUDED_ON_LANE"} and res.overcharge == D("30.00")


def test_accessorial_not_requested(contract, diesel):
    res = run(inv(accessorials={"LFG": D("85.00"), "RES": D("100.00")}, total=D("473.00")), contract, diesel)
    assert res.codes == {"ACCESSORIAL_NOT_REQUESTED"} and res.overcharge == D("100.00")


def test_accessorial_above_contract(contract, diesel):
    res = run(inv(accessorials={"LFG": D("95.00")}, total=D("383.00")), contract, diesel)
    assert res.codes == {"ACCESSORIAL_ABOVE_CONTRACT"} and res.overcharge == D("10.00")
    assert "contract price is $85.00" in res.findings[0].message


def test_math_error(contract, diesel):
    res = run(inv(total=D("383.00")), contract, diesel)
    assert res.codes == {"MATH"} and res.overcharge == D("10.00")


def test_rounding_tolerance(contract, diesel):
    assert run(inv(total=D("373.02")), contract, diesel).findings == []


def test_duplicate_by_shipment_and_number(contract, diesel):
    h = History()
    assert run(inv(), contract, diesel, history=h).findings == []
    res = run(inv(invoice_number="X2"), contract, diesel, history=h)
    assert res.codes == {"DUPLICATE"} and res.overcharge == D("373.00")
    res = run(inv(shipment_id="NL-999999"), contract, diesel, history=h)  # same invoice number
    assert "DUPLICATE" in res.codes


def test_nonexistent_shipment(contract, diesel):
    h = History()
    res = run(inv(shipment_id="NL-555555"), contract, diesel, history=h)
    assert res.codes == {"NONEXISTENT_SHIPMENT"} and res.overcharge == D("373.00")
    assert "not in Northlane's shipment records" in res.findings[0].message


def test_shipment_of_other_carrier(contract, diesel):
    res = run(inv(), contract, diesel, s=shp(carrier_id="C9"))
    assert res.codes == {"NONEXISTENT_SHIPMENT"} and "tendered to carrier C9" in res.findings[0].message


def test_missing_fields_not_auditable(contract, diesel):
    res = run(inv(linehaul=None), contract, diesel)
    assert not res.auditable and res.codes == {"MISSING_FIELDS"} and res.overcharge == 0


def test_no_contract_rate(contract, diesel):
    res = run(inv(), contract, diesel, s=shp(destination="DAL"))
    assert not res.auditable and res.codes == {"NO_CONTRACT_RATE"}


def test_weight_mismatch_rerates_on_record(contract, diesel):
    res = run(inv(weight_lb=700), contract, diesel)
    assert res.codes == {"WEIGHT_MISMATCH"} and res.overcharge == 0


def test_fuel_missing_counts_as_zero(contract, diesel):
    res = run(inv(fuel=None, total=D("325.00")), contract, diesel)
    assert res.codes == {"FUEL"} and res.overcharge == D("-48.00")  # undercharge shows as negative


def test_finding_dict():
    from freightaudit.rating import Finding
    d = Finding("X", "m", D("5.00"), D("3.00")).to_dict()
    assert d["overcharge"] == "2.00"


def test_history_without_ids_finds_nothing():
    assert History().check(ExtractedInvoice()) is None
