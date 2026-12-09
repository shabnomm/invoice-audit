"""Synthetic Northlane world: places, carriers, contracts, diesel prices and shipments.

Everything here is invented and seeded. Northlane Logistics, its carriers and its prices are
fictional; diesel prices are a synthetic series, not published government data.
"""
from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from . import config
from .models import (WEIGHT_BREAKS, Amendment, Contract, FuelRow, LaneRate, Shipment)
from .rating import money

# code -> (city, state, zip, rough miles from Chicago, rough miles from Indianapolis)
PLACES = {
    "CHI": ("Chicago", "IL", "60632", 0, 0),
    "IND": ("Indianapolis", "IN", "46241", 0, 0),
    "ATL": ("Atlanta", "GA", "30318", 715, 530),
    "DAL": ("Dallas", "TX", "75212", 925, 880),
    "STL": ("St. Louis", "MO", "63110", 300, 245),
    "MSP": ("Minneapolis", "MN", "55413", 410, 590),
    "KCY": ("Kansas City", "MO", "64120", 510, 485),
    "MEM": ("Memphis", "TN", "38118", 530, 465),
    "NSH": ("Nashville", "TN", "37210", 470, 285),
    "CLE": ("Cleveland", "OH", "44135", 345, 315),
    "DET": ("Detroit", "MI", "48209", 285, 285),
    "COL": ("Columbus", "OH", "43207", 355, 175),
    "PIT": ("Pittsburgh", "PA", "15205", 460, 360),
    "OMA": ("Omaha", "NE", "68117", 470, 615),
}
ORIGINS = ["CHI", "IND"]
DESTS = [c for c in PLACES if c not in ORIGINS]

# carrier_id, name, SCAC, layout. Layout F has no hand-written template: it stands for a
# carrier onboarded after the extractor was built.
CARRIERS = [
    ("C1", "Ridgeline Freight Lines", "RDGF", "A"),
    ("C2", "Bluewater Transport", "BLWT", "B"),
    ("C3", "Prairie Express LTL", "PRXL", "C"),
    ("C4", "Keystone Valley Carriers", "KVCR", "D"),
    ("C5", "Summit Road Logistics", "SMRL", "E"),
    ("C6", "Harbor and Pine Freight", "HPFR", "F"),
]
CARRIER_LAYOUT = {c[0]: c[3] for c in CARRIERS}

BREAK_FACTORS = [Decimal("1.00"), Decimal("0.83"), Decimal("0.71"), Decimal("0.59"),
                 Decimal("0.48"), Decimal("0.41")]
ACCESSORIAL_BASE = {"LFG": 85, "RES": 105, "IDL": 125, "APT": 30, "LAD": 90, "NTF": 20, "HAZ": 65}

START = date(2026, 1, 5)    # first ship date (a Monday)
END = date(2026, 6, 26)     # last ship date
CONTRACT_FROM = date(2026, 1, 1)
CONTRACT_TO = date(2026, 12, 31)


def miles(origin: str, dest: str) -> int:
    return PLACES[dest][3] if origin == "CHI" else PLACES[dest][4]


def make_contracts(rng: random.Random) -> dict[str, Contract]:
    out = {}
    for i, (cid, name, scac, _layout) in enumerate(CARRIERS):
        lanes = {}
        served = rng.sample(DESTS, k=rng.randint(7, 10))
        for o in ORIGINS:
            for d in served:
                m = miles(o, d)
                base = Decimal(str(round(32 + 0.062 * m * rng.uniform(0.9, 1.12), 2)))
                rates = {b: money(base * f) for b, f in zip(WEIGHT_BREAKS, BREAK_FACTORS)}
                lanes[f"{o}-{d}"] = LaneRate(min_charge=money(95 + m * 0.07 * rng.uniform(0.9, 1.1)),
                                             rates=rates)
        gri = Decimal(str(rng.choice([1.035, 1.04, 1.045, 1.05, 1.055])))
        amend_date = date(2026, rng.choice([3, 4, 5]), 1)
        amendments = [Amendment(amendment_id=f"{scac}-AM1", effective_from=amend_date,
                                rate_multiplier=gri,
                                note=f"General rate increase of {(gri - 1) * 100:.1f}% on all lanes.")]
        # Fuel table: 0.5% per 5 cents of diesel above the peg.
        peg = Decimal(str(rng.choice([2.90, 3.00, 3.10])))
        base_pct = Decimal(str(rng.choice([17.0, 18.0, 19.5, 20.0])))
        rows, p, pct = [], peg, base_pct
        rows.append(FuelRow(min_price=Decimal("0.00"), max_price=peg, pct=base_pct))
        while p < Decimal("6.00"):
            rows.append(FuelRow(min_price=p, max_price=p + Decimal("0.05"), pct=pct))
            p += Decimal("0.05")
            pct += Decimal("0.5")
        allowed = rng.sample(sorted(ACCESSORIAL_BASE), k=5)
        acc = {c: money(ACCESSORIAL_BASE[c] * rng.uniform(0.85, 1.15)) for c in allowed}
        acc = {c: money(round(float(v) / 5) * 5) for c, v in acc.items()}  # round prices to $5
        included = {}
        for lane in rng.sample(sorted(lanes), k=4):
            free = [c for c in ("APT", "NTF", "LFG") if c in acc]
            if free:
                included[lane] = [rng.choice(free)]
        out[cid] = Contract(contract_id=f"NL-CT-2026-{i + 1:02d}", carrier_id=cid, carrier_name=name,
                            scac=scac, effective_from=CONTRACT_FROM, effective_to=CONTRACT_TO,
                            lanes=lanes, amendments=amendments, fuel_table=rows,
                            accessorials=acc, included_on_lanes=included)
    return out


