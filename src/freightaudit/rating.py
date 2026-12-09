"""Deterministic re-rating engine: what the invoice should have said, and why it differs.

No model and no LLM touches the money math. Every rule here is plain Python with unit
tests, so a finance reader can check any number by hand:

* linehaul = contract $/cwt for the lane and weight break, effective on the ship date
  (amendments applied), with deficit rating (bill at the next break's minimum weight when
  that is cheaper) and the lane minimum charge;
* fuel = linehaul x the contract's fuel percentage for the diesel price of the ship week;
* accessorials must be in the contract, not included free on that lane, not above the
  contracted price, and requested on the shipment;
* the invoice must reference a real Northlane shipment of that carrier, not one already
  billed, and its total must equal the sum of its lines.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from .models import ACCESSORIAL_NAMES, WEIGHT_BREAKS, Contract, ExtractedInvoice, Shipment

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
# Differences at or below this are treated as rounding, not findings.
TOLERANCE = Decimal("0.02")


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(x: Decimal) -> str:
    return f"${x:,.2f}"


# ---------------------------------------------------------------------------- rates

def break_for(weight_lb: int) -> int:
    """The weight break a shipment falls into: the highest break not above its weight."""
    if weight_lb <= 0:
        raise ValueError("weight must be positive")
    return max(b for b in WEIGHT_BREAKS if b <= weight_lb)


def rate_multiplier(contract: Contract, ship_date: date) -> Decimal:
    m = Decimal("1")
    for a in sorted(contract.amendments, key=lambda a: a.effective_from):
        if ship_date >= a.effective_from:
            m *= a.rate_multiplier
    return m


def rate_per_cwt(contract: Contract, lane: str, brk: int, ship_date: date) -> Decimal:
    base = contract.lanes[lane].rates[brk]
    return money(base * rate_multiplier(contract, ship_date))


def min_charge(contract: Contract, lane: str, ship_date: date) -> Decimal:
    return money(contract.lanes[lane].min_charge * rate_multiplier(contract, ship_date))


@dataclass
class LinehaulCalc:
    amount: Decimal
    rated_break: int
    rated_weight: int
    rate: Decimal
    minimum_applied: bool

    def explain(self, weight_lb: int) -> str:
        if self.minimum_applied:
            return f"lane minimum charge {fmt(self.amount)}"
        brk = "under-500 lb" if self.rated_break == 0 else f"{self.rated_break:,} lb"
        s = f"${self.rate}/cwt at the {brk} break"
        if self.rated_weight != weight_lb:
            s += f", deficit-rated at {self.rated_weight:,} lb"
        return f"{s} = {fmt(self.amount)}"


def charge_at_break(contract: Contract, lane: str, weight_lb: int, brk: int, ship_date: date) -> Decimal:
    rated_w = max(weight_lb, brk)
    return money(rate_per_cwt(contract, lane, brk, ship_date) * rated_w / 100)


def linehaul(contract: Contract, lane: str, weight_lb: int, ship_date: date) -> LinehaulCalc:
    own = break_for(weight_lb)
    best: Optional[LinehaulCalc] = None
    for brk in [b for b in WEIGHT_BREAKS if b >= own]:
        amt = charge_at_break(contract, lane, weight_lb, brk, ship_date)
        if best is None or amt < best.amount:
            best = LinehaulCalc(amt, brk, max(weight_lb, brk),
                                rate_per_cwt(contract, lane, brk, ship_date), False)
    assert best is not None
    floor = min_charge(contract, lane, ship_date)
    if best.amount < floor:
        best = LinehaulCalc(floor, own, weight_lb, rate_per_cwt(contract, lane, own, ship_date), True)
    return best


# ---------------------------------------------------------------------------- fuel

def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def fuel_pct(contract: Contract, diesel_price: Decimal) -> Decimal:
    for row in contract.fuel_table:
        if row.min_price <= diesel_price < row.max_price:
            return row.pct
    if diesel_price < contract.fuel_table[0].min_price:
        return contract.fuel_table[0].pct
    return contract.fuel_table[-1].pct


def fuel_charge(contract: Contract, linehaul_amount: Decimal, diesel_price: Decimal) -> Decimal:
    return money(linehaul_amount * fuel_pct(contract, diesel_price) / 100)


# ---------------------------------------------------------------------------- findings

@dataclass
class Finding:
    code: str
    message: str
    billed: Decimal = ZERO
    expected: Decimal = ZERO

    @property
    def overcharge(self) -> Decimal:
        return money(self.billed - self.expected)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "billed": str(self.billed),
                "expected": str(self.expected), "overcharge": str(self.overcharge)}


@dataclass
class RerateResult:
    findings: list[Finding] = field(default_factory=list)
    expected_lines: dict[str, Decimal] = field(default_factory=dict)
    expected_total: Optional[Decimal] = None
    billed_total: Optional[Decimal] = None
    auditable: bool = True

    @property
    def overcharge(self) -> Decimal:
        """Billed minus what the contract supports (positive = Northlane was overbilled)."""
        if any(f.code in ("DUPLICATE", "NONEXISTENT_SHIPMENT") for f in self.findings):
            return self.billed_total or ZERO
        if self.billed_total is None or self.expected_total is None:
            return ZERO
        return money(self.billed_total - self.expected_total)

    @property
    def codes(self) -> set[str]:
        return {f.code for f in self.findings}


class History:
    """What has already been billed, so duplicates can be caught."""

    def __init__(self) -> None:
        self.by_shipment: dict[tuple[str, str], str] = {}
        self.by_number: dict[tuple[str, str], str] = {}

    def check(self, inv: ExtractedInvoice) -> Optional[str]:
        if inv.carrier_id and inv.invoice_number:
            prev = self.by_number.get((inv.carrier_id, inv.invoice_number))
            if prev is not None:
                return prev
        if inv.carrier_id and inv.shipment_id:
            return self.by_shipment.get((inv.carrier_id, inv.shipment_id))
        return None

    def add(self, inv: ExtractedInvoice, ref: str) -> None:
        if inv.carrier_id and inv.shipment_id:
            self.by_shipment.setdefault((inv.carrier_id, inv.shipment_id), ref)
        if inv.carrier_id and inv.invoice_number:
            self.by_number.setdefault((inv.carrier_id, inv.invoice_number), ref)


def rerate(inv: ExtractedInvoice, contracts: dict[str, Contract], shipments: dict[str, Shipment],
           diesel: dict[date, Decimal], history: Optional[History] = None,
           ref: str = "an earlier invoice") -> RerateResult:
    """Re-rate one extracted invoice. Updates `history` when the invoice is a new billing."""
    res = RerateResult(billed_total=inv.total)
    F = res.findings

    missing = [n for n in ("carrier_id", "shipment_id", "linehaul", "total")
               if getattr(inv, n) is None]
    if missing:
        res.auditable = False
        F.append(Finding("MISSING_FIELDS", "Cannot audit: could not read " + ", ".join(missing) + "."))
        return res

    # 1. Math: does the total equal the sum of the lines?
    lines_sum = money(inv.linehaul + (inv.fuel or ZERO) + sum(inv.accessorials.values(), ZERO))
    if abs(inv.total - lines_sum) > TOLERANCE:
        F.append(Finding("MATH", f"Total {fmt(inv.total)} does not equal the sum of the "
                                 f"charge lines {fmt(lines_sum)}.", inv.total, lines_sum))

    # 2. Duplicate billing.
    if history is not None:
        prev = history.check(inv)
        if prev is not None:
            F.append(Finding("DUPLICATE", f"Shipment {inv.shipment_id} was already billed by this "
                                          f"carrier on {prev or 'an earlier invoice'}.", inv.total, ZERO))
            return res

    # 3. Shipment exists, belongs to this carrier.
    shp = shipments.get(inv.shipment_id)
    if shp is None or shp.carrier_id != inv.carrier_id:
        why = "is not in Northlane's shipment records" if shp is None else \
              f"was tendered to carrier {shp.carrier_id}, not {inv.carrier_id}"
        F.append(Finding("NONEXISTENT_SHIPMENT", f"Shipment {inv.shipment_id} {why}.", inv.total, ZERO))
        if history is not None:
            history.add(inv, ref)
        return res
    if history is not None:
        history.add(inv, ref)

    contract = contracts.get(shp.carrier_id)
    if contract is None or shp.lane not in contract.lanes:
        res.auditable = False
        F.append(Finding("NO_CONTRACT_RATE", f"No contract rate for {shp.carrier_id} on lane {shp.lane}."))
        return res

    # 4. Weight on the invoice vs Northlane's own record (the record is the authority).
    if inv.weight_lb is not None and abs(inv.weight_lb - shp.weight_lb) > max(1, shp.weight_lb * 0.01):
        F.append(Finding("WEIGHT_MISMATCH", f"Invoice weight {inv.weight_lb:,} lb differs from the "
                                            f"shipment record {shp.weight_lb:,} lb; re-rated on the record."))

    # 5. Linehaul.
    lh = linehaul(contract, shp.lane, shp.weight_lb, shp.ship_date)
    res.expected_lines["linehaul"] = lh.amount
    if abs(inv.linehaul - lh.amount) > TOLERANCE:
        code, why = "LINEHAUL_MISMATCH", ""
        for brk in WEIGHT_BREAKS:
            if brk != lh.rated_break and abs(charge_at_break(contract, shp.lane, shp.weight_lb, brk,
                                                             shp.ship_date) - inv.linehaul) <= TOLERANCE:
                code = "WEIGHT_BREAK"
                name = "under-500 lb (no break)" if brk == 0 else f"{brk:,} lb break"
                why = f" The billed amount matches the {name} rate."
                break
        F.append(Finding(code, f"Linehaul billed {fmt(inv.linehaul)}; contract for {shp.weight_lb:,} lb "
                               f"on {shp.lane} on {shp.ship_date:%d %b %Y} is "
                               f"{lh.explain(shp.weight_lb)}.{why}", inv.linehaul, lh.amount))

    # 6. Fuel surcharge for the ship week.
    wk = week_start(shp.ship_date)
    price = diesel[wk]
    pct = fuel_pct(contract, price)
    exp_fuel = fuel_charge(contract, lh.amount, price)
    res.expected_lines["fuel"] = exp_fuel
    billed_fuel = inv.fuel or ZERO
    follows = money(inv.linehaul * pct / 100)
    if abs(billed_fuel - exp_fuel) > TOLERANCE and abs(billed_fuel - follows) <= TOLERANCE:
        F.append(Finding("FUEL_FOLLOWS_LINEHAUL",
                         f"Fuel billed {fmt(billed_fuel)} is the correct {pct}% but applied to the "
                         f"overbilled linehaul; on the contract linehaul it is {fmt(exp_fuel)}.",
                         billed_fuel, exp_fuel))
    elif abs(billed_fuel - exp_fuel) > TOLERANCE:
        why = ""
        for back in range(1, 9):
            old_wk = wk - timedelta(weeks=back)
            if old_wk in diesel:
                old_pct = fuel_pct(contract, diesel[old_wk])
                if old_pct != pct and any(abs(money(base * old_pct / 100) - billed_fuel) <= TOLERANCE
                                          for base in (lh.amount, inv.linehaul)):
                    why = (f" The billed amount matches {old_pct}% from the week of "
                           f"{old_wk:%d %b}: an outdated fuel rate.")
                    break
        F.append(Finding("FUEL", f"Fuel billed {fmt(billed_fuel)}; diesel was ${price}/gal in the week of "
                                 f"{wk:%d %b %Y}, so the contract surcharge is {pct}% of "
                                 f"{fmt(lh.amount)} = {fmt(exp_fuel)}.{why}", billed_fuel, exp_fuel))

    # 7. Accessorials.
    included = set(contract.included_on_lanes.get(shp.lane, []))
    for code, amt in sorted(inv.accessorials.items()):
        name = ACCESSORIAL_NAMES.get(code, code)
        if code not in contract.accessorials:
            exp, msg = ZERO, f"{name} charged {fmt(amt)}; not in the {contract.carrier_name} contract."
            fcode = "ACCESSORIAL_NOT_IN_CONTRACT"
        elif code in included:
            exp, msg = ZERO, f"{name} charged {fmt(amt)}; included at no charge on lane {shp.lane}."
            fcode = "ACCESSORIAL_INCLUDED_ON_LANE"
        elif code not in shp.accessorials_requested:
            exp, msg = ZERO, f"{name} charged {fmt(amt)}; not requested on shipment {shp.shipment_id}."
            fcode = "ACCESSORIAL_NOT_REQUESTED"
        elif amt > contract.accessorials[code] + TOLERANCE:
            exp = contract.accessorials[code]
            msg = f"{name} charged {fmt(amt)}; contract price is {fmt(exp)}."
            fcode = "ACCESSORIAL_ABOVE_CONTRACT"
        else:
            res.expected_lines[code] = amt
            continue
        res.expected_lines[code] = exp
        F.append(Finding(fcode, msg, amt, exp))

    res.expected_total = money(sum(res.expected_lines.values(), ZERO))
    return res


# Map a finding code to the planted error type it detects (used only for evaluation).
FINDING_TO_ERROR = {
    "WEIGHT_BREAK": "wrong_weight_break",
    "LINEHAUL_MISMATCH": "wrong_weight_break",
    "FUEL": "outdated_fuel",
    "FUEL_FOLLOWS_LINEHAUL": "wrong_weight_break",
    "ACCESSORIAL_NOT_IN_CONTRACT": "unapproved_accessorial",
    "ACCESSORIAL_INCLUDED_ON_LANE": "unapproved_accessorial",
    "ACCESSORIAL_NOT_REQUESTED": "unapproved_accessorial",
    "ACCESSORIAL_ABOVE_CONTRACT": "unapproved_accessorial",
    "DUPLICATE": "duplicate",
    "MATH": "math_error",
    "NONEXISTENT_SHIPMENT": "nonexistent_shipment",
}
