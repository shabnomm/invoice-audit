# 3. API and data

> Built by Civion to demonstrate our approach. Company and data are illustrative.

## Command line

| Command | Does |
|---|---|
| `freightaudit generate` | Writes `data/contracts/*.json`, `tms_shipments.csv`, `diesel_weekly.csv`, `ground_truth.jsonl`, `invoices/*.pdf` |
| `freightaudit evaluate` | Fits confidence on dev, scores test, writes `reports/` and `artifacts/` |
| `freightaudit run <folder> --out <dir>` | Audits every PDF in a folder with the saved model and threshold |
| `freightaudit audit-one <pdf>` | Prints fields, findings and decision for one invoice (no duplicate check) |
| `freightaudit review [batch_dir]` | Opens the Streamlit review queue |
| `freightaudit verify-log [db]` | Exit 0 if the hash chain is intact, 2 if not |
| `freightaudit timing-kit` / `timing-report` | The stopwatch measurement of today's process |

Python: `from freightaudit.pipeline import run_directory`; `from freightaudit.rating import rerate`.

## Extraction schema (`models.ExtractedInvoice`)

| Field | Type | Used by the money math |
|---|---|---|
| invoice_number | str | needed to send a dispute |
| invoice_date | date | no |
| carrier_id | str | yes |
| shipment_id | str (`NL-######`) | yes, the key to the shipment record |
| ship_date, origin, destination | date, str, str | no (the record is used); checked for agreement |
| weight_lb | int | no (the record is used); a mismatch becomes a finding |
| linehaul, fuel, total | Decimal | yes |
| accessorials | {code: Decimal} | yes |

Accessorial codes: LFG liftgate, RES residential, IDL inside delivery, APT appointment,
LAD limited access, NTF notify, HAZ hazardous materials.

## Contract (`models.Contract`, one JSON per carrier)

`lanes["CHI-ATL"] = {min_charge, rates: {0, 500, 1000, 2000, 5000, 10000 → $/cwt}}`,
`amendments` (effective date, rate multiplier), `fuel_table` (price band → percent),
`accessorials` (code → price), `included_on_lanes` (lane → codes billed at $0).

## Shipment record (`tms_shipments.csv`)

`shipment_id, carrier_id, ship_date, origin, destination, weight_lb, pieces,
accessorials_requested` (semicolon-separated codes). 397 records, of which 372 were invoiced.

## Finding codes

| Code | Meaning | Disputed amount |
|---|---|---|
| WEIGHT_BREAK | linehaul matches another break's rate | billed minus contract linehaul |
| LINEHAUL_MISMATCH | linehaul differs, no break explains it | same |
| FUEL_FOLLOWS_LINEHAUL | right percentage on an overbilled linehaul | billed minus contract fuel |
| FUEL | wrong percentage (message says if it matches an older week) | same |
| ACCESSORIAL_NOT_IN_CONTRACT / _INCLUDED_ON_LANE / _NOT_REQUESTED | not owed | the whole charge |
| ACCESSORIAL_ABOVE_CONTRACT | owed, at a lower price | the difference |
| MATH | total ≠ sum of lines | the difference |
| DUPLICATE | shipment or invoice number already billed by this carrier | the whole invoice |
| NONEXISTENT_SHIPMENT | no record, or tendered to another carrier | the whole invoice |
| WEIGHT_MISMATCH | invoice weight differs from the record by more than 1% | none by itself |
| MISSING_FIELDS, NO_CONTRACT_RATE | cannot audit | none; always reviewed |

## Outputs of a batch run

* `invoices.jsonl`: one line per invoice with `fields`, `confidence`, `sources`
  (`both`, `template`, `generic`, `none`), `finding_details`, `overcharge`, `inv_conf`,
  `decision`.
* `findings.csv`: one row per finding.
* `disputes/*.txt`: a draft for every invoice with an overcharge that is disputed or reviewed.
* `audit_log.sqlite`: table `events(id, ts, invoice, event, actor, details, prev_hash, hash)`.

## Data provenance

Everything in `data/` is synthetic and made by `freightaudit generate` with seed
`20261209`. Place names are real US cities used only as lane labels; carrier names are
invented. Diesel prices are a synthetic series, not published government data. There is no
personal data. Invoice PDFs are not committed; they regenerate identically.
