"""Generate 400 synthetic carrier invoices with planted errors and ground truth.

Run: python -m freightaudit.generator   (or `freightaudit generate`)

Errors are planted at known rates so the audit can be scored:

=====================  ==========================================================
wrong_weight_break     linehaul rated at a lighter (dearer) weight break
outdated_fuel          fuel surcharge taken from an earlier, higher-priced week
unapproved_accessorial accessorial not in contract, free on the lane, not
                       requested, or above the contracted price
math_error             total larger than the sum of the charge lines
duplicate              the same shipment billed a second time
nonexistent_shipment   invoice for a shipment Northlane has no record of
=====================  ==========================================================

About 15% of invoices are rendered as scans with an OCR text layer that contains realistic
character errors, so extraction is not trivially perfect.
"""
from __future__ import annotations

import json
import random
import shutil
from datetime import date, timedelta
from decimal import Decimal

from . import config
from .models import ExtractedInvoice, LineItem, WEIGHT_BREAKS
from .northlane import (CARRIER_LAYOUT, CARRIERS, make_contracts, make_diesel, make_shipments,
                        save_world)
from .rating import ZERO, break_for, charge_at_break, fuel_charge, fuel_pct, linehaul, money, week_start

P_WEIGHT_BREAK = 0.09
P_FUEL = 0.09
P_ACCESSORIAL = 0.10
P_MATH = 0.05
N_DUPLICATES = 16
N_NONEXISTENT = 12
P_SCANNED = 0.15

INVOICE_PREFIX = {"C1": "RFL-", "C2": "BW", "C3": "PX-26-", "C4": "KV", "C5": "SRL/2026/", "C6": "HP-"}


def _invoice_number(rng, cid, k):
    p = INVOICE_PREFIX[cid]
    return {"C1": f"{p}{400000 + k * 7 + rng.randint(0, 6)}",
            "C2": f"{p}{rng.randint(1000000, 9999999)}",
            "C3": f"{p}{k:05d}",
            "C4": f"{p}{rng.randint(10000, 99999)}-{rng.randint(1, 9)}",
            "C5": f"{p}{rng.randint(1000, 9999)}",
            "C6": f"{p}{rng.randint(200000, 299999)}"}[cid]


def _clean_charges(shp, contract, diesel):
    lh = linehaul(contract, shp.lane, shp.weight_lb, shp.ship_date)
    price = diesel[week_start(shp.ship_date)]
    fuel = fuel_charge(contract, lh.amount, price)
    acc = {c: contract.accessorials[c] for c in shp.accessorials_requested}
    return lh, fuel, acc


def plant_weight_break(rng, shp, contract, lh):
    own = break_for(shp.weight_lb)
    lighter = [b for b in WEIGHT_BREAKS if b < own]
    if lh.minimum_applied:
        return None
    if lh.rated_break > own:  # deficit rating applied: billing at own break is the error
        cand = [own] + lighter[-1:]
    else:
        cand = lighter[-1:]
    for b in cand:
        amt = charge_at_break(contract, shp.lane, shp.weight_lb, b, shp.ship_date)
        if amt - lh.amount > Decimal("1.00"):
            return amt
    return None


def plant_fuel(rng, shp, contract, diesel, lh_amount):
    wk = week_start(shp.ship_date)
    pct = fuel_pct(contract, diesel[wk])
    options = []
    for back in range(1, 5):
        old = wk - timedelta(weeks=back)
        if old in diesel and fuel_pct(contract, diesel[old]) > pct:
            options.append(old)
    if not options:
        return None
    old = rng.choice(options)
    return fuel_charge(contract, lh_amount, diesel[old])


