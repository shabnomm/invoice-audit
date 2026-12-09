"""End to end on a freshly generated world: extract, calibrate, re-rate, route, outputs, review UI."""
import json
from decimal import Decimal as D

import numpy as np
import pytest

from freightaudit.auditlog import AuditLog
from freightaudit.confidence import ConfidenceModel, field_matrix
from freightaudit.generator import generate
from freightaudit.models import ExtractedInvoice
from freightaudit.pipeline import (Context, apply_confidence, extract_files, rerate_all, route, run_directory,
                                   save_model)


@pytest.fixture(scope="module")
def batch(tmp_path_factory):
    d = tmp_path_factory.mktemp("e2e")
    rows = generate(out_dir=d, render_pdfs=True)
    ctx = Context.load(d)
    files = [d / "invoices" / r["file"] for r in rows]
    procs = rerate_all(files, extract_files(files, ctx), ctx)
    truths = [ExtractedInvoice.model_validate(r["truth"]) for r in rows]
    dev = range(250)
    X, keys = field_matrix([procs[i].ex for i in dev])
    y = np.array([float(getattr(procs[i].ex.invoice, f) == getattr(truths[i], f)) for i, f in keys])
    model = ConfidenceModel().fit(X, y, np.array([i for i, _ in keys]))
    apply_confidence(procs, model)
    route(procs, 0.9)
    save_model(model, 0.9, d / "artifacts")
    return d, rows, procs


def test_every_planted_overcharge_is_found_or_routed(batch):
    _, rows, procs = batch
    for r, p in zip(rows, procs):
        if D(r["planted_overcharge"]) > 0:
            assert p.decision in ("review", "dispute"), (r["file"], p.decision, p.res.codes)


def test_confidence_is_a_probability(batch):
    _, _, procs = batch
    vals = [c for p in procs for c in p.ex.confidence.values()]
    assert min(vals) >= 0 and max(vals) <= 1
    assert all(0 <= p.inv_conf <= 1 for p in procs)


def test_run_directory_writes_outputs_and_log(batch, tmp_path):
    d, rows, _ = batch
    sub = tmp_path / "in"
    sub.mkdir()
    for r in rows[250:280]:
        (sub / r["file"]).write_bytes((d / "invoices" / r["file"]).read_bytes())
    out = tmp_path / "out"
    procs = run_directory(sub, out, data_dir=d, model_dir=d / "artifacts")
    assert len(procs) == 30
    lines = [json.loads(l) for l in open(out / "invoices.jsonl")]
    assert len(lines) == 30 and {"fields", "confidence", "finding_details", "decision"} <= set(lines[0])
    assert (out / "findings.csv").exists()
    log = AuditLog(out / "audit_log.sqlite")
    assert log.verify() and len(log.events()) == 90
    log.close()


def test_review_app_renders(batch, tmp_path, monkeypatch):
    pytest.importorskip("streamlit")
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    d, rows, _ = batch
    out = tmp_path / "out"
    sub = tmp_path / "in"
    sub.mkdir()
    for r in rows[250:270]:
        (sub / r["file"]).write_bytes((d / "invoices" / r["file"]).read_bytes())
    run_directory(sub, out, data_dir=d, model_dir=d / "artifacts")
    monkeypatch.setenv("FREIGHTAUDIT_BATCH", str(out))
    monkeypatch.setenv("FREIGHTAUDIT_INVOICES", str(sub))
    monkeypatch.setenv("FREIGHTAUDIT_AUDIT_DB", str(out / "audit_log.sqlite"))
    monkeypatch.setenv("FREIGHTAUDIT_DATA", str(d))
    app = Path(__file__).parents[1] / "src" / "freightaudit" / "review_app.py"
    at = AppTest.from_file(str(app), default_timeout=60).run()
    assert not at.exception
    assert at.title[0].value == "Freight invoice review queue"
    at.radio[0].set_value("All").run()
    assert not at.exception
