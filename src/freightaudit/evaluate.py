"""Full evaluation. Run: python -m freightaudit.evaluate   (or `freightaudit evaluate`)

Split: invoices in date order; the first 250 are development (confidence model fitting,
threshold choice), the last 150 are the held-out test set, scored once.

Writes reports/metrics.json, reports/threshold_sweep_*.csv, reports/figures/*.png,
reports/findings_report.md, reports/disputes/*.txt, artifacts/confidence.pkl,
artifacts/routing.json and artifacts/audit_log.sqlite.
"""
from __future__ import annotations

import csv
import json
import shutil
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np

from . import config
from .auditlog import AuditLog
from .confidence import ConfidenceModel, expected_calibration_error, field_matrix
from .models import SCORED_FIELDS, ExtractedInvoice
from .pipeline import Context, Processed, apply_confidence, extract_files, rerate_all, route, save_model, write_outputs
from .rating import FINDING_TO_ERROR, History, rerate
from .routing import DISPUTE_SIGNOFF_LIMIT, WRONG_DISPUTE_COST, choose_threshold, evaluate_policy, sweep

ERROR_TYPES = ["wrong_weight_break", "outdated_fuel", "unapproved_accessorial", "math_error",
               "duplicate", "nonexistent_shipment"]


def load_truth() -> list[dict]:
    return [json.loads(l) for l in open(config.TRUTH_PATH, encoding="utf-8")]


def field_correct(ex_inv: ExtractedInvoice, truth: ExtractedInvoice, f: str) -> bool:
    return getattr(ex_inv, f) == getattr(truth, f)


def extraction_metrics(procs, truths, idx) -> dict:
    per = {}
    for f in SCORED_FIELDS:
        n = ext = cor = 0
        for i in idx:
            p, t = procs[i], truths[i]
            tv = getattr(t, f)
            has_truth = tv is not None and tv != {} if f != "accessorials" else True
            present = p.ex.present[f] if f != "accessorials" else True
            ok = field_correct(p.ex.invoice, t, f)
            n += has_truth
            ext += present
            cor += present and ok
        per[f] = {"n": n, "extracted": ext, "correct": cor,
                  "precision": round(cor / ext, 4) if ext else None,
                  "recall": round(cor / n, 4) if n else None}
    tot_ext = sum(v["extracted"] for v in per.values())
    tot_cor = sum(v["correct"] for v in per.values())
    tot_n = sum(v["n"] for v in per.values())
    return {"fields": per, "micro_precision": round(tot_cor / tot_ext, 4),
            "micro_recall": round(tot_cor / tot_n, 4), "invoices": len(idx),
            "all_fields_correct": round(np.mean([all(field_correct(procs[i].ex.invoice, truths[i], f)
                                                     for f in SCORED_FIELDS) for i in idx]), 4)}


def audit_metrics(results, gts, idx) -> dict:
    out = {}
    for et in ERROR_TYPES:
        tp = fp = fn = 0
        for i in idx:
            planted = any(e["type"] == et for e in gts[i]["errors"])
            flagged = any(FINDING_TO_ERROR.get(c) == et for c in results[i].codes)
            tp += planted and flagged
            fp += flagged and not planted
            fn += planted and not flagged
        out[et] = {"planted": tp + fn, "flagged": tp + fp, "caught": tp,
                   "recall": round(tp / (tp + fn), 4) if tp + fn else None,
                   "precision": round(tp / (tp + fp), 4) if tp + fp else None}
    clean = [i for i in idx if not gts[i]["errors"]]
    false_alarm = sum(1 for i in clean if results[i].findings)
    out["clean_invoices"] = {"n": len(clean), "with_any_finding": false_alarm,
                             "false_alarm_rate": round(false_alarm / len(clean), 4) if clean else None}
    planted = sum(float(gts[i]["planted_overcharge"]) for i in idx)
    found = sum(min(float(results[i].overcharge), float(gts[i]["planted_overcharge"]))
                for i in idx if results[i].overcharge > 0)
    claimed = sum(float(results[i].overcharge) for i in idx if results[i].overcharge > 0)
    out["dollars"] = {"planted": round(planted, 2), "identified_correctly": round(found, 2),
                      "identified_total": round(claimed, 2),
                      "share_identified": round(found / planted, 4) if planted else None}
    return out


def policy_rows(procs, gts, idx):
    return [{"inv_conf": procs[i].inv_conf, "auditable": procs[i].res.auditable,
             "codes": sorted(procs[i].res.codes), "overcharge": str(procs[i].res.overcharge),
             "planted": gts[i]["planted_overcharge"],
             "letter_ready": procs[i].ex.invoice.invoice_number is not None} for i in idx]


