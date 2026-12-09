"""Dispute letter drafts for confirmed overcharges. Plain text, one per invoice."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from .models import Contract, ExtractedInvoice
from .rating import RerateResult, fmt


def dispute_letter(inv: ExtractedInvoice, res: RerateResult, contract: Contract | None,
                   file_name: str, today: date | None = None) -> str:
    today = today or date.today()
    carrier = contract.carrier_name if contract else (inv.carrier_id or "Carrier")
    whole = res.codes & {"DUPLICATE", "NONEXISTENT_SHIPMENT"}
    lines = [
        "DRAFT - for review before sending",
        "",
        f"To: {carrier}, Billing Department",
        "From: Northlane Logistics, Accounts Payable",
        f"Date: {today:%d %B %Y}",
        f"Subject: Dispute of invoice {inv.invoice_number or file_name}"
        + (f", shipment {inv.shipment_id}" if inv.shipment_id else ""),
        "",
        "Dear Billing Team,",
        "",
    ]
    if whole:
        lines.append(f"We are not able to pay invoice {inv.invoice_number or file_name} "
                     f"({fmt(inv.total or Decimal('0'))}) for the following reason:")
    else:
        ref = f"under contract {contract.contract_id}" if contract else "under our contract"
        lines.append(f"We have audited invoice {inv.invoice_number or file_name} {ref} "
                     "and found the following differences:")
    lines.append("")
    for f in res.findings:
        if f.overcharge > 0 or whole:
            lines.append(f"  - {f.message}" + (f" Disputed: {fmt(f.overcharge)}." if f.overcharge > 0 and not whole else ""))
    lines.append("")
    if whole:
        lines.append("Please cancel this invoice, or send proof of delivery for the shipment if you "
                     "believe it is valid.")
    else:
        lines += [f"Billed: {fmt(res.billed_total or Decimal('0'))}",
                  f"Contract amount: {fmt(res.expected_total or Decimal('0'))}",
                  f"Amount disputed: {fmt(res.overcharge)}",
                  "",
                  f"We will pay {fmt(res.expected_total or Decimal('0'))} now. Please issue a "
                  f"credit note for {fmt(res.overcharge)} or a corrected invoice."]
    lines += ["", "Kind regards,", "Accounts Payable, Northlane Logistics", "",
              "(Northlane Logistics is a fictional company. Illustrative document.)"]
    return "\n".join(lines)
