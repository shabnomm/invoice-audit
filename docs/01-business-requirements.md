# 1. Business requirements

> Built by Civion to demonstrate our approach. Company and data are illustrative.

## Freight audit in plain words

When a carrier moves a pallet for you, it sends an invoice. The invoice is the carrier's
claim of what you owe. Your contract with the carrier says what you actually owe. Freight
audit is checking the first against the second before paying.

The contract for "less-than-truckload" (LTL) freight, the kind Northlane ships, prices a
shipment in a few parts:

* **Linehaul.** The main charge. It is a rate per hundred pounds ("per cwt") that depends on
  the lane (from where, to where) and on the **weight break**: heavier shipments get a
  lower rate per pound, at steps such as 500, 1,000, 2,000 and 5,000 lb. If a shipment is
  just under a break, the carrier must bill it as if it weighed the break weight when that
  is cheaper ("deficit rating"). Every lane has a minimum charge.
* **Fuel surcharge.** A percentage of the linehaul that moves with the price of diesel. The
  contract has a table: for each diesel price band, a percentage. The right percentage is
  the one for the week the shipment moved.
* **Accessorials.** Extra services, each with a contracted price: a liftgate at delivery, a
  residential address, inside delivery, an appointment, and so on. Some are free on some
  lanes. They are only owed if Northlane asked for them.

Typical ways an invoice is wrong:

| Error | What happened | Example |
|---|---|---|
| Wrong weight break | billed at a dearer rate than the weight earns | 671 lb billed at the under-500 lb rate |
| Outdated fuel rate | an older week's higher percentage | 28% used when this week's is 26.5% |
| Unapproved accessorial | a service not in the contract, free on the lane, not requested, or above the contract price | liftgate $90 on a lane where it is included |
| Math error | the total is more than the lines add up to | lines add to $374.94, total says $474.94 |
| Duplicate | the same shipment billed again, often with a new invoice number | the same load invoiced on 3 May and 27 May |
| Unknown shipment | an invoice for a shipment that Northlane never tendered | a reference that is in no record |

Each one is small and easy to miss alone. Together they add up, and nobody at Northlane
checks for them today.

## The problem

Northlane Logistics (fictional) pays carrier invoices without checking them. A clerk keys
the total into a spreadsheet and pays. Overcharges are found only by chance.

## What the business needs

| # | Requirement | How it is met |
|---|---|---|
| R1 | Read invoices from every carrier, including scans | Two extraction passes over the PDF text layer; scans carry an OCR text layer |
| R2 | Know when a read is unreliable | Per-field confidence from pass agreement and validators, calibrated with isotonic regression |
| R3 | Re-rate every invoice against the contract and the shipment record | Deterministic engine, `rating.py`, 100% unit-test line coverage |
| R4 | Explain every discrepancy so a clerk can act and a carrier can check | One sentence per finding with the numbers, the rule and the source |
| R5 | Send a person only the uncertain or costly cases | Cost-based router; threshold chosen on development data |
| R6 | Recover money | Dispute draft per overcharge; auto-dispute under a sign-off limit |
| R7 | Show who decided what, and prove it was not changed | Hash-chained audit log; `verify-log` |
| R8 | Honest evidence | Known planted errors, a held-out test set scored once, results with test size |

## Out of scope

Paying invoices, ERP or accounting integration, email ingestion, handwritten documents,
parcel (small package) invoices, multi-page invoices and credit notes.

## Success measures

Measured on the 150 held-out test invoices (see [04-testing-and-validation.md](04-testing-and-validation.md)):
field precision and recall, calibration error, recall and precision per error type, dollars
identified versus planted, invoices routed to a person. Time and cost figures are
**Illustrative**: they multiply measured counts by the assumed unit costs below, and the
formula is shown next to each figure.

## Assumptions (Illustrative, replace with a client's own)

| Assumption | Value | Where |
|---|---|---|
| Loaded rate of an AP clerk | $30 per hour | `config.LOADED_RATE_PER_HOUR` |
| Minutes to review one routed invoice | 6 | `config.REVIEW_MINUTES` |
| Minutes to key one invoice by hand today | 4, until timed with `timing-kit` | `config.MANUAL_KEY_MINUTES` |
| Share of a confirmed overcharge credited back | 100% | `config.DISPUTE_RECOVERY_RATE` |
| Friction cost of a wrongful dispute | $50 | `routing.WRONG_DISPUTE_COST` |
| Largest dispute sent without a person | $250 | `routing.DISPUTE_SIGNOFF_LIMIT` |