def plant_accessorial(rng, shp, contract, acc):
    lane = shp.lane
    kinds = ["not_in_contract", "not_requested", "above_contract"]
    if contract.included_on_lanes.get(lane):
        kinds.append("included_on_lane")
    rng.shuffle(kinds)
    for kind in kinds:
        if kind == "not_in_contract":
            codes = [c for c in ("LFG", "RES", "IDL", "APT", "LAD", "NTF", "HAZ") if c not in contract.accessorials]
            if codes:
                c = rng.choice(codes)
                acc[c] = money(rng.choice([45, 65, 75, 95, 125]))
                return kind
        elif kind == "not_requested":
            codes = [c for c in contract.accessorials if c not in acc
                     and c not in contract.included_on_lanes.get(lane, [])]
            if codes:
                c = rng.choice(codes)
                acc[c] = contract.accessorials[c]
                return kind
        elif kind == "above_contract":
            if acc:
                c = rng.choice(sorted(acc))
                acc[c] = money(acc[c] + rng.choice([10, 15, 20, 25, 40]))
                return kind
        elif kind == "included_on_lane":
            c = contract.included_on_lanes[lane][0]
            if c not in acc:
                acc[c] = contract.accessorials[c]
                return kind
    return None


def build_invoices(rng, contracts, diesel, shipments):
    """Return a list of (ExtractedInvoice truth, meta) for every invoice, in invoice-date order."""
    records = []
    counters = {c[0]: 0 for c in CARRIERS}
    n_regular = config.N_INVOICES - N_DUPLICATES - N_NONEXISTENT
    for shp in shipments[:n_regular]:
        contract = contracts[shp.carrier_id]
        lh, fuel, acc = _clean_charges(shp, contract, diesel)
        lh_amt = lh.amount
        errors = []
        if rng.random() < P_WEIGHT_BREAK:
            amt = plant_weight_break(rng, shp, contract, lh)
            if amt is not None:
                # The carrier's fuel line follows its (wrong) linehaul, so the overcharge
                # includes the fuel on the extra linehaul.
                new_fuel = fuel_charge(contract, amt, diesel[week_start(shp.ship_date)])
                errors.append({"type": "wrong_weight_break",
                               "overcharge": str(money(amt - lh_amt + new_fuel - fuel))})
                lh_amt, fuel = amt, new_fuel
        if rng.random() < P_FUEL:
            new_fuel = plant_fuel(rng, shp, contract, diesel, lh_amt)
            if new_fuel is not None:
                errors.append({"type": "outdated_fuel", "overcharge": str(money(new_fuel - fuel))})
                fuel = new_fuel
        if rng.random() < P_ACCESSORIAL:
            before = sum(acc.values(), ZERO)
            kind = plant_accessorial(rng, shp, contract, acc)
            if kind:
                errors.append({"type": "unapproved_accessorial", "subtype": kind,
                               "overcharge": str(money(sum(acc.values(), ZERO) - before))})
        total = money(lh_amt + fuel + sum(acc.values(), ZERO))
        if rng.random() < P_MATH:
            delta = money(rng.choice([10, 50, 100, 90, 9]) + rng.choice([0, 0.45, 0.9]))
            errors.append({"type": "math_error", "overcharge": str(delta)})
            total = money(total + delta)
        counters[shp.carrier_id] += 1
        inv_date = shp.ship_date + timedelta(days=rng.randint(2, 9))
        truth = ExtractedInvoice(
            invoice_number=_invoice_number(rng, shp.carrier_id, counters[shp.carrier_id]),
            invoice_date=inv_date, carrier_id=shp.carrier_id, shipment_id=shp.shipment_id,
            ship_date=shp.ship_date, origin=shp.origin, destination=shp.destination,
            weight_lb=shp.weight_lb, linehaul=lh_amt, fuel=fuel, accessorials=acc, total=total)
        records.append([truth, {"errors": errors, "pieces": shp.pieces}])

    # Duplicates: an earlier invoice billed again 10 to 40 days later.
    for _ in range(N_DUPLICATES):
        orig, meta = rng.choice([r for r in records if not any(
            e["type"] == "duplicate" for e in r[1]["errors"])])
        dup = orig.model_copy(deep=True)
        dup.invoice_date = orig.invoice_date + timedelta(days=rng.randint(10, 40))
        if rng.random() < 0.7:
            counters[dup.carrier_id] += 1
            dup.invoice_number = _invoice_number(rng, dup.carrier_id, counters[dup.carrier_id])
        records.append([dup, {"errors": [{"type": "duplicate", "overcharge": str(dup.total),
                                          "original": orig.invoice_number}],
                              "pieces": meta["pieces"]}])

    # Invoices for shipments Northlane never tendered.
    for _ in range(N_NONEXISTENT):
        tmpl, meta = rng.choice(records[:n_regular])
        fake = tmpl.model_copy(deep=True)
        fake.shipment_id = f"NL-{rng.randint(100000, 999999)}"
        while fake.shipment_id in {s.shipment_id for s in shipments}:
            fake.shipment_id = f"NL-{rng.randint(100000, 999999)}"
        fake.ship_date = tmpl.ship_date + timedelta(days=rng.randint(-20, 20))
        fake.ship_date = min(max(fake.ship_date, date(2026, 1, 5)), date(2026, 6, 26))
        fake.invoice_date = fake.ship_date + timedelta(days=rng.randint(2, 9))
        counters[fake.carrier_id] += 1
        fake.invoice_number = _invoice_number(rng, fake.carrier_id, counters[fake.carrier_id])
        records.append([fake, {"errors": [{"type": "nonexistent_shipment", "overcharge": str(fake.total)}],
                               "pieces": meta["pieces"]}])

    records.sort(key=lambda r: (r[0].invoice_date, r[0].invoice_number))
    return records


