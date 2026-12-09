# Case study: auditing freight invoices without trusting the reader

> **Built by Civion to demonstrate our approach. Company and data are illustrative.**
> Northlane Logistics is a fictional company. Every contract, shipment and invoice in this
> study is synthetic and made by a generator committed to the repository. Time and money
> figures marked Illustrative come from stated assumptions; test scores are measured.

## 1. Overview

| | |
|---|---|
| Client (fictional) | Northlane Logistics, an 80-person freight forwarder and 3PL |
| Problem | Carrier invoices paid without checking them against contract rates |
| What we built | An audit engine: extraction with calibrated confidence, deterministic re-rating, explained findings, cost-based review routing, dispute drafts, tamper-evident audit log |
| Evidence | 400 synthetic invoices in 6 layouts, 50 planted errors in a 150-invoice held-out test set |
| Stack | Python, pdfplumber, scikit-learn, SQLite, Streamlit; no LLM |
| Code | This repository, MIT licence |

## 2. Executive summary

Northlane's AP team paid carrier invoices on the total alone. We built an engine that
reads each invoice, re-rates it against the contract and Northlane's own shipment record,
and explains every difference in one sentence. On 150 held-out test invoices it flagged
every one of 50 planted errors and identified all $14,996.65 of planted overcharges,
sending 25 invoices to a person and auto-disputing 28 small, confident ones with no
wrongful dispute. Extraction was 100% right on clean known layouts, 95% precise on scans
and 98% precise on a layout it had never seen. Its confidence scores are calibrated
(expected calibration error 0.004).

Two honest caveats frame those numbers. The engine and the test bench share the same
contract rules, so the result proves the pipeline holds up through messy reading, not that
it covers a real carrier's contract. And the confidence threshold we built to route
uncertain invoices turned out to add little on test, because simple hard rules already
sent every uncertain case to a person. We report both.

## 3. Business context

Northlane moves palletised LTL freight for about 140 shippers with roughly 35 carriers.
Finance and Billing has 7 people. Carrier invoices arrive as PDFs in each carrier's own
layout, some scanned. A clerk keys the total into a spreadsheet and the invoice is paid.

Freight audit is an established discipline because carrier billing is complex: a rate per
hundredweight that depends on lane and weight break, a fuel surcharge that changes weekly,
a list of extra services each with its own price and lane exceptions, and amendments that
change rates mid-year. Each line can be wrong, and nobody at Northlane checks lines.

## 4. The challenge

* Six carriers, six invoice layouts, scans with imperfect OCR, and new carriers arriving
  with layouts no one has seen.
* The checks need three sources joined: the invoice, the contract and the shipment record.
* A wrong dispute costs goodwill with a carrier; a missed overcharge costs money; a review
  costs a clerk's time. The system has to trade these off explicitly, not by gut feel.
* Northlane had been burned by an AI tool nobody trusted. Anything that touches money had
  to be checkable by hand.

## 5. Discovery

We started by measuring rather than building. Since no real invoice base could be shared,
we built a test bench where the right answer is known: 6 contracts with lane rates, weight
breaks, minimums, a mid-year amendment, weekly fuel tables and priced accessorials with
lane exceptions; 397 shipment records; and 400 invoices rendered as PDFs in 6 layouts,
15% of them as scans with OCR character errors. Into those we planted six kinds of error at
known rates: wrong weight break, outdated fuel rate, unapproved accessorial, math error,
duplicate billing and invoices for shipments that never existed.

What the bench showed before any engine existed:

* Today's process catches none of them by design: it checks the total against nothing.
* The two whole-invoice errors (duplicates and unknown shipments) carry 82% of the planted
  dollars on test. The rate errors are frequent but small.
* The hard part is not the arithmetic. It is reading: a misread digit on a scan produces a
  "discrepancy" that is not real, and a charge with an unfamiliar name disappears.

## 6. Root cause

The overcharges were not hidden; the information to see them lived in three places that
nobody joined. Re-rating by hand takes longer than keying, so it never happened. The fix
therefore had two parts with very different natures:

1. **Reading the invoice is uncertain**, so it needs a measure of how sure we are, and that
   measure must be a real probability to trade it against review cost.
2. **Re-rating is certain arithmetic on known tables**, so it must be deterministic code
   with full test coverage. Putting a model there would add uncertainty where there was none.

## 7. Solution strategy

* **Two cheap, independent readers instead of one clever one.** A strict template per known
  layout and a generic reader that knows the trade's vocabulary. Agreement between them is
  strong evidence; disagreement is a signal.
* **Validators as evidence.** Lines must sum to the total; the fuel percentage must be one
  the contract can produce; the shipment must exist for this carrier; weight, date and lane
  must match Northlane's record.
* **Calibrate, then decide by cost.** Turn the evidence into a probability, check it on
  held-out data, and choose the review threshold by minimising review time plus missed
  money plus wrongful disputes, under assumptions written down in one file.
