"""Render a synthetic invoice to PDF in one of six carrier layouts, optionally as a scan.

A scan is the clean page rasterised, tilted and noised, with an invisible OCR text layer
whose text carries character errors (0/O, 1/l, 5/S, 8/B, dropped or swapped characters,
and rare true digit misreads). That is what a scanned PDF from a carrier portal looks like
to a text extractor.
"""
from __future__ import annotations

import io
import random
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from .models import ACCESSORIAL_NAMES, Contract, ExtractedInvoice
from .northlane import PLACES

W, H = letter

# How each layout names its charge lines.
ACC_LABELS = {
    "A": {c: n for c, n in ACCESSORIAL_NAMES.items()},
    "B": {"LFG": "LIFTGATE", "RES": "RESIDENTIAL DEL", "IDL": "INSIDE DEL", "APT": "APPOINTMENT",
          "LAD": "LTD ACCESS", "NTF": "NOTIFY", "HAZ": "HAZMAT"},
    "C": {c: f"Accessorial - {n}" for c, n in ACCESSORIAL_NAMES.items()},
    "D": {c: f"{c} {n}" for c, n in ACCESSORIAL_NAMES.items()},
    "E": {"LFG": "Tail-lift / liftgate", "RES": "Residential surcharge", "IDL": "Inside delivery",
          "APT": "Booked appointment", "LAD": "Limited access", "NTF": "Pre-delivery call",
          "HAZ": "Dangerous goods"},
    "F": {"LFG": "Lift Gate", "RES": "Residential", "IDL": "Threshold service", "APT": "Appt",
          "LAD": "Limited Access", "NTF": "Notification", "HAZ": "Hazmat"},
}


def m(x: Decimal) -> str:
    return f"{x:,.2f}"


def place(code: str) -> tuple[str, str]:
    city, st, z, *_ = PLACES[code]
    return f"{city}, {st} {z}", city


class Page:
    def __init__(self):
        self.ops = []

    def t(self, x, y, s, font="Helvetica", size=9.5, right=False):
        self.ops.append(("text", x, y, str(s), font, size, right))

    def line(self, x1, y1, x2, y2):
        self.ops.append(("line", x1, y1, x2, y2))

    def rect(self, x, y, w, h, fill=0.92):
        self.ops.append(("rect", x, y, w, h, fill))


def _charges(inv: ExtractedInvoice, layout: str):
    rows = [("linehaul", inv.linehaul)]
    rows.append(("fuel", inv.fuel))
    for c, a in sorted(inv.accessorials.items()):
        rows.append((c, a))
    return rows


def _fuel_pct(inv: ExtractedInvoice) -> str:
    if not inv.linehaul:
        return ""
    return f"{(inv.fuel / inv.linehaul * 100):.1f}%"


def _pro(inv: ExtractedInvoice, rng) -> str:
    return str(rng.randint(10**9, 10**10 - 1))


def layout_A(p: Page, inv, c: Contract, rng, pieces):
    p.t(40, 750, c.carrier_name.upper(), "Helvetica-Bold", 16)
    p.t(40, 734, "1200 Industrial Pkwy, Joliet, IL 60431  |  Tel 815-555-0142  |  SCAC " + c.scac, size=8)
    p.t(572, 750, "INVOICE", "Helvetica-Bold", 18, right=True)
    p.line(40, 725, 572, 725)
    y = 705
    for k, v in [("Invoice No:", inv.invoice_number), ("Invoice Date:", inv.invoice_date.isoformat()),
                 ("Ship Date:", inv.ship_date.isoformat()), ("BOL Number:", inv.shipment_id),
                 ("PRO Number:", _pro(inv, rng)), ("Account:", "NL-0042")]:
        p.t(360, y, k, "Helvetica-Bold"); p.t(450, y, v); y -= 14
    p.t(40, 705, "Bill To:", "Helvetica-Bold"); p.t(40, 691, "Northlane Logistics - Accounts Payable")
    p.t(40, 677, "PO Box 4410, Chicago, IL 60680")
    o, _ = place(inv.origin); d, _ = place(inv.destination)
    p.t(40, 610, "Shipper:", "Helvetica-Bold"); p.t(100, 610, "Northlane Logistics DC, " + o)
    p.t(40, 596, "Consignee:", "Helvetica-Bold"); p.t(100, 596, "Customer site, " + d)
    p.rect(40, 560, 532, 16)
    for x, h in [(45, "Description"), (300, "Weight"), (390, "Rate"), (567, "Amount")]:
        p.t(x, 565, h, "Helvetica-Bold", right=(x == 567))
    y = 545
    for kind, amt in _charges(inv, "A"):
        if kind == "linehaul":
            p.t(45, y, "Linehaul"); p.t(300, y, f"{inv.weight_lb:,} lb")
            p.t(390, y, f"{(amt / inv.weight_lb * 100):.2f}/cwt")
        elif kind == "fuel":
            p.t(45, y, "Fuel Surcharge"); p.t(390, y, _fuel_pct(inv))
        else:
            p.t(45, y, ACC_LABELS["A"][kind])
        p.t(567, y, m(amt), right=True); y -= 15
    p.line(380, y + 5, 572, y + 5)
    p.t(390, y - 10, "TOTAL DUE", "Helvetica-Bold", 11); p.t(567, y - 10, "$" + m(inv.total), "Helvetica-Bold", 11, right=True)
    p.t(40, 80, "Terms: Net 30. Remit to Ridgeline Freight Lines, Dept 1187, Joliet IL 60431.", size=8)


