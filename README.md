# Freight invoice audit engine

> **Built by Civion to demonstrate our approach. Company and data are illustrative.**
> The company, Northlane Logistics, is fictional. Its carriers, contracts, shipments, diesel
> prices and all 400 invoices are synthetic, made by the generator committed in this repo
> (`src/freightaudit/generator.py`). No real client, carrier or person appears anywhere.

An engine that reads carrier invoices, re-rates each one against the carrier's contract,
explains every difference in one plain sentence, and sends a person only the invoices that
are uncertain or costly. The money math is plain, unit-tested Python. No LLM is used, and
none is needed to run it.

![Architecture](docs/architecture.png)

## 1. The failure

Northlane pays carrier invoices without checking them against the contracted rates. A clerk
keys the total into a spreadsheet and pays it. Nothing checks the weight break, the fuel
surcharge, the accessorial charges, whether the shipment exists, or whether it was already
billed. Overcharges are found only by chance.

## 2. The measurement

To measure what "only by chance" costs, we built a test bench where the right answer is
known: 6 carrier contracts, 397 shipment records and **400 invoices in 6 layouts**, 65 of them
scans with an imperfect OCR text layer. Errors were planted at known rates, so every miss
and every false alarm can be counted.

| Planted error (held-out test set, 150 invoices) | Invoices | Overcharge planted |
|---|---:|---:|
| Duplicate billing (same shipment billed again) | 9 | $8,894.23 |
| Invoice for a shipment Northlane has no record of | 3 | $3,372.36 |
| Linehaul rated at the wrong weight break | 9 | $1,467.52 |
| Unapproved accessorial (not in contract, free on the lane, not requested, or above price) | 13 | $990.00 |
| Fuel surcharge from an earlier, higher-priced week | 12 | $151.29 |
| Total larger than the sum of its lines | 4 | $121.25 |
| **All (46 of 150 invoices carry at least one error)** | **46** | **$14,996.65** |

Today's process checks none of these, so by construction it pays all $14,996.65.
The planted error rate (31% of invoices) was chosen to give enough cases to score, not to
match any real carrier base. **Read the dollar totals as the size of the test, not as a
forecast.** The detection rates per error type are the part that transfers.

Whole-invoice errors (duplicates and unknown shipments) are 82% of the planted dollars.
That matches what freight auditors usually say: the costliest mistakes are not the
pennies in the rate, but paying for the same load twice.

## 3. The root cause

The overcharges are not hard to see. They are invisible because **the information needed
to check an invoice lives in three places that nobody joins**: the invoice (PDF, a
different layout per carrier), the contract (rate tables by lane and weight break, a fuel
table by week, an accessorial list with prices and lane exceptions, amendments that change
rates mid-year) and the shipment record (what was actually tendered, at what weight, with
which services). The clerk sees only the first. Re-rating by hand needs all three and
takes longer than keying, so it does not happen.

So the fix has two parts, and they need different kinds of engineering:

1. **Reading the invoice reliably** across layouts and scans, and knowing *when* the read
   is not reliable. This is where uncertainty lives, so it gets calibrated confidence.
2. **Re-rating it against the contract and the shipment record.** This has no uncertainty:
   it is arithmetic on known tables, so it is deterministic code with 100% unit test
   coverage, and no model goes near it.

## 4. The solution

```
PDF -> two extraction passes -> merge, validate, calibrated confidence per field
    -> re-rate against contract + shipment record -> findings, one sentence each
    -> route: approve / auto-dispute / human review -> dispute draft, audit log
```

* **Two independent extraction passes.** A *template pass* (one strict template per known
  carrier layout) and a *generic pass* (label synonyms, Northlane's own `NL-######`
  reference format, known zips, OCR character repair inside numbers). Where they agree a
  field is very likely right. Layout F has **no template on purpose**: it stands for a
  carrier onboarded after the extractor was built, and its labels were kept out of the
  generic pass.
* **Calibrated confidence.** Agreement between the passes, OCR repairs, whether the page is
  a scan, any amount line the pass could not name, and validators (lines sum to the total;
  the fuel percentage is one the contract table can produce; the shipment exists for this
  carrier; weight, ship date and lane match the shipment record) feed a logistic
  regression. Isotonic regression fitted on out-of-fold scores turns its score into a
  probability.
* **Deterministic re-rating** ([rating.py](src/freightaudit/rating.py)): rate per cwt by
  lane and weight break, amendments by effective date, deficit rating, lane minimums, fuel
  by the diesel price of the ship week, accessorial rules, duplicate and shipment checks.
  It rates on Northlane's shipment record, not the carrier's numbers.
* **Explanations a clerk can act on**, for example:
  *"Linehaul billed $637.85; contract for 671 lb on IND-DAL on 14 May 2026 is $78.91/cwt
  at the 500 lb break = $529.49. The billed amount matches the under-500 lb (no break) rate."*
* **Cost-based routing** ([routing.py](src/freightaudit/routing.py)). Approve when there are
  no findings and every money field is confident; auto-dispute confident findings up to a
  $250 sign-off limit; send a person anything uncertain, anything not auditable, every
  whole-invoice rejection, every dispute above the limit and every dispute whose carrier
  invoice number could not be read. The confidence threshold is chosen on development
  invoices by minimising total cost, then scored once on test.