* **Hard rules where a person must decide anyway**: whole-invoice rejections, disputes over
  $250, and disputes that cannot be sent because the carrier's invoice number is unreadable.
* **No LLM.** The founder wanted no paid API dependency. We designed so one could be added
  later as a third reader, never in the money math.

## 8. Architecture and implementation

```
PDF -> template pass + generic pass -> merge, validators, calibrated confidence
    -> re-rating engine (contract + shipment record) -> one-sentence findings
    -> router: approve / auto-dispute / review -> dispute draft, hash-chained audit log
```

* `rating.py`: lane rate by weight break with deficit rating and minimums, amendments by
  effective date, fuel by the diesel price of the ship week, four accessorial rules,
  duplicate and shipment checks. 35 unit tests on hand-worked numbers; 100% line coverage.
  The tests caught one real bug during the build: an empty reference string made the
  duplicate check forget it had seen an invoice.
* `extract.py` and `confidence.py`: two passes, 12 evidence features, logistic regression
  plus isotonic regression fitted on out-of-fold scores from 250 development invoices.
* `routing.py`: the decision rules and the cost sweep.
* `review_app.py`: a Streamlit queue with the invoice page beside its fields, confidences,
  findings and an editable dispute draft; reviewer decisions go to the same audit log.
* A consistency test runs the engine on the generator's ground truth for all 400 invoices
  and requires the planted overcharge to the cent. Any rule change must keep it green.

## 9. Results

All on the held-out test set of 150 invoices, scored once.

| Measure | Result |
|---|---|
| Field precision / recall | 99.0% / 96.1% (1,660 fields) |
| Clean known layouts / scans / unseen layout | 100% / 95.1% / 98.1% precision |
| Calibration error (ECE) | 0.004 |
| Planted errors flagged | 50 of 50 (100% recall for each of six types) |
| Precision of flags | 100% for weight break, accessorial, duplicate; 75% fuel and unknown shipment; 33% math |
| Clean invoices with a false finding | 7 of 104, all from misreads |
| Overcharge identified | $14,996.65 of $14,996.65 |
| Routed to a person / auto-disputed / approved | 25 / 28 / 97 |
| Wrongful auto-disputes | 0 |

What did not work as well as hoped:

* **The confidence threshold mattered less than the hard rules.** On development it
  prevented one wrongful dispute. On test, any threshold from 0 to 0.70 gave the same
  result, because every uncertain invoice was already routed by a rule.
* **Confidence can be too high on an unfamiliar layout.** One invoice from the unseen layout
  produced a false $115.00 overcharge at confidence 0.97. A rule caught it, not the model.
* **Scans lose the invoice number** in 30% of cases, which blocks automatic disputes.

## 10. Business impact (Illustrative)

Per 100 invoices, with assumed costs ($30/hour, 6 minutes per review, 4 minutes per invoice
keyed by hand today, full credit on confirmed overcharges):

| | Before | After |
|---|---:|---:|
| Person-minutes per invoice | 4.0 (assumed) | 1.0 (measured share reviewed x 6 min) |
| Labour per 100 invoices | $200 | $50 |
| Overcharge paid uncaught per 100 | $9,998 | $0 |
| Running cost | n/a | 0.02 s per invoice, $0 API |

Formula: labour = invoices x minutes ÷ 60 x $30; overcharge per 100 = test overcharge x
100 ÷ 150. The overcharge rows scale with the planted error rate (31% of invoices), which
was set for testing and is higher than a real base should show. The before-minutes are an
assumption until a person times 20 invoices with the stopwatch kit in the repository.

## 11. Lessons learned

* **Separate the uncertain part from the certain part.** Calibrated confidence belongs on
  reading; arithmetic belongs in tested code. Mixing them would have hidden both.
* **Simple rules did most of the protecting.** A model of uncertainty is worth building,
  but the first line of defence was a handful of rules a finance lead can read.
* **Most false findings come from reading, not from rules.** Every false alarm on test
  traced to a misread scan or an unseen layout. Investment goes into reading first.
* **A test bench with known answers changes the conversation.** It let us count misses and
  false alarms instead of arguing from examples, and it stays as a regression suite.
* **Say what was not measured.** The before-time is assumed, the OCR is simulated and the
  error rate is set for testing. Saying so is what makes the measured numbers believable.

## 12. Next steps

1. Time today's process on 20 invoices with `timing-kit` and replace the assumed 4 minutes.
2. Model a real client's contract terms (class rating, tariff discounts, re-weigh,
   detention) as new rules, each with unit tests, before any live run.
3. Add an OCR or vision pass for image-only invoices and run the planned robustness test on
   100 public FATURA invoices (CC BY 4.0).
4. Load 12 months of paid invoices so duplicates against past payments are caught.
5. Feed reviewer corrections back as labels and recalibrate every quarter.
6. Roll out per carrier: review everything for two weeks, then auto-approve, then
   auto-dispute, as weekly sample checks agree.