def main() -> None:
    t_start = time.time()
    ctx = Context.load()
    gts = load_truth()
    truths = [ExtractedInvoice.model_validate(g["truth"]) for g in gts]
    files = [config.INVOICE_DIR / g["file"] for g in gts]
    dev = [i for i, g in enumerate(gts) if g["split"] == "dev"]
    test = [i for i, g in enumerate(gts) if g["split"] == "test"]

    t0 = time.perf_counter()
    exs = extract_files(files, ctx)
    procs: list[Processed] = rerate_all(files, exs, ctx)
    secs_per_invoice = (time.perf_counter() - t0) / len(files)

    # ---- confidence model: fit on dev fields only
    X, keys = field_matrix([procs[i].ex for i in dev])
    y = np.array([float(field_correct(procs[dev[k]].ex.invoice, truths[dev[k]], f)) for k, f in keys])
    groups = np.array([k for k, _ in keys])
    model = ConfidenceModel().fit(X, y, groups)
    apply_confidence(procs, model)

    Xt, kt = field_matrix([procs[i].ex for i in test])
    conf_t = model.predict(Xt)
    y_t = np.array([float(field_correct(procs[test[k]].ex.invoice, truths[test[k]], f)) for k, f in kt])
    ece_test = expected_calibration_error(conf_t, y_t)
    raw_t = model.lr.predict_proba(Xt)[:, 1]
    ece_test_uncal = expected_calibration_error(raw_t, y_t)
    hi = conf_t >= 0.9
    band = (conf_t >= 0.5) & (conf_t < 0.9)

    # ---- routing: choose threshold on dev, score on test once
    rows_dev, rows_test = policy_rows(procs, gts, dev), policy_rows(procs, gts, test)
    sw_dev, sw_test = sweep(rows_dev), sweep(rows_test)
    thr = choose_threshold(sw_dev)
    route(procs, thr)
    test_outcome = evaluate_policy(rows_test, thr).as_dict()
    review_all = {"reviewed": len(test), "review_minutes": len(test) * config.REVIEW_MINUTES,
                  "missed": 0.0, "review_cost": round(len(test) * config.REVIEW_MINUTES / 60 * config.LOADED_RATE_PER_HOUR, 2)}
    review_all["total_cost"] = review_all["review_cost"]
    flagged_only = evaluate_policy(rows_test, 0.0)  # trust every extraction; review only big/whole-invoice cases
    planted_test = sum(float(gts[i]["planted_overcharge"]) for i in test)

    # ---- audit quality on test: end-to-end, and with perfect extraction (code consistency check)
    e2e = audit_metrics([p.res for p in procs], gts, test)
    hist = History()
    oracle = [rerate(t, ctx.contracts, ctx.shipments, ctx.diesel, hist, ref=g["file"])
              for t, g in zip(truths, gts)]
    oracle_m = audit_metrics(oracle, gts, test)

    # ---- extraction metrics on test, by group
    ext = {"all": extraction_metrics(procs, truths, test)}
    for name, sel in {"known_layouts_clean": lambda g: g["layout"] != "F" and not g["scanned"],
                      "known_layouts_scanned": lambda g: g["layout"] != "F" and g["scanned"],
                      "unseen_layout_F": lambda g: g["layout"] == "F"}.items():
        ext[name] = extraction_metrics(procs, truths, [i for i in test if sel(gts[i])])

    # ---- before / after per 100 invoices (Illustrative)
    n = len(test)
    per100 = 100 / n
    rate = config.LOADED_RATE_PER_HOUR
    before = {"minutes_per_invoice": config.MANUAL_KEY_MINUTES, "overcharge_missed_per_100": round(planted_test * per100, 2),
              "labour_cost_per_100": round(100 * config.MANUAL_KEY_MINUTES / 60 * rate, 2)}
    after = {"minutes_per_invoice": round(test_outcome["review_minutes"] / n, 2),
             "overcharge_missed_per_100": round(test_outcome["missed"] * per100, 2),
             "overcharge_recovered_per_100": round(test_outcome["caught"] * per100, 2),
             "wrongful_disputes_per_100": round(test_outcome["wrongful_disputes"] * per100, 2),
             "labour_cost_per_100": round(test_outcome["review_cost"] * per100, 2),
             "compute_seconds_per_invoice": round(secs_per_invoice, 3),
             "llm_api_cost_per_invoice": 0.0}

    metrics = {
        "data": {"invoices": len(gts), "dev": len(dev), "test": len(test),
                 "test_scanned": sum(gts[i]["scanned"] for i in test),
                 "test_unseen_layout": sum(gts[i]["layout"] == "F" for i in test),
                 "planted_errors_test": dict(Counter(e["type"] for i in test for e in gts[i]["errors"])),
                 "test_invoices_with_errors": sum(bool(gts[i]["errors"]) for i in test)},
        "extraction_test": ext,
        "calibration": {"fields_scored_test": int(len(y_t)), "ece_test": round(ece_test, 4),
                        "ece_test_before_isotonic": round(ece_test_uncal, 4),
                        "fields_scored_dev": int(len(y)),
                        "conf_ge_0.9": {"n": int(hi.sum()), "accuracy": round(float(y_t[hi].mean()), 4) if hi.any() else None,
                                        "mean_conf": round(float(conf_t[hi].mean()), 4) if hi.any() else None},
                        "conf_0.5_to_0.9": {"n": int(band.sum()),
                                            "accuracy": round(float(y_t[band].mean()), 4) if band.any() else None,
                                            "mean_conf": round(float(conf_t[band].mean()), 4) if band.any() else None},
                        "field_accuracy_test": round(float(y_t.mean()), 4)},
        "audit_test_end_to_end": e2e,
        "audit_test_perfect_extraction": oracle_m,
        "routing": {"threshold": thr, "chosen_on": "dev", "dispute_signoff_limit": str(DISPUTE_SIGNOFF_LIMIT),
                    "wrong_dispute_cost": WRONG_DISPUTE_COST, "review_minutes": config.REVIEW_MINUTES,
                    "loaded_rate": rate, "test": test_outcome,
                    "test_review_everything": review_all,
                    "test_trust_every_extraction": flagged_only.as_dict(),
                    "test_pay_as_billed": {"missed": round(planted_test, 2), "total_cost": round(planted_test, 2)}},
        "before_after_illustrative": {"before": before, "after": after},
        "runtime_seconds_total": round(time.time() - t_start, 1),
    }
    config.REPORTS_DIR.mkdir(exist_ok=True)
    (config.REPORTS_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2))
    for name, sw in (("dev", sw_dev), ("test", sw_test)):
        with open(config.REPORTS_DIR / f"threshold_sweep_{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(sw[0].keys()))
            w.writeheader()
            w.writerows(sw)

    save_model(model, thr)
    from . import plots
    plots.calibration(conf_t, y_t, raw_t, config.FIGURES_DIR / "calibration.png", ece_test, len(y_t))
    plots.threshold_cost(sw_dev, sw_test, thr, config.FIGURES_DIR / "threshold_cost.png", len(dev), len(test))
    plots.audit_recall(e2e, config.FIGURES_DIR / "audit_recall.png", len(test))
    # One clean-text test invoice with an accessorial finding, shown beside its explanation.
    ex_i = next(i for i in test if not gts[i]["scanned"] and gts[i]["layout"] == "A"
                and any(c.startswith("ACCESSORIAL") for c in procs[i].res.codes))
    pe = procs[ex_i]
    plots.discrepancy_example(
        files[ex_i], f"{pe.file}: billed ${pe.res.billed_total:,.2f}, contract ${pe.res.expected_total:,.2f}",
        [f.message for f in pe.res.findings],
        f"Decision: {pe.decision} (lowest money-field confidence {pe.inv_conf:.2f}). "
        "Synthetic invoice; company and data are illustrative.",
        config.FIGURES_DIR / "discrepancy_example.png")

    # ---- batch outputs for the test period: findings, disputes, audit log
    if config.DISPUTES_DIR.exists():
        shutil.rmtree(config.DISPUTES_DIR)
    if config.AUDIT_DB.exists():
        config.AUDIT_DB.unlink()
    log = AuditLog(config.AUDIT_DB)
    test_procs = [procs[i] for i in test]
    write_outputs(test_procs, ctx, config.REPORTS_DIR / "test_batch", log, config.INVOICE_DIR)
    log.close()
    from .report import findings_report
    findings_report(test_procs, ctx, metrics, config.REPORTS_DIR / "findings_report.md")
    print(json.dumps({k: metrics[k] for k in ("calibration", "routing")}, indent=2))
    print("extraction test micro P/R:", ext["all"]["micro_precision"], ext["all"]["micro_recall"])
    print("audit e2e:", json.dumps(e2e, indent=1))


if __name__ == "__main__":
    main()
