# 5. Operations runbook

> Built by Civion to demonstrate our approach. Company and data are illustrative.

## Daily run

```bash
freightaudit run /path/to/todays_invoices --out runs/2026-07-01
freightaudit verify-log runs/2026-07-01/audit_log.sqlite   # exit 2 = chain broken: stop and investigate
freightaudit review runs/2026-07-01
```

Keep one run folder per day, or point every run at the same log (`run_directory(...,
log_path=...)`). Duplicate detection only sees invoices in the same run plus whatever
history you load, so **feed it the history of already-paid invoices** before going live
(see Handover).

## Working the review queue

For each invoice in "Needs review":

1. Compare the highlighted low-confidence fields with the page. Fix by hand if needed.
2. Read each finding. The message names the rule, the contract number and the amount.
3. **Approve as billed** if the finding was a misread, or **Confirm dispute** if it is real.
   Edit and send the dispute draft from your normal mail system.
4. Both buttons write a `reviewed` event with actor `reviewer` to the audit log.

Check a sample of "Auto-disputed" weekly (say 10%) and record disagreements. Two
disagreements in a month on the same carrier means lower that carrier's sign-off limit or
send its invoices to review until the cause is fixed.

## When things change

| Change | Action |
|---|---|
| New carrier or new invoice layout | Review **all** of its invoices for the first month. Add a template to `extract.TEMPLATES` once you have 10 samples. Add its charge names to the generic synonyms. Refit confidence. |
| Contract amendment or new rate table | Load the new contract JSON with its effective date. Re-run any invoice whose ship date falls after the amendment. |
| Fuel table change | Update `fuel_table`; the engine uses the table in force on the ship date only if you keep versions (add an amendment-style effective date). |
| Weekly diesel price | Append to `diesel_weekly.csv` every Monday. A missing week raises an error rather than guessing. |
| Review volume jumps | Check `inv_conf` distribution and which hard rule sent them. A new layout or bad scans are the usual causes. |
| False findings on one carrier | Look at `sources` in `invoices.jsonl`; if the generic pass is answering alone, that carrier needs a template. |

## Recalibrating

Every quarter, take 100 reviewed invoices (the reviewer's corrections are the labels),
refit `ConfidenceModel`, re-run the threshold sweep and compare the ECE with the last one.
Keep the old model file until the new one has run a week.

## Failure modes

| Symptom | Likely cause | Fix |
|---|---|---|
| `KeyError` on a week in `rerate` | Diesel price missing for that week | Add the week to `diesel_weekly.csv` |
| Many `MISSING_FIELDS` | Unreadable scans or a new layout | Review; add a template; consider an OCR or vision pass |
| Many `NONEXISTENT_SHIPMENT` from one carrier | Their reference is not our shipment id | Map their reference to ours in the shipment records |
| `verify-log` exit 2 | The log was edited or partly restored | Stop; restore from backup; find out who changed it |

## Security

No secrets are needed. Invoices and contracts are commercial data: keep run folders on
storage that only AP and audit staff can read. The review app has no login; run it on an
internal machine or behind the company's gateway.
