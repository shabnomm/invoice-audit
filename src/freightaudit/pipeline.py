"""End-to-end run: PDFs in, findings, routing decisions, dispute drafts and audit log out.

    PDF -> extract (template pass + generic pass) -> merge, validate, calibrated confidence
        -> re-rate against contract -> findings with explanations
        -> route (approve / dispute / review) -> dispute drafts, audit log, findings report
"""
from __future__ import annotations

import json
import pickle
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional

from . import config
from .auditlog import AuditLog, file_sha256
from .confidence import ConfidenceModel, Extraction, extract
from .dispute import dispute_letter
from .extract import read_pdf
from .models import MONEY_FIELDS, SCORED_FIELDS
from .northlane import load_contracts, load_diesel, load_shipments
from .rating import History, RerateResult, rerate
from .routing import decide


@dataclass
class Context:
    contracts: dict
    shipments: dict
    diesel: dict

    @classmethod
    def load(cls, data_dir: Path = config.DATA_DIR) -> "Context":
        return cls(load_contracts(data_dir), load_shipments(data_dir), load_diesel(data_dir))


@dataclass
class Processed:
    file: str
    ex: Extraction
    res: RerateResult
    seconds: float
    inv_conf: float = 0.0
    decision: str = ""

    def row(self) -> dict:
        inv = self.ex.invoice
        return {
            "file": self.file, "layout": self.ex.layout or "unknown", "scan": self.ex.is_scan,
            "invoice_number": inv.invoice_number, "carrier_id": inv.carrier_id,
            "shipment_id": inv.shipment_id, "billed_total": str(inv.total) if inv.total is not None else "",
            "expected_total": str(self.res.expected_total) if self.res.expected_total is not None else "",
            "overcharge": str(self.res.overcharge), "codes": sorted(self.res.codes),
            "auditable": self.res.auditable, "inv_conf": round(self.inv_conf, 4),
            "decision": self.decision,
            "findings": [f.message for f in self.res.findings],
        }


def invoice_confidence(ex: Extraction) -> float:
    return min(ex.confidence.get(f, 0.0) if ex.present.get(f) or f == "accessorials" else 0.0
               for f in MONEY_FIELDS)


def extract_files(files: list[Path], ctx: Context) -> list[tuple[Extraction, float]]:
    out = []
    for p in files:
        t0 = time.perf_counter()
        ex = extract(read_pdf(p), ctx.contracts, ctx.shipments)
        out.append((ex, time.perf_counter() - t0))
    return out


def rerate_all(files: list[Path], exs: list[tuple[Extraction, float]], ctx: Context) -> list[Processed]:
    history = History()
    out = []
    for p, (ex, secs) in zip(files, exs):
        t0 = time.perf_counter()
        res = rerate(ex.invoice, ctx.contracts, ctx.shipments, ctx.diesel, history, ref=p.name)
        out.append(Processed(p.name, ex, res, secs + time.perf_counter() - t0))
    return out


def apply_confidence(procs: list[Processed], model: ConfidenceModel) -> None:
    model.apply([p.ex for p in procs])
    for p in procs:
        # An absent accessorials field means "no accessorials billed" and is normal.
        if not p.ex.present["accessorials"]:
            p.ex.confidence["accessorials"] = min(p.ex.confidence.get("total", 0.0),
                                                  p.ex.confidence.get("linehaul", 0.0))
        p.inv_conf = invoice_confidence(p.ex)


def route(procs: list[Processed], threshold: float) -> None:
    for p in procs:
        p.decision = decide(p.inv_conf, p.res.auditable, p.res.codes, p.res.overcharge, threshold,
                            p.ex.invoice.invoice_number is not None)


def save_model(model: ConfidenceModel, threshold: float, path: Path = config.ARTIFACTS_DIR) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with open(path / "confidence.pkl", "wb") as f:
        pickle.dump(model, f)
    (path / "routing.json").write_text(json.dumps({"threshold": threshold}, indent=2))


