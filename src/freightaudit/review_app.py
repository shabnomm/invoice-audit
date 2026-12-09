"""Review queue (Streamlit): the invoice beside its extracted fields, confidences and findings.

Run: freightaudit review   (or: streamlit run src/freightaudit/review_app.py -- <batch_dir>)

Reviewer decisions are written to the same hash-chained audit log as the engine's events.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

from freightaudit import config
from freightaudit.auditlog import AuditLog
from freightaudit.dispute import dispute_letter
from freightaudit.models import ExtractedInvoice
from freightaudit.northlane import load_contracts
from freightaudit.rating import Finding, RerateResult

LABEL = "Built by Civion to demonstrate our approach. Company and data are illustrative."


def batch_dir() -> Path:
    import os
    if os.environ.get("FREIGHTAUDIT_BATCH"):
        return Path(os.environ["FREIGHTAUDIT_BATCH"])
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    return Path(args[0]) if args else config.REPORTS_DIR / "test_batch"


def invoice_dir() -> Path:
    import os
    return Path(os.environ.get("FREIGHTAUDIT_INVOICES", config.INVOICE_DIR))


def audit_db() -> Path:
    import os
    return Path(os.environ.get("FREIGHTAUDIT_AUDIT_DB", config.AUDIT_DB))


@st.cache_data
def load_batch(path: str) -> list[dict]:
    return [json.loads(l) for l in open(Path(path) / "invoices.jsonl", encoding="utf-8")]


@st.cache_data
def page_image(pdf_path: str):
    import pypdfium2 as pdfium
    return pdfium.PdfDocument(pdf_path)[0].render(scale=1.4).to_pil()


def to_invoice(r: dict) -> ExtractedInvoice:
    f = dict(r["fields"])
    f["accessorials"] = r["fields"].get("accessorials") or {}
    return ExtractedInvoice.model_validate({k: v for k, v in f.items() if v is not None})


def to_result(r: dict) -> RerateResult:
    from decimal import Decimal
    res = RerateResult(billed_total=Decimal(r["billed_total"]) if r["billed_total"] else None,
                       expected_total=Decimal(r["expected_total"]) if r["expected_total"] else None)
    res.findings = [Finding(d["code"], d["message"], Decimal(d["billed"]), Decimal(d["expected"]))
                    for d in r["finding_details"]]
    return res


def main() -> None:
    st.set_page_config(page_title="Freight invoice review queue", layout="wide")
    st.caption(LABEL)
    st.title("Freight invoice review queue")
    rows = load_batch(str(batch_dir()))
    import os
    contracts = load_contracts(Path(os.environ.get("FREIGHTAUDIT_DATA", config.DATA_DIR)))
    show = st.radio("Show", ["Needs review", "Auto-disputed", "Approved", "All"], horizontal=True)
    want = {"Needs review": {"review"}, "Auto-disputed": {"dispute"}, "Approved": {"approve"},
            "All": {"review", "dispute", "approve"}}[show]
    queue = [r for r in rows if r["decision"] in want]
    st.write(f"{len(queue)} invoices")
    if not queue:
        return
    labels = [f"{r['file']}  |  {r['carrier_id']}  |  conf {r['inv_conf']:.2f}  |  overcharge ${float(r['overcharge']):,.2f}"
              for r in queue]
    i = st.selectbox("Invoice", range(len(queue)), format_func=lambda k: labels[k])
    r = queue[i]
    left, right = st.columns([1.1, 1])
    with left:
        st.image(page_image(str(invoice_dir() / r["file"])), use_container_width=True)
    with right:
        st.subheader("Findings")
        if not r["finding_details"]:
            st.success("No discrepancies against the contract.")
        for d in r["finding_details"]:
            oc = float(d["overcharge"])
            amount = (f"  \nOvercharge: ${oc:,.2f}" if oc > 0 else
                      f"  \nUndercharge: ${-oc:,.2f}" if oc < 0 else "")
            st.error(f"**{d['code']}**: {d['message']}" + amount)
        st.subheader("Extracted fields")
        table = [{"field": k, "value": v if not isinstance(v, dict) else ", ".join(f"{a} {b}" for a, b in v.items()),
                  "confidence": r["confidence"].get(k), "source": r["sources"].get(k)}
                 for k, v in r["fields"].items()]
        st.dataframe(table, hide_index=True, use_container_width=True)
        st.caption("Fields below the routing threshold sent this invoice here. Check them against the page.")
        c1, c2 = st.columns(2)
        log = AuditLog(audit_db())
        if c1.button("Approve as billed"):
            log.record(r["file"], "reviewed", {"decision": "approve"}, actor="reviewer")
            st.success("Approved and logged.")
        if c2.button("Confirm dispute"):
            log.record(r["file"], "reviewed", {"decision": "dispute", "overcharge": r["overcharge"]}, actor="reviewer")
            st.success("Dispute confirmed and logged.")
        if float(r["overcharge"]) > 0:
            c = contracts.get(r["carrier_id"] or "")
            st.subheader("Dispute draft")
            st.text_area("Edit before sending", dispute_letter(to_invoice(r), to_result(r), c, r["file"]), height=320)
        with st.expander("Audit trail"):
            st.json([{k: e[k] for k in ("ts", "event", "actor", "details")} for e in log.events(r["file"])])
        log.close()


main()