* **Review queue** (Streamlit) with the invoice page beside its fields, confidences,
  findings and an editable dispute draft. **Dispute letters** for every overcharge.
  **Hash-chained audit log** in SQLite: editing or deleting any event breaks
  `freightaudit verify-log`.

![A finding explained beside the invoice](reports/figures/discrepancy_example.png)

## 5. Results

Split by invoice date: the first 250 invoices are development (fit the confidence model,
choose the threshold); **the last 150 are the held-out test set, scored once**. All numbers
below come from `reports/metrics.json`, written by `freightaudit evaluate`.

### Extraction (test, 150 invoices, 12 fields each)

| Invoices | n | Field precision | Field recall | Invoices with every field right |
|---|---:|---:|---:|---:|
| Known layouts, clean text | 106 | 100.0% | 100.0% | 100.0% |
| Known layouts, scanned | 23 | 95.1% | 91.7% | 34.8% |
| Unseen layout F (no template) | 21 | 98.1% | 81.4% | 0.0% |
| **All** | **150** | **99.0%** | **96.1%** | **76.0%** |

The weak spots are where you would expect. Scans lose the invoice number most often
(69.6% right) and the fuel line (82.6% recall). On layout F the generic pass never finds the
invoice number ("Bill No.") or the pickup date ("Pick-up"), and misses inside delivery when
the carrier calls it "Threshold service" (2 of 21 invoices). It still reads every
linehaul, total, shipment id and carrier correctly, which is what the money depends on.

### Calibration (test, 1,660 extracted fields)

![Calibration](reports/figures/calibration.png)

| | Fields | Mean confidence | Share actually right |
|---|---:|---:|---:|
| Confidence ≥ 0.9 | 1,604 | 99.86% | 99.81% |
| Confidence 0.5 to 0.9 | 46 | 78.6% | 82.6% |
| Expected calibration error | 1,660 | | **0.004** (0.004 before isotonic) |

The confidences mean what they say, but the test is lopsided: 97% of fields sit above 0.9,
so the low bins hold few fields and their points on the diagram are noisy. The logistic
score was already close to calibrated; isotonic changed little.

### Audit (test, end to end from the PDFs)

![Recall by error type](reports/figures/audit_recall.png)

| Error type | Planted | Flagged | Caught | Recall | Precision |
|---|---:|---:|---:|---:|---:|
| Wrong weight break | 9 | 9 | 9 | 100% | 100% |
| Outdated fuel rate | 12 | 16 | 12 | 100% | 75% |
| Unapproved accessorial | 13 | 13 | 13 | 100% | 100% |
| Math error | 4 | 12 | 4 | 100% | 33% |
| Duplicate billing | 9 | 9 | 9 | 100% | 100% |
| Unknown shipment | 3 | 4 | 3 | 100% | 75% |

* Every planted error was flagged, and the engine identified **$14,996.65 of $14,996.65**
  planted overcharges. Do not read 100% recall as "it would catch everything in real life":
  the generator and the engine implement the same contract rules, so this measures that the
  pipeline holds up through extraction, not that the rules cover a real carrier's billing.
  With perfect extraction the engine scores 100% on every type and 0 false alarms; that
  run is a consistency check of the code, reported in `metrics.json` for completeness.
* **False alarms come from reading, not from the rules.** 7 of 104 clean test invoices got
  a finding, all from scan misreads or the unseen layout. They show up as low precision for
  math and fuel. The engine over-claimed $1,381.28 on top of the real overcharges, all on
  those misread invoices. None of that was disputed automatically: every one went to a
  person (below).

### Routing: the cost of each threshold (the centrepiece)

![Threshold cost](reports/figures/threshold_cost.png)

Cost model, all inputs **assumed** in [config.py](src/freightaudit/config.py) and
[routing.py](src/freightaudit/routing.py): a review takes 6 minutes at $30/hour ($3.00);
a wrongful dispute costs $50 in friction; an overcharge paid uncaught costs its amount; a
reviewed invoice ends correct.
`cost = reviews x $3.00 + overcharges missed + $50 x wrongful disputes` (Illustrative).

| Policy (test, n = 150) | Reviewed | Auto-disputed | Approved | Overcharge missed | Wrongful disputes | Cost (Illustrative) |
|---|---:|---:|---:|---:|---:|---:|
| Today: pay as billed | 0 | 0 | 150 | $14,996.65 | 0 | $14,996.65 |
| Review every invoice | 150 | 0 | 0 | $0 | 0 | $450.00 |
| **Engine, threshold 0.05 (chosen on dev)** | **25** | **28** | **97** | **$0** | **0** | **$75.00** |
| Engine, threshold 0.99 | 39 | 21 | 90 | $0 | 0 | $117.00 |

