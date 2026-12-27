# Evidence chain

Every money or percentage figure the decision uses is stored with its provenance: field, value,
method (`measured` / `extracted` / `estimated` / `table` / `missing`), source, confidence, and
observation time. The report and the decision gate read this store instead of trusting model prose.

## Sub-features

- `evidence/collect` — `procurement_quote`, `market_price_search`, `exchange_rate`, `shipping_calc`
  append one row per figure to `output/<thread-id>/evidence.jsonl`.
- `evidence/gate` — `selection_decision` refuses `recommend` when purchase-price or selling-price
  confidence is too low, and emits `evidence_mismatch` when its own retelling disagrees with the store.
- `evidence/report` — the report is checked for numbers that are not in the decision or evidence;
  misses are reported as `unverified_numbers` / `report_number_check`.
- `evidence/artifacts` — PDF/XLSX exports include the same evidence table (CLI, see Gotchas).

## How to get to it (user POV)

- Any completed selection run produces it; the user sees it through the report's amounts and the
  `证据` events in the live trace.
- There is no UI page for the raw store; read the session directory.

## Driving it with the API helper and shell

Preconditions: a run that reached `RUN_FINISHED` (see [chat-run](./chat-run.md)); thread id from
`<run-id>.summary.json`.

- Exists: `test -s output/<thread-id>/evidence.jsonl` → true (today's mock kitchen query wrote 13 rows).
- Shape: `head -1 output/<thread-id>/evidence.jsonl` → `field`, `value`, `method`, `source`,
  `detail`, `confidence`, `observed_at`, `tool`, `product_id`.
- Coverage: `python3 - <<'PY'` over the file, assert the expected fields for the question are present
  (a price question needs `procurement_cost_cny`, `selling_price_evidence`, `exchange_rate`,
  `landed_cost_cny`).
- Gate: grep the SSE stream for `evidence_mismatch` — present means the retold value disagreed and
  was corrected; absent is the healthy case.
- Report numbers: grep for `report_number_check` in `<run-id>.sse.txt`; a `unverified_numbers`
  payload is a failure to investigate, not a pass.
- Cross-check: take a `value` from `evidence.jsonl` and confirm it appears in the final report or
  decision payload with the same unit.

## Gotchas

- Missing rows are not automatically bugs: `missing` is a legitimate method, and unavailable
  destinations are reported as `shipping_calc.unavailable` rather than falling back to US rates.
- Confidence `null` means the number is not gated on confidence (today: `exchange_rate`).
- The store is append-only per thread; a follow-up run appends, so count deltas, not absolutes.
- PDF/XLSX export (`uv run python scripts/export_selection_report.py <summary.json>`) needs a
  `ShoppingSummaryOutput` JSON that the agent does not persist today; exporting is not part of a
  normal run proof.
