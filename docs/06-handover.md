# 6. Handover

> Built by Civion to demonstrate our approach. Company and data are illustrative.

## What is handed over

* The package `freightaudit`: extraction, confidence, re-rating, routing, dispute drafts,
  audit log, review app, evaluation. 68 automated tests; `rating.py` fully covered.
* The synthetic test bench: generator, 6 contracts, shipment records, ground truth. It
  stays useful after go-live as a regression suite: any change to the rules must keep
  `test_generator_ground_truth_is_consistent_with_engine` green.
* The evaluation outputs in `reports/` behind every number in the README.
* This documentation set and the [method card](METHOD_CARD.md).

## What a client team must own

| Item | Owner | First action |
|---|---|---|
| Contract data (lanes, breaks, fuel tables, accessorials, amendments) | Procurement / transport manager | Convert each signed contract to the JSON format; a second person checks it |
| Shipment records | Operations / IT | Export daily: id, carrier, ship date, lane, weight, requested services |
| Weekly diesel price | AP | Add the reference price each Monday, from the source named in the contracts |
| Paid-invoice history | AP | Load 12 months of paid invoices so duplicates against past payments are caught |
| Cost assumptions | AP lead | Replace review minutes, loaded rate, wrongful-dispute cost and sign-off limit; rerun the sweep |
| Before-measurement | AP lead | Run `timing-kit` on 20 real invoices to replace the assumed 4 minutes |
| Review queue | AP clerks | Agree turnaround; sample auto-disputes weekly |
| Carrier templates | Whoever maintains the code | One template per high-volume carrier |

## Before using this on a real client's invoices

1. **Model their contracts as they are.** This build covers per-cwt lane rates with weight
   breaks, deficit rating, minimums, amendments, a weekly fuel table and priced
   accessorials. Real contracts may add class-based rating, a discount off a carrier
   tariff, re-weigh and re-class charges, detention by the hour or multi-stop pricing. Each
   one is a rule in `rating.py` with its own unit tests, written before going live.
2. **Label 150 to 250 of their invoices** (field values and real errors) to fit and check
   the confidence model on their layouts and scan quality. Report the same tables.
3. **Time today's process** with the stopwatch kit before quoting any saving.
4. **Start with review on everything** for two weeks, then switch on auto-approve, then
   auto-dispute, carrier by carrier, as the sample checks agree.

## Open items

* **OCR / FATURA.** The spec's robustness test on 100 FATURA invoices (CC BY 4.0) needs an
  OCR engine for image-only pages. Not done; layout F is the only unseen-layout test.
* **LLM pass.** Optional third extraction pass for unseen layouts; never in the money math.
* Multi-page invoices, credit notes and carrier statements covering many shipments.
* The review app has no authentication and does not write corrected fields back as labels
  yet; that is the next step for quarterly recalibration.
* The fuel table is not versioned by date; add effective dates if carriers change tables
  mid-contract.