**Read this honestly.** On development the threshold earned its place: without it (0.0)
one confident-looking misread became a wrongful dispute; at 0.05 it went to a person, and
total cost fell from $185 to $141 per 250 invoices. **On test the threshold made no
difference** anywhere from 0.0 to 0.70: every uncertain invoice was already sent to a person
by a hard rule (a dispute of $0 or less, a whole-invoice rejection, a dispute over $250, or
a missing invoice number). Above that the threshold only adds reviews of correct
invoices (26 at 0.75, 39 at 0.99). The calibrated
confidence is a second line of defence, and on this data the first line held.

One case shows why the second line matters. On INV-0352 (layout F, clean text) the generic
pass missed the "Threshold service" charge, so the lines no longer summed to the total, and
the engine claimed a $115.00 overcharge that does not exist with confidence 0.97. It went
to a person only because the invoice number was also unreadable. On a real carrier base, a
layout with unfamiliar charge names is exactly where confidence alone will be too high, so
a new carrier's first invoices should all be reviewed (see the runbook).

### Before and after, per 100 invoices (Illustrative)

| | Before (today) | After (engine) |
|---|---:|---:|
| Person-minutes per invoice | 4.0 (**assumed**, not yet timed) | 1.0 (25 reviews x 6 min / 150) |
| Labour cost per 100 invoices at $30/hour | $200 | $50 |
| Overcharge paid uncaught per 100 | $9,998 | $0 |
| Overcharge recovered per 100 (100% credit assumed) | $0 | $9,998 |
| Running cost per invoice | n/a | 0.02 s on a laptop CPU, $0 API |

The before-minutes are an assumption until someone times it. `freightaudit timing-kit`
picks 20 test invoices for a person to key by hand with a stopwatch, and
`freightaudit timing-report` turns the filled sheet into measured minutes and the share of
overcharges caught unaided (`reports/timing_measured.json`). The dollar rows scale with the
planted error rate, which is set for testing (section 2), so they overstate what a real
invoice base would show.

## 6. Run it

```bash
python -m venv .venv && .venv/Scripts/activate     # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev,review]"
freightaudit generate        # contracts, shipments, diesel, 400 invoice PDFs (about 10 s)
freightaudit evaluate        # fit confidence on dev, score test, write reports/ (about 25 s)
pytest -q                    # 68 tests (about 45 s)

freightaudit audit-one data/invoices/INV-0300.pdf      # explain one invoice
freightaudit run data/invoices --out audit_out         # audit a folder: findings, disputes, log
freightaudit review                                    # the review queue in the browser
freightaudit verify-log                                # check the audit log hash chain
```

Generation is seeded, so every run produces the same invoices and the same numbers.

## 7. Repository

```
src/freightaudit/  northlane.py (world) · generator.py · render.py (6 layouts, scans)
                   extract.py (two passes) · confidence.py · rating.py (re-rating engine)
                   routing.py · pipeline.py · dispute.py · auditlog.py · evaluate.py
                   review_app.py (Streamlit) · report.py · plots.py · timing.py · cli.py
tests/             re-rating rules by hand-worked numbers (100% line coverage of rating.py),
                   extraction per layout, generator/engine consistency, routing accounting,
                   audit log tampering, end to end, review app
data/              contracts/*.json, tms_shipments.csv, diesel_weekly.csv, ground_truth.jsonl
                   (invoices/ is regenerated by `freightaudit generate`)
reports/           metrics.json, threshold sweeps, figures, findings_report.md, test_batch/
docs/              the six Documentation Standard parts, METHOD_CARD.md, architecture
```

| Documentation Standard part | File |
|---|---|
| 1. Business Requirements (freight audit in plain words) | [docs/01-business-requirements.md](docs/01-business-requirements.md) |
| 2. System Architecture | [docs/02-system-architecture.md](docs/02-system-architecture.md) |
| 3. API and Data | [docs/03-api-and-data.md](docs/03-api-and-data.md) |
| 4. Testing and Validation | [docs/04-testing-and-validation.md](docs/04-testing-and-validation.md) |
| 5. Operations Runbook | [docs/05-operations-runbook.md](docs/05-operations-runbook.md) |
| 6. Handover | [docs/06-handover.md](docs/06-handover.md) |
| Method card | [docs/METHOD_CARD.md](docs/METHOD_CARD.md) |
| Case study | [CASE_STUDY.md](CASE_STUDY.md) |
| Findings report (test batch) | [reports/findings_report.md](reports/findings_report.md) |
| Website card copy and screenshots | [docs/WEBSITE_CARD.md](docs/WEBSITE_CARD.md) |

## What is not here (yet)

* **A public-data robustness test.** The spec calls for 100 invoices from the FATURA
  dataset (CC BY 4.0) on unseen layouts. FATURA is images, and this build has no OCR engine
  (it reads PDF text layers only). Adding Tesseract or a vision model as a third extraction
  pass is the next step; until then layout F is the only unseen-layout test.
* **An LLM pass.** Optional by design. It would slot in as a third pass whose agreement
  feeds the same confidence model; it never touches the money math.
* Paying invoices, ERP integration, email ingestion and handwritten documents are out of
  scope.

Code licence: MIT.

---
*Built by Civion to demonstrate our approach. Company and data are illustrative.*
