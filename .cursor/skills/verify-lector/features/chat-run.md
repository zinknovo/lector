# Chat run and report

A seller submits one selection request and the agent runs the full chain — discovery, candidate
search, pricing/procurement evidence, decision — then renders a report in the same page.

## Sub-features

- `chat-run/submit` — submit a query from the form or POST `/ag-ui/run`.
- `chat-run/trace` — the live trace lists tool starts and completions while the run is active.
- `chat-run/report` — a `选品报告` article appears with the final text.
- `chat-run/follow-up` — a second query in the same page session reuses the thread and its checkpoint.

## How to get to it (user POV)

- Browser: open `http://127.0.0.1:4173/`, type in `选品需求`, press `发送`.
- API: `POST /ag-ui/run` with a `RunAgentInput` body; stream the response.
- Follow-up: after a report, replace the text and press `发送` again without pressing `新会话`.

## Driving it with the API helper and browser tools

Preconditions: doctor passes; `USE_MOCK=true`; UI idle (`rows === 0`); no existing thread for this run.

- Submit (API): `uv run python .cursor/skills/verify-lector/agui_run.py --query "美国站卖厨房小工具，中国货源，目标毛利 30%，给一个候选商品和简要理由"`
  → exit 0, summary lists `RUN_FINISHED` and tool names such as `planner`, `market_trend_research`, `product_scraper`.
- Trace (API): `grep -c 'TOOL_CALL_START' .context/verify/<run-id>.sse.txt` → ≥ 1, and both
  `TOOL_CALL_START` and `TOOL_CALL_END` are present.
- Report (API): read `finalAnswer` in `<run-id>.summary.json` → non-empty; the raw stream contains
  a `MESSAGES_SNAPSHOT` with a final `assistant` message.
- Submit (UI): fill the `选品需求` textbox, click `发送` → the button becomes `取消任务` and the
  textbox becomes disabled.
- Trace (UI): poll `document.querySelectorAll('.event-row').length` → becomes > 0 within 30s and
  includes a `工具开始` row for `planner`.
- Report (UI): poll until `document.querySelector('.final-answer')` exists and the page has no
  `取消任务` button → `h2` text is `选品报告`; capture a full-page screenshot and the article text.
- Follow-up (UI): type a refinement and click `发送` again → the trace resets, the run id changes,
  and `会话` shows the same 8-character thread prefix as before.

## Gotchas

- The Vite **dev** server renders no trace or report (StrictMode + `mountedRef`); a run started
  there looks alive but stays empty. Use the production build served by `vite preview`.
- `MAIN_AGENT_TIMEOUT_SEC=600` caps a run at 10 minutes. A helper timeout is not a bug; the run
  keeps going server-side and can be read with `GET /ag-ui/runs/<run-id>/events?after=<seq>`.
- With `USE_MOCK=false` (the checked-in `.env`), `product_scraper` calls Apify: slower, paid, and
  dependent on an external account. `USE_MOCK=true` does not change that when the model passes
  `platform="amazon"` — the tool instantiates Apify directly. An Apify actor failure ends the run
  with `RUN_ERROR` (`internal_error`); that is external, not an app regression.
- Reusing a `runId` returns 409; reusing a `threadId` deliberately continues the session.
- The report can be rendered while `RUN_FINISHED` is still in flight; wait for a stable state
  (no cancel button) before declaring the run complete.
