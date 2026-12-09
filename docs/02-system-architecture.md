# 2. System architecture

> Built by Civion to demonstrate our approach. Company and data are illustrative.

![Architecture](architecture.png)

## Flow

1. **Read** (`extract.read_pdf`). pdfplumber reads the first page's text layer and notes
   whether a full-page image is present (a scan).
2. **Extract, twice** (`extract.py`).
   * *Template pass*: the layout is recognised by a fingerprint (the carrier's printed
     name); strict regexes read each field. No repair. Silent on unknown layouts.
   * *Generic pass*: label synonyms common in LTL billing; Northlane's own `NL-######`
     reference; known zip codes and city names for the lane; OCR repair inside numeric
     tokens (O→0, l→1, S→5, B→8, Z→2, b→6, comma/point); charge lines classified by
     description; the total from a total label, or else the amount equal to the sum of
     the lines.
3. **Merge and score** (`confidence.py`). The template value wins when present; otherwise
   the generic value. Each field gets features: pass agreement, which pass answered, known
   layout, scan, OCR repairs, unnamed amount lines, sum check, field validator pass or
   fail. A logistic regression scores them; isotonic regression maps the score to a
   probability.
4. **Re-rate** (`rating.py`). Find the shipment record by id; check duplicates against
   the history of billed invoices; compute linehaul, fuel and allowed accessorials from the
   contract in force on the ship date; compare line by line; write one finding per
   difference.
5. **Route** (`routing.py`). Approve, auto-dispute or review, by the rules in the README.
6. **Output** (`pipeline.write_outputs`). `invoices.jsonl` (every field, confidence,
   source, finding, decision), `findings.csv`, dispute drafts, audit log events.
7. **Review** (`review_app.py`). Streamlit page per invoice: page image, findings, fields
   with confidences, approve or confirm dispute (logged as `reviewer`), editable draft.

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| No LLM in the money math | A finance team must be able to check every number by hand; the math has no uncertainty | Rules must be written per contract feature |
| No LLM at all in this build | The person running Civion wanted no paid API dependency; two cheap passes plus validators reach 99% field precision here | Unseen layouts and unusual charge names are weaker (layout F) |
| Re-rate on the shipment record, not the invoice | The carrier's weight and lane are the claim being checked | A carrier re-weigh shows as a weight mismatch for a person to judge |
| Confidence from evidence, then calibration | "How sure" must be a probability to trade it against review cost | Needs labelled development invoices per client |
| Hard routing rules before the threshold | Whole-invoice rejections and big disputes need a person regardless of confidence | More reviews than a pure threshold |
| Hash-chained SQLite log | Tamper-evident with no extra service | Not a substitute for WORM storage or database permissions |

## Components and files

| Component | File | Notes |
|---|---|---|
| Synthetic world | `northlane.py`, `generator.py`, `render.py` | Seeded; 6 carriers, 6 layouts, scans with OCR noise |
| Extraction | `extract.py` | Template pass for layouts A to E; generic pass for all |
| Confidence | `confidence.py` | Features, validators, `ConfidenceModel` |
| Re-rating | `rating.py` | Pure functions plus `History` for duplicates |
| Routing | `routing.py` | `decide`, `evaluate_policy`, `sweep`, `choose_threshold` |
| Batch run | `pipeline.py` | `run_directory` for any folder of PDFs |
| Dispute drafts | `dispute.py` | Plain text, labelled DRAFT |
| Audit log | `auditlog.py` | `record`, `events`, `verify` |
| Review UI | `review_app.py` | Streamlit, optional `[review]` extra |
| Evaluation | `evaluate.py`, `plots.py`, `report.py` | Writes everything in `reports/` |

## Adding an LLM pass later

`confidence.extract` merges passes field by field. A third pass (a vision model reading the
page image) would return an `ExtractedInvoice`; add "agrees with LLM pass" as a feature and
refit. It must never write to `rating.py`'s inputs directly without going through the same
validators and confidence.
