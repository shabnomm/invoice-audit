"""Command line: freightaudit <command>."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import config


def cmd_generate(a):
    from .generator import main
    main()


def cmd_evaluate(a):
    from .evaluate import main
    main()


def cmd_run(a):
    from .pipeline import run_directory
    procs = run_directory(Path(a.invoices), Path(a.out))
    from collections import Counter
    print(json.dumps(Counter(p.decision for p in procs)))
    print(f"Findings, dispute drafts and audit log written to {a.out}")


def cmd_audit_one(a):
    from .confidence import extract
    from .extract import read_pdf
    from .pipeline import Context, invoice_confidence, load_model
    from .rating import rerate
    from .routing import decide

    ctx = Context.load()
    model, thr = load_model()
    ex = extract(read_pdf(Path(a.pdf)), ctx.contracts, ctx.shipments)
    model.apply([ex])
    res = rerate(ex.invoice, ctx.contracts, ctx.shipments, ctx.diesel)
    conf = invoice_confidence(ex)
    print(f"Invoice {ex.invoice.invoice_number}  carrier {ex.invoice.carrier_id}  shipment {ex.invoice.shipment_id}")
    print(f"Layout {ex.layout or 'unknown'}{'  (scan)' if ex.is_scan else ''}  lowest money-field confidence {conf:.3f}")
    print(f"Billed {res.billed_total}  contract {res.expected_total}  overcharge {res.overcharge}")
    for f in res.findings:
        print(f"  [{f.code}] {f.message}")
    print("Decision:", decide(conf, res.auditable, res.codes, res.overcharge, thr,
                                   ex.invoice.invoice_number is not None),
          "(duplicates are only checked in batch runs)")


def cmd_review(a):
    app = Path(__file__).with_name("review_app.py")
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app), "--", a.batch]))


def cmd_verify_log(a):
    from .auditlog import AuditLog
    log = AuditLog(Path(a.db))
    ok = log.verify()
    print(f"{len(log.events())} events, chain {'intact' if ok else 'BROKEN'}")
    sys.exit(0 if ok else 2)


def cmd_timing_kit(a):
    from .timing import make_kit
    print(f"Wrote {make_kit()}: key each invoice by hand, fill minutes and overcharge_spotted (yes/no).")


def cmd_timing_report(a):
    from .timing import report
    print(json.dumps(report(), indent=2))


def main(argv=None):
    p = argparse.ArgumentParser(prog="freightaudit", description="Freight invoice audit engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate", help="generate synthetic contracts, shipments and invoices").set_defaults(f=cmd_generate)
    sub.add_parser("evaluate", help="fit confidence model on dev, score the held-out test set").set_defaults(f=cmd_evaluate)
    r = sub.add_parser("run", help="audit a folder of invoice PDFs")
    r.add_argument("invoices"); r.add_argument("--out", default="audit_out"); r.set_defaults(f=cmd_run)
    o = sub.add_parser("audit-one", help="audit one invoice PDF and explain it")
    o.add_argument("pdf"); o.set_defaults(f=cmd_audit_one)
    v = sub.add_parser("review", help="open the review queue (needs the [review] extra)")
    v.add_argument("batch", nargs="?", default=str(config.REPORTS_DIR / "test_batch")); v.set_defaults(f=cmd_review)
    lg = sub.add_parser("verify-log", help="check the audit log hash chain")
    lg.add_argument("db", nargs="?", default=str(config.AUDIT_DB)); lg.set_defaults(f=cmd_verify_log)
    sub.add_parser("timing-kit", help="20 invoices to key by hand with a stopwatch").set_defaults(f=cmd_timing_kit)
    sub.add_parser("timing-report", help="summarise the filled stopwatch sheet").set_defaults(f=cmd_timing_report)
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