def truth_to_json(t: ExtractedInvoice) -> dict:
    d = json.loads(t.model_dump_json())
    return d


def generate(out_dir=config.DATA_DIR, render_pdfs: bool = True) -> list[dict]:
    from .render import render_invoice

    rng = random.Random(config.SEED)
    contracts = make_contracts(rng)
    diesel = make_diesel(rng)
    n_ship = config.N_INVOICES - N_DUPLICATES - N_NONEXISTENT
    shipments = make_shipments(rng, contracts, n_ship + 25)  # 25 shipped but not yet invoiced
    shipments_billed = shipments[:n_ship]
    save_world(contracts, diesel, shipments, out_dir)

    records = build_invoices(random.Random(config.SEED + 1), contracts, diesel, shipments_billed)
    inv_dir = out_dir / "invoices"
    if inv_dir.exists():
        shutil.rmtree(inv_dir)
    inv_dir.mkdir(parents=True)

    rrng = random.Random(config.SEED + 2)
    rows = []
    n = len(records)
    for i, (truth, meta) in enumerate(records):
        layout = CARRIER_LAYOUT[truth.carrier_id]
        scanned = rrng.random() < P_SCANNED
        fname = f"INV-{i + 1:04d}.pdf"
        if render_pdfs:
            render_invoice(truth, contracts[truth.carrier_id], layout, inv_dir / fname,
                           scanned=scanned, rng=random.Random(config.SEED * 7 + i), pieces=meta["pieces"])
        planted = sum((Decimal(e["overcharge"]) for e in meta["errors"]), ZERO)
        is_whole = any(e["type"] in ("duplicate", "nonexistent_shipment") for e in meta["errors"])
        rows.append({
            "file": fname, "layout": layout, "scanned": scanned,
            "split": "test" if i >= n - config.N_TEST else "dev",
            "truth": truth_to_json(truth), "errors": meta["errors"],
            "planted_overcharge": str(truth.total if is_whole else money(planted)),
        })
    with open(out_dir / "ground_truth.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return rows


def main() -> None:
    rows = generate()
    from collections import Counter
    c = Counter(e["type"] for r in rows for e in r["errors"])
    print(f"Wrote {len(rows)} invoices to {config.INVOICE_DIR}")
    print("Planted errors:", dict(c))
    print("Scanned:", sum(r["scanned"] for r in rows), " Test split:", sum(r["split"] == "test" for r in rows))


if __name__ == "__main__":
    main()
