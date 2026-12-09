# 4. Testing and validation

> Built by Civion to demonstrate our approach. Company and data are illustrative.

## Automated tests (68, `pytest -q`, about 45 seconds)

| File | What it proves |
|---|---|
| `tests/test_rating.py` (35) | Every re-rating rule against numbers worked out by hand on a small contract written in the test: weight breaks, deficit rating, minimum charge, amendment dates, fuel table edges, each accessorial rule, math, duplicates by shipment and by invoice number, unknown shipment, shipment of another carrier, missing fields, no contract rate, weight mismatch, rounding tolerance. **100% line coverage of `rating.py`.** |
| `tests/test_extract_and_pipeline.py` (29) | Money and date parsing, OCR repair, each of the 6 layouts extracted exactly from clean text (layout F: the fields the generic pass is expected to get), a scan has an image and a text layer, the generator's planted overcharge equals the engine's result on every one of 400 invoices, routing rules, cost accounting, audit log tampering detection, dispute letter, stopwatch kit |
| `tests/test_end_to_end.py` (4) | Generate 400 PDFs, extract, calibrate, route: every planted overcharge is disputed or reviewed; confidences are probabilities; `run_directory` writes all outputs and 3 events per invoice with an intact chain; the Streamlit review app renders and filters without error |

Coverage: `pytest --cov=freightaudit.rating` reports 100%. CI runs the suite on every push
(`.github/workflows/tests.yml`).

One real bug was found by these tests while building: the duplicate check treated an empty
reference string as "not seen before", so `audit-one` and any caller that did not pass a
reference would have missed duplicates. Fixed in `History.check`.

## Evaluation protocol

* **Data.** 400 invoices, ordered by invoice date. Development: first 250. **Test: last 150,
  scored once** after every design choice was fixed.
* **Ground truth.** The generator writes what each invoice says (`truth`) and what is wrong
  with it (`errors`, with dollar amounts) to `data/ground_truth.jsonl`.
* **Extraction.** Per-field precision (right / extracted) and recall (right / present in
  truth). Accessorials count as one field, right only if every code and amount is right.
* **Calibration.** Expected calibration error over 10 bins, reliability diagram.
* **Audit.** Per planted type: recall (planted invoices with a finding of that type) and
  precision (flagged invoices that really had that type). Dollars identified are capped at
  the planted amount per invoice, so over-claims do not count as recovered.
* **Routing.** Every threshold from 0 to 1 scored on dev with the cost model; the cheapest
  is fixed and applied to test.

## Results (test, n = 150)

| Measure | Result |
|---|---|
| Field precision / recall, all | 99.0% / 96.1% |
| Known layouts, clean (106) / scanned (23) / unseen layout F (21) | 100/100% · 95.1/91.7% · 98.1/81.4% |
| ECE, 1,660 fields | 0.004 |
| Fields with confidence ≥ 0.9: share right | 99.81% (mean confidence 99.86%, n = 1,604) |
| Recall per error type | 100% for all six |
| Precision per error type | 100% weight break, accessorial, duplicate; 75% fuel, unknown shipment; 33% math |
| Clean invoices with a false finding | 7 of 104 |
| Dollars identified / planted | $14,996.65 / $14,996.65 (plus $1,381.28 over-claimed on misread invoices, all reviewed) |
| Routed to a person / auto-disputed / approved | 25 / 28 / 97 |
| Wrongful auto-disputes | 0 (1 on dev at threshold 0, prevented by the chosen threshold) |

## What these results do and do not show

* They show the pipeline holds up through two kinds of reading difficulty (scans, an
  unseen layout) and that its confidence is honest on this data.
* They do **not** show that the rules cover a real carrier's billing. The generator and the
  engine share the contract model, so 100% recall on planted errors is expected when
  extraction is right. Real contracts have more terms (class rates, discounts off a tariff,
  re-weigh and re-class, detention by the hour, multi-stop) that this build does not model.
* Scans here have an OCR text layer made by adding character noise to the true text. Real
  OCR fails in other ways too (merged columns, lost lines, rotated pages).
* The planted error rate is high on purpose. Dollar totals per 100 invoices overstate a
  real base.
* The before-time (4 minutes per invoice) is assumed until measured with `timing-kit`.
