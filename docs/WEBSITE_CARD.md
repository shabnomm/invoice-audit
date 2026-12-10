# Website card: freight invoice audit engine

Copy for the "Reference Implementations" section of the Work page. Every number below is
from `reports/metrics.json` (held-out test set, 150 synthetic invoices).

## Card

**Gallery type:** Document Extraction

**Title:** Freight invoice audit engine

**One line:** Reads carrier invoices, re-rates them against the contract, and sends a
person only the uncertain or costly ones.

**Summary (2 to 3 lines):**
A fictional freight forwarder paid carrier invoices on the total alone. We built an engine
that reads each invoice, checks every line against the contract and the shipment record,
and explains each difference in one sentence. On 150 held-out test invoices it caught all
50 planted billing errors, sent 25 invoices to a person and made no wrongful disputes.

**Three facts for the card footer:**
- 50 of 50 planted errors caught (150 test invoices)
- 99.0% field precision, calibration error 0.004
- No LLM in the money math; every number checkable by hand

**Label (required on the card):**
Built by Civion to demonstrate our approach. Company and data are illustrative.

**Link:** https://github.com/shabnomm/invoice-audit
**Case study:** https://github.com/shabnomm/invoice-audit/blob/main/CASE_STUDY.md

## Screenshots

| # | File | Caption | Alt text |
|---|---|---|---|
| 1 | `reports/figures/discrepancy_example.png` | One invoice, one finding: a liftgate billed on a lane where the contract includes it free. | A synthetic carrier invoice beside the engine's explanation of a $90 accessorial overcharge. |
| 2 | `reports/figures/threshold_cost.png` | The review threshold is chosen by cost, not guessed: review time against money missed and wrongful disputes. | Line charts of cost per 100 invoices against confidence threshold, for development and test sets. |
| 3 | `reports/figures/calibration.png` | When the engine says 90% sure, it is right about 90% of the time. | Reliability diagram of field confidence against accuracy, close to the diagonal. |

## Honesty notes for anyone editing the card

- Do not drop "on 150 held-out test invoices" from any number.
- Do not turn the $14,996.65 test overcharge into a "savings" claim: the error rate was set
  for testing. If a money figure is needed, label it Illustrative and link the README.
- Do not call 100% recall real-world accuracy; the data is synthetic (see README section 5).
