# Method card: freight invoice audit engine

> Built by Civion to demonstrate our approach. Company and data are illustrative.

| | |
|---|---|
| What it is | Two rule-based extraction passes, a calibrated confidence model per field, a deterministic re-rating engine, a cost-based router |
| Learned parts | Only the confidence model: logistic regression on 12 evidence features + 12 field indicators, then isotonic calibration. Fitted on 2,760 fields from 250 development invoices |
| Not learned | Extraction (templates and synonyms written by hand), all money math, the routing rules |
| Output per invoice | Extracted fields with confidence and source, findings with explanations and amounts, a decision (approve / dispute / review), a dispute draft, audit log events |
| Version | `artifacts/confidence.pkl` and `artifacts/routing.json` (threshold 0.05), rebuilt by `freightaudit evaluate` |
| LLM use | None |

## Intended use

Audit LTL carrier invoices for a shipper or forwarder whose contracts price by lane, weight
break, weekly fuel table and priced accessorials. It decides which invoices a person must
look at and drafts disputes. A person signs off every whole-invoice rejection and every
dispute above the sign-off limit.

## Not intended for

* Paying invoices or moving money. It recommends; AP pays.
* Contract terms it does not model: class rating, tariff discounts, re-weigh and re-class,
  detention, multi-stop, parcel or ocean freight. On such invoices its findings will be
  wrong, often confidently.
* Judging carriers' honesty. Most billing errors are system errors, not intent.
* Any real client's invoices before the steps in [06-handover.md](06-handover.md).

## Performance (held-out test, 150 synthetic invoices, 1,660 extracted fields)

| Measure | Value |
|---|---:|
| Field precision / recall | 99.0% / 96.1% |
| Known layouts, clean text (106 invoices) | 100% / 100% |
| Known layouts, scanned (23) | 95.1% / 91.7% |
| Unseen layout F, no template (21) | 98.1% / 81.4% |
| Expected calibration error | 0.004 |
| Confidence ≥ 0.9: share right | 99.81% (n = 1,604) |
| Confidence 0.5 to 0.9: share right | 82.6% (mean confidence 78.6%, n = 46) |
| Recall on each of 6 planted error types | 100% (50 planted errors on 46 invoices) |
| Precision: weight break / accessorial / duplicate | 100% / 100% / 100% |
| Precision: fuel / unknown shipment / math | 75% / 75% / 33% |
| Clean invoices with a false finding | 7 of 104 (scan misreads, unseen layout) |
| Overcharge identified / planted | $14,996.65 / $14,996.65 |
| Routed to a person at the chosen threshold | 25 of 150 |
| Wrongful auto-disputes | 0 (test); 1 at threshold 0 on development, prevented at 0.05 |
| Compute | 0.02 s per invoice on a laptop CPU |

## Confidence features

Pass agreement; only the template pass answered; only the generic pass answered; passes
disagree; layout known; page is a scan; OCR characters repaired in this field; number of
repairs on the page (log); lines sum to the total; field validator passed; field validator
failed; amount lines the generic pass could not name (money fields only).

Validators: shipment exists for this carrier; ship date, origin, destination and weight
match the shipment record; invoice date 0 to 60 days after ship date; carrier is under
contract; fuel ÷ linehaul is a percentage in the contract's fuel table; lines sum to total.

## Limits and risks

* **Synthetic evaluation.** The generator and the engine share the same contract model.
  Recall of 100% shows the pipeline survives reading difficulty, not that the rules match
  any real contract. Real error mixes, rates and layouts will differ.
* **Overconfidence on unfamiliar charge names.** On INV-0352 an unrecognised charge
  ("Threshold service") made the engine claim a $115.00 overcharge with confidence 0.97.
  A hard rule (missing invoice number) caught it, not the confidence. Review every invoice
  from a new layout until a template exists.
* **Simulated OCR.** Scans carry character-level noise on the true text. Real OCR also
  merges columns, drops lines and misreads layout; expect lower scan accuracy.
* **Lopsided calibration data.** Most fields are near-certain, so the 0.1 to 0.7 range of
  the reliability diagram rests on very few fields.
* **Duplicates need history.** Without past paid invoices loaded, duplicates of invoices
  paid before go-live are invisible.
* **Shipment record as authority.** If Northlane's own record is wrong (weight keyed
  badly), the engine disputes a correct invoice. Weight mismatches go to a person for this
  reason.

## Ethical and commercial notes

Disputes affect a carrier relationship. Drafts are labelled DRAFT, carry the rule and the
numbers so the carrier can check them, and large or whole-invoice disputes always need a
person. No personal data is processed.