def layout_B(p: Page, inv, c, rng, pieces):
    p.rect(0, 742, W, 50, fill=0.85)
    p.t(36, 760, c.carrier_name, "Helvetica-Bold", 18)
    p.t(576, 760, "FREIGHT BILL", "Helvetica-Bold", 13, right=True)
    y = 715
    p.t(36, y, f"Inv # {inv.invoice_number}"); p.t(220, y, f"Bill Date {inv.invoice_date:%m/%d/%Y}")
    p.t(400, y, f"Pickup Date {inv.ship_date:%m/%d/%Y}")
    y -= 16
    p.t(36, y, f"Customer Ref {inv.shipment_id}"); p.t(220, y, f"Pro {_pro(inv, rng)}")
    p.t(400, y, f"Pcs {pieces}  Wt {inv.weight_lb}")
    o, _ = place(inv.origin); d, _ = place(inv.destination)
    p.t(36, 670, f"Origin: {o.replace(',', '')}")
    p.t(36, 655, f"Dest: {d.replace(',', '')}")
    p.t(36, 625, "CHARGE", "Helvetica-Bold"); p.t(576, 625, "USD", "Helvetica-Bold", right=True)
    p.line(36, 620, 576, 620)
    y = 605
    for kind, amt in _charges(inv, "B"):
        label = {"linehaul": "FREIGHT CHARGES", "fuel": "FSC " + _fuel_pct(inv)}.get(kind) or ACC_LABELS["B"][kind]
        p.t(36, y, label); p.t(576, y, m(amt), right=True); y -= 14
    p.line(36, y + 4, 576, y + 4)
    p.t(36, y - 12, "AMOUNT DUE USD", "Helvetica-Bold", 11); p.t(576, y - 12, m(inv.total), "Helvetica-Bold", 11, right=True)
    p.t(36, 60, "Questions? billing@bluewater.example  Ref acct 88-1042", size=8)


def layout_C(p: Page, inv, c, rng, pieces):
    p.t(306, 755, c.carrier_name, "Helvetica-Bold", 15)
    p.t(306, 740, "LTL freight invoice", size=9)
    p.t(40, 755, "PRX", "Helvetica-Bold", 30)
    y = 705
    pairs = [(f"Invoice {inv.invoice_number}", f"Date {inv.invoice_date:%d %b %Y}"),
             (f"Shipped {inv.ship_date:%d %b %Y}", f"Reference {inv.shipment_id}"),
             (f"Wt (lbs) {inv.weight_lb}", f"Pieces {pieces}")]
    for a, b in pairs:
        p.t(40, y, a); p.t(320, y, b); y -= 15
    o, _ = place(inv.origin); d, _ = place(inv.destination)
    p.t(40, 640, "From", "Helvetica-Bold"); p.t(80, 640, o)
    p.t(320, 640, "To", "Helvetica-Bold"); p.t(345, 640, d)
    y = 600
    for kind, amt in _charges(inv, "C"):
        label = {"linehaul": "Transportation", "fuel": "Fuel Adj."}.get(kind) or ACC_LABELS["C"][kind]
        p.t(60, y, label); p.t(500, y, m(amt), right=True); y -= 14
    p.t(60, y - 10, "Invoice Total", "Helvetica-Bold"); p.t(500, y - 10, m(inv.total), "Helvetica-Bold", right=True)
    p.t(40, 70, "Prairie Express LTL accepts ACH. Account 4421-77.", size=8)


