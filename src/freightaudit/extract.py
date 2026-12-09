"""Invoice extraction: two independent passes over the PDF text layer.

* Template pass. One hand-written template per known carrier layout (strict regexes, no
  repair). Exact when the layout is known and the text is clean; silent otherwise.
* Generic pass. Label synonyms common in LTL billing, Northlane's own reference format
  (NL-######), known place names and zips, OCR character repair inside numbers, and a
  rule that the total is the amount equal to the sum of the charge lines when no total
  label is found. Works on layouts it has never seen, less exactly.

Where the passes agree, a field is very likely right; where they disagree or only one
answers, `confidence.py` turns that and the validator results into a calibrated
probability. No LLM is used. An LLM pass could be added as a third pass in `passes()`.

The generic pass was written from layouts A to E. Layout F's labels ("Bill No.",
"Billing Date", "Please Pay", "Threshold service") were deliberately not added, because
layout F stands for a carrier the extractor has never seen.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

import pdfplumber

from .models import ExtractedInvoice
from .northlane import CARRIERS, ORIGINS, PLACES

MONEY_RE = r"\$?\s?(-?[\d,]+\.\d{2})"


@dataclass
class PageText:
    text: str
    is_scan: bool
    path: Optional[Path] = None


def read_pdf(path: Path) -> PageText:
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        text = page.extract_text() or ""
        big_image = any((im["x1"] - im["x0"]) > page.width * 0.8 for im in page.images)
    return PageText(text=text, is_scan=big_image, path=Path(path))


def parse_money(s: Optional[str]) -> Optional[Decimal]:
    if s is None:
        return None
    s = s.replace("$", "").replace(" ", "")
    m = re.fullmatch(r"-?\d{1,3}(?:[,.]\d{3})*[.,]\d{2}|-?\d+[.,]\d{2}", s)
    if not m:
        return None
    body, dec = s[:-3], s[-2:]
    body = body.replace(",", "").replace(".", "")
    try:
        return Decimal(f"{body}.{dec}")
    except InvalidOperation:
        return None


DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d %b %Y", "%B %d, %Y", "%d-%b-%y", "%Y.%m.%d",
                "%d/%m/%Y", "%b %d, %Y", "%d %B %Y"]


def parse_date(s: Optional[str], formats=DATE_FORMATS) -> Optional[date]:
    if not s:
        return None
    s = s.strip().rstrip(".")
    for fmt in formats:
        try:
            d = datetime.strptime(s, fmt).date()
            if 2020 <= d.year <= 2030:
                return d
        except ValueError:
            continue
    return None


ZIP_TO_PLACE = {v[2]: k for k, v in PLACES.items()}
CITY_TO_PLACE = {v[0].lower(): k for k, v in PLACES.items()}


# ============================================================================ template pass

@dataclass
class Template:
    fingerprint: list[str]
    carrier_id: str
    fields: dict[str, str]               # field -> regex with one group
    date_format: str
    linehaul: str
    fuel: str
    total: str
    acc_labels: dict[str, str]           # printed label -> code
    weight_unit_re: str = ""
    origin_re: str = ""
    dest_re: str = ""


def _acc(pairs):
    return {label: code for code, label in pairs.items()}


TEMPLATES = {
    "A": Template(["RIDGELINE FREIGHT LINES"], "C1",
                  {"invoice_number": r"Invoice No:\s*(\S+)", "invoice_date": r"Invoice Date:\s*(\S+)",
                   "ship_date": r"Ship Date:\s*(\S+)", "shipment_id": r"BOL Number:\s*(\S+)",
                   "weight_lb": r"^Linehaul\s+([\d,]+) lb"},
                  "%Y-%m-%d", r"^Linehaul .* ([\d,]+\.\d{2})$", r"^Fuel Surcharge .* ([\d,]+\.\d{2})$",
                  r"TOTAL DUE \$([\d,]+\.\d{2})",
                  _acc({"LFG": "Liftgate delivery", "RES": "Residential delivery", "IDL": "Inside delivery",
                        "APT": "Delivery appointment", "LAD": "Limited access delivery",
                        "NTF": "Notify before delivery", "HAZ": "Hazardous materials"}),
                  origin_re=r"Shipper: .*?(\d{5})$", dest_re=r"Consignee: .*?(\d{5})$"),
    "B": Template(["Bluewater Transport"], "C2",
                  {"invoice_number": r"Inv # (\S+)", "invoice_date": r"Bill Date (\S+)",
                   "ship_date": r"Pickup Date (\S+)", "shipment_id": r"Customer Ref (\S+)",
                   "weight_lb": r" Wt (\d+)$"},
                  "%m/%d/%Y", r"^FREIGHT CHARGES ([\d,]+\.\d{2})$", r"^FSC [\d.]+% ([\d,]+\.\d{2})$",
                  r"^AMOUNT DUE USD ([\d,]+\.\d{2})$",
                  _acc({"LFG": "LIFTGATE", "RES": "RESIDENTIAL DEL", "IDL": "INSIDE DEL", "APT": "APPOINTMENT",
                        "LAD": "LTD ACCESS", "NTF": "NOTIFY", "HAZ": "HAZMAT"}),
                  origin_re=r"^Origin: .* (\d{5})$", dest_re=r"^Dest: .* (\d{5})$"),
    "C": Template(["Prairie Express LTL"], "C3",
                  {"invoice_number": r"^Invoice (\S+) Date", "invoice_date": r" Date (\d{2} \w{3} \d{4})$",
                   "ship_date": r"^Shipped (\d{2} \w{3} \d{4})", "shipment_id": r"Reference (\S+)$",
                   "weight_lb": r"^Wt \(lbs\) (\d+)"},
                  "%d %b %Y", r"^Transportation ([\d,]+\.\d{2})$", r"^Fuel Adj\. ([\d,]+\.\d{2})$",
                  r"^Invoice Total ([\d,]+\.\d{2})$",
                  _acc({c: f"Accessorial - {n}" for c, n in {
                      "LFG": "Liftgate delivery", "RES": "Residential delivery", "IDL": "Inside delivery",
                      "APT": "Delivery appointment", "LAD": "Limited access delivery",
                      "NTF": "Notify before delivery", "HAZ": "Hazardous materials"}.items()}),
                  origin_re=r"^From .*?(\d{5}) To", dest_re=r" To .*?(\d{5})$"),
    "D": Template(["Keystone Valley Carriers"], "C4",
                  {"invoice_number": r"Document No\. (\S+)", "invoice_date": r"Statement Date (\w+ \d{1,2}, \d{4})",
                   "ship_date": r"Shipment Date (\w+ \d{1,2}, \d{4})", "shipment_id": r"Shipper's BOL (\S+)",
                   "weight_lb": r"Billed Weight ([\d,]+) LB"},
                  "%B %d, %Y", r"^Base Rate ([\d,]+\.\d{2})$", r"^Fuel Surcharge ([\d,]+\.\d{2})$",
                  r"^Current Charges ([\d,]+\.\d{2})$",
                  _acc({c: f"{c} {n}" for c, n in {
                      "LFG": "Liftgate delivery", "RES": "Residential delivery", "IDL": "Inside delivery",
                      "APT": "Delivery appointment", "LAD": "Limited access delivery",
                      "NTF": "Notify before delivery", "HAZ": "Hazardous materials"}.items()}),
                  origin_re=r"Orig zip (\d{5})", dest_re=r"Dest zip (\d{5})"),
    "E": Template(["Summit Road Logistics"], "C5",
                  {"invoice_number": r"Invoice ref (\S+)", "invoice_date": r"Invoice date (\S+)",
                   "ship_date": r"Despatch date (\S+)", "shipment_id": r"Consignment ref (\S+)",
                   "weight_lb": r"Gross weight \d+ kg / (\d+) lb"},
                  "%d-%b-%y", r"^Line Haul Charge ([\d,]+\.\d{2})$", r"^Fuel Surcharge \(FSC\) ([\d,]+\.\d{2})$",
                  r"^Total payable \(USD\) ([\d,]+\.\d{2})$",
                  _acc({"LFG": "Tail-lift / liftgate", "RES": "Residential surcharge", "IDL": "Inside delivery",
                        "APT": "Booked appointment", "LAD": "Limited access", "NTF": "Pre-delivery call",
                        "HAZ": "Dangerous goods"}),
                  origin_re=r"^(?:Collection.*\n)?.*?(\d{5}) Invoice date", dest_re=r"^.*?(\d{5}) Gross weight"),
}


def detect_layout(text: str) -> Optional[str]:
    for key, t in TEMPLATES.items():
        if any(fp in text for fp in t.fingerprint):
            return key
    return None


def template_pass(pt: PageText) -> tuple[Optional[str], ExtractedInvoice]:
    text = pt.text
    key = detect_layout(text)
    inv = ExtractedInvoice()
    if key is None:
        return None, inv
    t = TEMPLATES[key]
    inv.carrier_id = t.carrier_id

    def grab(rx):
        m = re.search(rx, text, re.M)
        return m.group(1) if m else None

    inv.invoice_number = grab(t.fields["invoice_number"])
    inv.invoice_date = parse_date(grab(t.fields["invoice_date"]), [t.date_format])
    inv.ship_date = parse_date(grab(t.fields["ship_date"]), [t.date_format])
    sid = grab(t.fields["shipment_id"])
    inv.shipment_id = sid if sid and re.fullmatch(r"NL-\d{6}", sid) else None
    w = grab(t.fields["weight_lb"])
    inv.weight_lb = int(w.replace(",", "")) if w and re.fullmatch(r"[\d,]+", w) else None
    o, d = grab(t.origin_re), grab(t.dest_re)
    inv.origin = ZIP_TO_PLACE.get(o) if o else None
    inv.destination = ZIP_TO_PLACE.get(d) if d else None
    inv.linehaul = parse_money(grab(t.linehaul))
    inv.fuel = parse_money(grab(t.fuel))
    inv.total = parse_money(grab(t.total))
    for line in text.splitlines():
        for label, code in t.acc_labels.items():
            m = re.fullmatch(re.escape(label) + r" ([\d,]+\.\d{2})", line.strip())
            if m:
                inv.accessorials[code] = parse_money(m.group(1))
    return key, inv


# ============================================================================ generic pass

DIGIT_REPAIR = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "S": "5", "B": "8", "Z": "2",
                              "b": "6"})
NUMERIC_TOKEN = re.compile(r"^[\$\-]?[0-9OolISBZb][0-9OolISBZb,.\-/]*[0-9OolISBZb]$")

LINEHAUL_WORDS = ["linehaul", "line haul", "freight charges", "transportation", "base rate",
                  "ltl freight", "freight charge"]
FUEL_WORDS = ["fuel", "fsc"]
ACC_WORDS = {
    "LFG": ["liftgate", "lift gate", "tail-lift", "tail lift"],
    "RES": ["residential"],
    "IDL": ["inside del"],
    "APT": ["appointment", "appt"],
    "LAD": ["limited access", "ltd access"],
    "NTF": ["notify", "notification", "pre-delivery call", "call before"],
    "HAZ": ["hazardous", "hazmat", "dangerous goods"],
}
TOTAL_WORDS = ["total due", "amount due", "invoice total", "current charges", "total payable",
               "balance due", "total amount"]
TOTAL_EXCLUDE = ["account balance", "previous balance", "payments"]
LABELS = {
    "invoice_number": ["invoice no", "invoice number", "invoice #", "inv #", "inv no", "invoice ref",
                       "document no", "invoice"],
    "invoice_date": ["invoice date", "bill date", "statement date", "date"],
    "ship_date": ["ship date", "pickup date", "shipped", "shipment date", "despatch date", "pickup"],
    "weight_lb": ["billed weight", "gross weight", "wt (lbs)", "weight", "wt"],
}


@dataclass
class GenericResult:
    inv: ExtractedInvoice
    repairs: dict[str, int] = field(default_factory=dict)   # field -> OCR characters repaired
    doc_repairs: int = 0
    total_from_sum: bool = False
    unclassified_amounts: int = 0   # amount lines the pass could not name (a possible unknown charge)


def repair_token(tok: str) -> tuple[str, int]:
    if not NUMERIC_TOKEN.match(tok):
        return tok, 0
    digits = sum(ch.isdigit() for ch in tok)
    if digits < max(2, len(tok) // 2):
        return tok, 0
    fixed = tok.translate(DIGIT_REPAIR)
    return fixed, sum(a != b for a, b in zip(tok, fixed))


def repair_line(line: str) -> tuple[str, int]:
    out, n = [], 0
    for tok in line.split(" "):
        if tok.startswith("NL-"):
            tail = tok[3:]
            fixed = tail.translate(DIGIT_REPAIR)
            n += sum(a != b for a, b in zip(tail, fixed))
            out.append("NL-" + fixed)
            continue
        f, k = repair_token(tok)
        out.append(f)
        n += k
    return " ".join(out), n


def _after_label(line_l: str, line: str, labels: list[str]) -> Optional[str]:
    for lab in labels:
        i = line_l.find(lab)
        if i >= 0:
            rest = line[i + len(lab):].lstrip(" :#.")
            if rest:
                return rest
    return None


def _carrier_from_text(text: str) -> Optional[str]:
    head = " ".join(text.splitlines()[:3]).lower()
    best, best_r = None, 0.0
    for cid, name, scac, _ in CARRIERS:
        n = name.lower()
        for k in range(0, max(1, len(head) - len(n) + 1)):
            r = difflib.SequenceMatcher(None, n, head[k:k + len(n)]).ratio()
            if r > best_r:
                best, best_r = cid, r
            if r == 1.0:
                return cid
    return best if best_r >= 0.8 else None


def _find_date(rest: Optional[str]) -> Optional[date]:
    if not rest:
        return None
    toks = rest.split()
    for n in (3, 2, 1):
        for i in range(0, max(0, len(toks) - n + 1)):
            d = parse_date(" ".join(toks[i:i + n]))
            if d:
                return d
    return None


def generic_pass(pt: PageText) -> GenericResult:
    res = GenericResult(ExtractedInvoice())
    inv = res.inv
    raw_lines = [l for l in pt.text.splitlines() if l.strip()]
    lines = []
    for l in raw_lines:
        fixed, n = repair_line(l)
        lines.append((fixed, n))
        res.doc_repairs += n

    inv.carrier_id = _carrier_from_text(pt.text)

    # Northlane's own reference: the shipment id format is ours, so search for it directly.
    for l, n in lines:
        m = re.search(r"\bNL-(\d{6})\b", l)
        if m:
            inv.shipment_id = "NL-" + m.group(1)
            res.repairs["shipment_id"] = n
            break

    # Invoice number, dates, weight by label.
    for fld in ("invoice_number", "invoice_date", "ship_date"):
        for l, n in lines:
            ll = l.lower()
            labels = LABELS[fld]
            if fld == "invoice_date" and any(s in ll for s in ("ship date", "pickup date", "shipment date",
                                                               "despatch date")) \
                    and not any(s in ll for s in ("invoice date", "bill date", "statement date")):
                continue
            rest = _after_label(ll, l, labels)
            if rest is None:
                continue
            if fld == "invoice_number":
                tok = rest.split()[0] if rest.split() else ""
                if sum(ch.isdigit() for ch in tok) >= 3 and not tok.startswith("NL-"):
                    inv.invoice_number = tok
                    res.repairs[fld] = n
                    break
            else:
                d = _find_date(rest)
                if d:
                    setattr(inv, fld, d)
                    res.repairs[fld] = n
                    break

    for l, n in lines:
        m = re.search(r"([\d,]{2,7})\s*(?:lb|lbs)\b", l, re.I)
        if m:
            inv.weight_lb = int(m.group(1).replace(",", ""))
            res.repairs["weight_lb"] = n
            break
    if inv.weight_lb is None:
        for l, n in lines:
            m = re.search(r"\b(?:Wt|Weight)\b[^\d]{0,12}([\d,]{2,7})\b(?!\s*kg)", l, re.I)
            if m:
                inv.weight_lb = int(m.group(1).replace(",", ""))
                res.repairs["weight_lb"] = n
                break

    # Places: Northlane's origins and destination zips (or city names).
    zips = re.findall(r"\b(\d{5})\b", pt.text.translate(DIGIT_REPAIR))
    codes = [ZIP_TO_PLACE[z] for z in zips if z in ZIP_TO_PLACE]
    if not codes:
        low = pt.text.lower()
        codes = [c for city, c in CITY_TO_PLACE.items() if city in low]
    inv.origin = next((c for c in codes if c in ORIGINS), None)
    inv.destination = next((c for c in codes if c not in ORIGINS), None)

    # Charge lines: description + amount at end of line.
    amounts_unlabelled = []
    for l, n in lines:
        m = re.search(r"(-?[\d,]+[.,]\d{2})$", l)
        if not m:
            continue
        amt = parse_money(m.group(1))
        if amt is None:
            continue
        desc = l[:m.start()].lower()
        if any(w in desc for w in TOTAL_EXCLUDE):
            continue
        if any(w in desc for w in TOTAL_WORDS):
            if inv.total is None:
                inv.total = amt
                res.repairs["total"] = n
            continue
        if any(w in desc for w in LINEHAUL_WORDS) and inv.linehaul is None:
            inv.linehaul = amt
            res.repairs["linehaul"] = n
            continue
        if any(w in desc for w in FUEL_WORDS) and inv.fuel is None:
            inv.fuel = amt
            res.repairs["fuel"] = n
            continue
        code = next((c for c, ws in ACC_WORDS.items() if any(w in desc for w in ws)), None)
        if code:
            inv.accessorials[code] = amt
            res.repairs["accessorials"] = res.repairs.get("accessorials", 0) + n
            continue
        amounts_unlabelled.append((amt, n))

    if inv.total is None and inv.linehaul is not None:
        s = inv.linehaul + (inv.fuel or 0) + sum(inv.accessorials.values(), Decimal("0"))
        for amt, n in amounts_unlabelled:
            if amt == s:
                inv.total, res.total_from_sum = amt, True
                res.repairs["total"] = n
                break
        if inv.total is None and amounts_unlabelled:
            amt, n = max(amounts_unlabelled)
            inv.total = amt
            res.repairs["total"] = n
    res.unclassified_amounts = len(amounts_unlabelled) - (1 if inv.total in [a for a, _ in amounts_unlabelled] else 0)
    return res
