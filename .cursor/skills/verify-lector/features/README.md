# Lector verification map

This directory is the maintained source for verifying user-facing behavior of Lector. Read the
index before driving the app, then follow the matching feature file.

## Baseline preconditions

- Launch from the repo root with the commands in `../SKILL.md`:
  `USE_MOCK=true uv run uvicorn app.api.server:app --host 127.0.0.1 --port 8000` plus the
  production frontend on `http://127.0.0.1:4173`.
- `.env` must supply `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL_NAME`. Without a real key every
  run ends in `RUN_ERROR`; that is a launch failure, not a feature failure.
- `USE_MOCK=true` is not enough to keep a run offline: `product_scraper`/`item_search` with
  `platform="amazon"` always instantiate `ApifyAmazonDataSource` (`app/tools/product_scraper.py:24`,
  `app/agent/item_search.py:56`). For a deterministic proof, ask for `platform=mock` and confirm it
  in the `TOOL_CALL_ARGS` events; otherwise `APIFY_API_TOKEN` must work and runs cost money.
- MongoDB is optional. With it down, `category_insight` and buyer preferences degrade; a feature
  that depends on seeded `category_cards` needs Mongo at `MONGODB_URL` (`127.0.0.1:27018`).
- Each run needs a fresh `runId` (UUID) and creates `output/<thread-id>/`. Never drive a run whose
  thread directory already exists unless the feature is explicitly about session continuation.
- Run the doctor block from `../SKILL.md` and require the API title plus a JSON 404 from the
  frontend proxy before starting.

## Driving conventions

- Start every recipe from an idle UI (`rows === 0`, no `取消任务` button) unless stated otherwise.
- Prefer accessible names (`选品需求`, `发送`, `取消任务`, `新会话`) over CSS or coordinates.
- API runs go through `.cursor/skills/verify-lector/agui_run.py`; ad-hoc curls must include
  `tools: []` and `context: []`.
- For a run that does not touch Apify, put `platform=mock` in the query and require
  `"platform": "mock"` in the `TOOL_CALL_ARGS` events before trusting the proof.
- Treat every command as literal. Run agents take 3–7 minutes; poll, do not retry-start.
- Capture the action and the resulting state. A finished report does not prove the live trace,
  and a live trace does not prove the report.

## Proof and skip reporting

- API proof: helper exit 0, one `RUN_FINISHED`, one `MESSAGES_SNAPSHOT` with text, and
  `output/<thread-id>/evidence.jsonl` non-empty.
- UI proof: `.event-row` count > 0 while running, `article.final-answer` present afterwards,
  full-page screenshot, and the captured DOM text of the report.
- Side-effect proof: read `evidence.jsonl` and compare amounts/percentages against the report.
- Record the feature ID, surface (API or UI), run id, and thread id with every artifact under
  `.context/verify/`.
- If a precondition fails (no LLM key, no seeded category cards, proxy not wired), report the
  failed precondition and the command. Do not substitute a different path and call it verified.

## Features

- [Chat run and report](./chat-run.md) — submit a selection request, watch the live trace, get a report.
- [Evidence chain](./evidence-chain.md) — every decision number carries method, source, confidence.
- [Resume and replay](./resume-replay.md) — reconnect or reload and get the same events, no gaps.
- [Cancel a run](./cancel-run.md) — stop a running selection and observe the cancelled terminal state.
