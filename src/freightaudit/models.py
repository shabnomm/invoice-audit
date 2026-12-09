"""Data models: carrier contracts, shipment records and the invoice extraction schema."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

# Weight breaks used by every Northlane LTL contract, in pounds.
WEIGHT_BREAKS = [0, 500, 1000, 2000, 5000, 10000]

ACCESSORIAL_NAMES = {
    "LFG": "Liftgate delivery",
    "RES": "Residential delivery",
    "IDL": "Inside delivery",
    "APT": "Delivery appointment",
    "LAD": "Limited access delivery",
    "NTF": "Notify before delivery",
    "HAZ": "Hazardous materials",
}


class LaneRate(BaseModel):
    min_charge: Decimal
    rates: dict[int, Decimal]  # weight break (lb) -> $ per hundredweight (cwt)


class Amendment(BaseModel):
    amendment_id: str
    effective_from: date
    rate_multiplier: Decimal
    note: str = ""


class FuelRow(BaseModel):
    min_price: Decimal  # $/gal, inclusive
    max_price: Decimal  # $/gal, exclusive
    pct: Decimal        # surcharge in percent of linehaul


class Contract(BaseModel):
    contract_id: str
    carrier_id: str
    carrier_name: str
    scac: str
    effective_from: date
    effective_to: date
    lanes: dict[str, LaneRate]               # "CHI-ATL" -> rates
    amendments: list[Amendment] = Field(default_factory=list)
    fuel_table: list[FuelRow]
    accessorials: dict[str, Decimal]         # allowed code -> contracted price
    included_on_lanes: dict[str, list[str]] = Field(default_factory=dict)  # lane -> codes billed at $0


class Shipment(BaseModel):
    shipment_id: str
    carrier_id: str
    ship_date: date
    origin: str
    destination: str
    weight_lb: int
    pieces: int
    accessorials_requested: list[str] = Field(default_factory=list)

    @property
    def lane(self) -> str:
        return f"{self.origin}-{self.destination}"


class LineItem(BaseModel):
    kind: str            # "linehaul", "fuel" or "accessorial"
    code: Optional[str]  # accessorial code, None for linehaul and fuel
    description: str = ""
    amount: Decimal


class ExtractedInvoice(BaseModel):
    """The schema every invoice is extracted into. Any field may be missing (None)."""

    invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    carrier_id: Optional[str] = None
    shipment_id: Optional[str] = None
    ship_date: Optional[date] = None
    origin: Optional[str] = None
    destination: Optional[str] = None
    weight_lb: Optional[int] = None
    linehaul: Optional[Decimal] = None
    fuel: Optional[Decimal] = None
    accessorials: dict[str, Decimal] = Field(default_factory=dict)
    total: Optional[Decimal] = None

    @property
    def lane(self) -> Optional[str]:
        if self.origin and self.destination:
            return f"{self.origin}-{self.destination}"
        return None


# Fields scored in the extraction evaluation; "accessorials" is scored as one field
# (correct only if every billed code and amount is right).
SCORED_FIELDS = [
    "invoice_number", "invoice_date", "carrier_id", "shipment_id", "ship_date",
    "origin", "destination", "weight_lb", "linehaul", "fuel", "accessorials", "total",
]
# Fields the money math depends on: the router uses the lowest confidence among these.
# Ship date, lane and weight are not here because the engine re-rates on Northlane's own
# shipment record, found through the shipment id.
MONEY_FIELDS = ["carrier_id", "shipment_id", "linehaul", "fuel", "accessorials", "total"]