def layout_D(p: Page, inv, c, rng, pieces):
    p.t(40, 755, c.carrier_name, "Helvetica-Bold", 14)
    p.t(572, 755, "STATEMENT / INVOICE", "Helvetica-Bold", 12, right=True)
    y = 720
    for k, v in [("Document No.", inv.invoice_number),
                 ("Statement Date", f"{inv.invoice_date:%B} {inv.invoice_date.day}, {inv.invoice_date.year}"),
                 ("Shipment Date", f"{inv.ship_date:%B} {inv.ship_date.day}, {inv.ship_date.year}"),
                 ("Shipper's BOL", inv.shipment_id), ("Billed Weight", f"{inv.weight_lb:,} LB")]:
        p.t(40, y, k); p.t(160, y, v); y -= 14
    o, od = place(inv.origin); d, dd = place(inv.destination)
    p.t(330, 720, "Lane:", "Helvetica-Bold"); p.t(370, 720, f"{od} to {dd}")
    p.t(330, 706, f"Orig zip {PLACES[inv.origin][2]}  Dest zip {PLACES[inv.destination][2]}")
    y = 620
    p.t(40, y + 18, "Current charges", "Helvetica-Bold")
    for kind, amt in _charges(inv, "D"):
        label = {"linehaul": "Base Rate", "fuel": "Fuel Surcharge"}.get(kind) or ACC_LABELS["D"][kind]
        p.t(60, y, label); p.t(560, y, m(amt), right=True); y -= 14
    p.t(60, y - 6, "Current Charges", "Helvetica-Bold"); p.t(560, y - 6, m(inv.total), "Helvetica-Bold", right=True)
    prev = Decimal(rng.randint(400, 3000)) + Decimal(rng.choice(["0.00", "0.50", "0.25"]))
    paid = Decimal(rng.randint(300, int(prev)))
    y -= 40
    p.t(60, y, "Previous Balance"); p.t(560, y, m(prev), right=True)
    p.t(60, y - 14, "Payments Received"); p.t(560, y - 14, "-" + m(paid), right=True)
    p.t(60, y - 30, "Total Account Balance", "Helvetica-Bold")
    p.t(560, y - 30, m(prev - paid + inv.total), "Helvetica-Bold", right=True)
    p.t(40, 60, "Pay current charges by due date. Keystone Valley Carriers, Harrisburg PA 17111.", size=8)


def layout_E(p: Page, inv, c, rng, pieces):
    p.t(40, 755, c.carrier_name, "Times-Bold", 17)
    p.t(40, 740, "Freight invoice", "Times-Roman", 11)
    y = 700
    kg = round(inv.weight_lb * 0.45359237)
    for k, v in [("Invoice ref", inv.invoice_number), ("Invoice date", f"{inv.invoice_date:%d-%b-%y}".upper()),
                 ("Despatch date", f"{inv.ship_date:%d-%b-%y}".upper()), ("Consignment ref", inv.shipment_id),
                 ("Gross weight", f"{kg} kg / {inv.weight_lb} lb")]:
        p.t(330, y, k, "Times-Bold", 10); p.t(430, y, v, "Times-Roman", 10); y -= 14
    o, _ = place(inv.origin); d, _ = place(inv.destination)
    p.t(40, 700, "Collection", "Times-Bold", 10); p.t(40, 686, o, "Times-Roman", 10)
    p.t(40, 660, "Delivery", "Times-Bold", 10); p.t(40, 646, d, "Times-Roman", 10)
    y = 590
    for kind, amt in _charges(inv, "E"):
        label = {"linehaul": "Line Haul Charge", "fuel": "Fuel Surcharge (FSC)"}.get(kind) or ACC_LABELS["E"][kind]
        p.t(60, y, label, "Times-Roman", 10); p.t(540, y, m(amt), "Times-Roman", 10, right=True); y -= 14
    p.t(60, y - 10, "Total payable (USD)", "Times-Bold", 11); p.t(540, y - 10, m(inv.total), "Times-Bold", 11, right=True)
    p.t(40, 60, "Summit Road Logistics. VAT not applicable. Ref 7781.", "Times-Roman", 8)


def layout_F(p: Page, inv, c, rng, pieces):
    p.rect(30, 730, 552, 40, fill=0.9)
    p.t(40, 745, c.carrier_name, "Courier-Bold", 15)
    p.t(572, 745, "BILL", "Courier-Bold", 15, right=True)
    y = 705
    for k, v in [("Bill No.", inv.invoice_number), ("Billing Date", f"{inv.invoice_date:%Y.%m.%d}"),
                 ("Pick-up", f"{inv.ship_date:%Y.%m.%d}"), ("Your Reference", inv.shipment_id)]:
        p.t(40, y, f"{k}", "Courier"); p.t(170, y, v, "Courier"); y -= 13
    o, _ = place(inv.origin); d, _ = place(inv.destination)
    p.t(330, 705, "Ship From " + o, "Courier", 8.5)
    p.t(330, 692, "Ship To   " + d, "Courier", 8.5)
    p.t(330, 679, f"Weight {inv.weight_lb} LBS  Handling units {pieces}", "Courier", 8.5)
    y = 620
    for kind, amt in _charges(inv, "F"):
        label = {"linehaul": "LTL Freight", "fuel": "Fuel"}.get(kind) or ACC_LABELS["F"][kind]
        p.t(40, y, label, "Courier"); p.t(560, y, m(amt), "Courier", right=True); y -= 13
    p.t(40, y - 12, "Please Pay", "Courier-Bold"); p.t(560, y - 12, m(inv.total), "Courier-Bold", right=True)