def make_diesel(rng: random.Random) -> dict[date, Decimal]:
    """Synthetic weekly diesel price, with a rise and a fall so stale fuel rates matter."""
    out = {}
    wk = START - timedelta(weeks=10)
    p = 3.62
    t = 0
    while wk <= END + timedelta(weeks=1):
        drift = 0.025 if t < 18 else -0.03
        p = max(2.95, min(4.80, p + drift + rng.gauss(0, 0.045)))
        out[wk] = Decimal(f"{p:.3f}")
        wk += timedelta(weeks=1)
        t += 1
    return out


def make_shipments(rng: random.Random, contracts: dict[str, Contract], n: int) -> list[Shipment]:
    days = (END - START).days
    weights = [1.0, 1.0, 1.1, 1.0, 0.9, 0.8]
    out = []
    used = set()
    for _ in range(n):
        cid = rng.choices([c[0] for c in CARRIERS], weights=weights)[0]
        lane = rng.choice(sorted(contracts[cid].lanes))
        o, d = lane.split("-")
        while True:
            sid = f"NL-{rng.randint(100000, 999999)}"
            if sid not in used:
                used.add(sid)
                break
        ship = START + timedelta(days=rng.randint(0, days))
        if ship.weekday() >= 5:
            ship -= timedelta(days=ship.weekday() - 4)
        w = int(min(14000, max(120, rng.lognormvariate(7.0, 0.85))))
        req = []
        if rng.random() < 0.38:
            allowed = [c for c in contracts[cid].accessorials
                       if c not in contracts[cid].included_on_lanes.get(lane, [])]
            req = sorted(rng.sample(allowed, k=min(len(allowed), rng.choice([1, 1, 2]))))
        out.append(Shipment(shipment_id=sid, carrier_id=cid, ship_date=ship, origin=o, destination=d,
                            weight_lb=w, pieces=max(1, w // rng.randint(250, 600)),
                            accessorials_requested=req))
    return sorted(out, key=lambda s: s.ship_date)


# ---------------------------------------------------------------------------- io

def save_world(contracts, diesel, shipments, data_dir: Path = config.DATA_DIR) -> None:
    (data_dir / "contracts").mkdir(parents=True, exist_ok=True)
    for c in contracts.values():
        (data_dir / "contracts" / f"{c.contract_id}.json").write_text(
            c.model_dump_json(indent=2), encoding="utf-8")
    with open(data_dir / "diesel_weekly.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["week_start", "diesel_usd_per_gal"])
        for k in sorted(diesel):
            w.writerow([k.isoformat(), str(diesel[k])])
    with open(data_dir / "tms_shipments.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["shipment_id", "carrier_id", "ship_date", "origin", "destination", "weight_lb",
                    "pieces", "accessorials_requested"])
        for s in shipments:
            w.writerow([s.shipment_id, s.carrier_id, s.ship_date.isoformat(), s.origin, s.destination,
                        s.weight_lb, s.pieces, ";".join(s.accessorials_requested)])


def load_contracts(data_dir: Path = config.DATA_DIR) -> dict[str, Contract]:
    out = {}
    for p in sorted((data_dir / "contracts").glob("*.json")):
        c = Contract.model_validate(json.loads(p.read_text(encoding="utf-8")))
        out[c.carrier_id] = c
    return out


def load_diesel(data_dir: Path = config.DATA_DIR) -> dict[date, Decimal]:
    with open(data_dir / "diesel_weekly.csv") as f:
        return {date.fromisoformat(r["week_start"]): Decimal(r["diesel_usd_per_gal"])
                for r in csv.DictReader(f)}


def load_shipments(data_dir: Path = config.DATA_DIR) -> dict[str, Shipment]:
    with open(data_dir / "tms_shipments.csv") as f:
        out = {}
        for r in csv.DictReader(f):
            out[r["shipment_id"]] = Shipment(
                shipment_id=r["shipment_id"], carrier_id=r["carrier_id"],
                ship_date=date.fromisoformat(r["ship_date"]), origin=r["origin"],
                destination=r["destination"], weight_lb=int(r["weight_lb"]), pieces=int(r["pieces"]),
                accessorials_requested=[a for a in r["accessorials_requested"].split(";") if a])
        return out