def load_model(path: Path = config.ARTIFACTS_DIR) -> tuple[ConfidenceModel, float]:
    with open(path / "confidence.pkl", "rb") as f:
        model = pickle.load(f)
    return model, json.loads((path / "routing.json").read_text())["threshold"]


def write_outputs(procs: list[Processed], ctx: Context, out_dir: Path, log: Optional[AuditLog],
                  inv_dir: Path) -> None:
    """Findings CSV/JSON, dispute drafts and audit events for a processed batch."""
    import csv

    out_dir.mkdir(parents=True, exist_ok=True)
    disp_dir = out_dir / "disputes"
    disp_dir.mkdir(exist_ok=True)
    with open(out_dir / "findings.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "invoice_number", "carrier_id", "shipment_id", "decision", "confidence",
                    "code", "billed", "expected", "overcharge", "explanation"])
        for p in procs:
            for fd in p.res.findings:
                w.writerow([p.file, p.ex.invoice.invoice_number, p.ex.invoice.carrier_id,
                            p.ex.invoice.shipment_id, p.decision, f"{p.inv_conf:.3f}", fd.code,
                            fd.billed, fd.expected, fd.overcharge, fd.message])
    with open(out_dir / "invoices.jsonl", "w", encoding="utf-8") as f:
        for p in procs:
            r = p.row()
            r["fields"] = {k: (str(v) if v is not None else None)
                           for k, v in p.ex.invoice.model_dump().items() if k != "accessorials"}
            r["fields"]["accessorials"] = {k: str(v) for k, v in p.ex.invoice.accessorials.items()}
            r["confidence"] = {k: round(v, 4) for k, v in p.ex.confidence.items()}
            r["sources"] = p.ex.sources
            r["finding_details"] = [fd.to_dict() for fd in p.res.findings]
            f.write(json.dumps(r) + "\n")
    for p in procs:
        if p.decision in ("dispute", "review") and p.res.overcharge > 0:
            c = ctx.contracts.get(p.ex.invoice.carrier_id or "")
            (disp_dir / f"{Path(p.file).stem}_dispute.txt").write_text(
                dispute_letter(p.ex.invoice, p.res, c, p.file), encoding="utf-8")
    if log is not None:
        for p in procs:
            sha = file_sha256(inv_dir / p.file)
            log.record(p.file, "extracted", {"sha256": sha, "layout": p.ex.layout, "scan": p.ex.is_scan,
                                             "sources": p.ex.sources,
                                             "confidence": {k: round(v, 4) for k, v in p.ex.confidence.items()}})
            log.record(p.file, "rerated", {"expected_total": p.res.expected_total, "billed_total": p.res.billed_total,
                                           "overcharge": p.res.overcharge,
                                           "findings": [fd.to_dict() for fd in p.res.findings]})
            log.record(p.file, "routed", {"decision": p.decision, "invoice_confidence": round(p.inv_conf, 4)})


def run_directory(inv_dir: Path, out_dir: Path, data_dir: Path = config.DATA_DIR,
                  model_dir: Path = config.ARTIFACTS_DIR, log_path: Optional[Path] = None) -> list[Processed]:
    ctx = Context.load(data_dir)
    model, threshold = load_model(model_dir)
    files = sorted(Path(inv_dir).glob("*.pdf"))
    procs = rerate_all(files, extract_files(files, ctx), ctx)
    apply_confidence(procs, model)
    route(procs, threshold)
    log = AuditLog(log_path or out_dir / "audit_log.sqlite")
    write_outputs(procs, ctx, out_dir, log, Path(inv_dir))
    log.close()
    return procs


__all__ = ["Context", "Processed", "extract_files", "rerate_all", "apply_confidence", "route",
           "run_directory", "save_model", "load_model", "SCORED_FIELDS", "Decimal"]