LAYOUTS = {"A": layout_A, "B": layout_B, "C": layout_C, "D": layout_D, "E": layout_E, "F": layout_F}

CONFUSABLE = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "B": "8",
              "2": "Z", "6": "b", ".": ",", ",": "."}
TRUE_MISREAD = {"3": "8", "8": "3", "6": "8", "1": "7", "7": "1", "5": "6", "9": "8"}


def ocr_noise(s: str, rng: random.Random, p_conf: float, p_true: float) -> str:
    out = []
    for ch in s:
        r = rng.random()
        if ch in CONFUSABLE and r < p_conf:
            out.append(CONFUSABLE[ch])
        elif ch in TRUE_MISREAD and r < p_conf + p_true:
            out.append(TRUE_MISREAD[ch])
        elif ch == " " and r < 0.01:
            continue
        else:
            out.append(ch)
    return "".join(out)


def _draw(cv: canvas.Canvas, ops, invisible=False, noise=None):
    for op in ops:
        if op[0] == "text":
            _, x, y, s, font, size, right = op
            if noise:
                s = noise(s)
            if invisible:
                tx = cv.beginText()
                tx.setTextRenderMode(3)
                tx.setFont(font, size)
                xx = x - cv.stringWidth(s, font, size) if right else x
                tx.setTextOrigin(xx, y)
                tx.textOut(s)
                cv.drawText(tx)
            else:
                cv.setFont(font, size)
                (cv.drawRightString if right else cv.drawString)(x, y, s)
        elif not invisible and op[0] == "line":
            cv.line(*op[1:])
        elif not invisible and op[0] == "rect":
            _, x, y, w, h, fill = op
            cv.setFillGray(fill); cv.rect(x, y, w, h, stroke=0, fill=1); cv.setFillGray(0)


def render_invoice(inv: ExtractedInvoice, contract: Contract, layout: str, path: Path,
                   scanned: bool = False, rng: random.Random | None = None, pieces: int = 1) -> None:
    rng = rng or random.Random(0)
    page = Page()
    LAYOUTS[layout](page, inv, contract, rng, pieces)
    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=letter)
    cv.setTitle(f"{contract.carrier_name} invoice {inv.invoice_number}")
    cv.setAuthor("Synthetic, generated by freightaudit (illustrative data)")
    _draw(cv, page.ops)
    cv.showPage(); cv.save()
    if not scanned:
        path.write_bytes(buf.getvalue())
        return

    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter
    import numpy as np

    pdf = pdfium.PdfDocument(buf.getvalue())
    img = pdf[0].render(scale=110 / 72).to_pil().convert("L")
    img = img.rotate(rng.uniform(-0.8, 0.8), fillcolor=255, resample=Image.BICUBIC)
    arr = np.asarray(img, dtype=np.float32)
    nrng = np.random.default_rng(rng.randint(0, 2**31))
    arr = np.clip(arr * nrng.uniform(0.9, 1.0) + nrng.normal(0, 14, arr.shape) + 12, 0, 255)
    img = Image.fromarray(arr.astype("uint8")).filter(ImageFilter.GaussianBlur(0.6))
    jbuf = io.BytesIO(); img.save(jbuf, format="JPEG", quality=55); jbuf.seek(0)

    p_conf = rng.uniform(0.01, 0.07)
    p_true = rng.uniform(0.0, 0.012)
    nrand = random.Random(rng.randint(0, 2**31))
    out = io.BytesIO()
    cv = canvas.Canvas(out, pagesize=letter)
    cv.setTitle(f"Scan {path.stem}")
    from reportlab.lib.utils import ImageReader
    cv.drawImage(ImageReader(jbuf), 0, 0, width=W, height=H)
    _draw(cv, page.ops, invisible=True, noise=lambda s: ocr_noise(s, nrand, p_conf, p_true))
    cv.showPage(); cv.save()
    path.write_bytes(out.getvalue())
