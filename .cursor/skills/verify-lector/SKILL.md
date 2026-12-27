---
name: verify-lector
description: Drive the Lector e-commerce selection agent the way a user does — FastAPI AG-UI server plus the React UI — and capture proof that a run produced a decision, its evidence chain, and a rendered report. Use when proving a change to the agent loop, tools, /ag-ui SSE transport, or frontend; or when reproducing a user-visible selection bug.
---

# Verify Lector

Lector is one repo, two surfaces: the React UI (the user path) and the FastAPI `/ag-ui` SSE API
(the same path without a browser). A proof means one real run of the LLM agent produced tool
calls, a `MESSAGES_SNAPSHOT` report, and an `evidence.jsonl` chain that supports the numbers in
that report. Tests (`uv run pytest`) are not this proof; they never call the model.

## Launch

Prerequisite: `.env` at the repo root with `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL_NAME`.
The LLM call is always real. For product data, `USE_MOCK=true` only affects factory-based callers
(`app/data/factory.py`): `product_scraper` and `item_search` with `platform="amazon"` instantiate
`ApifyAmazonDataSource` directly (`app/tools/product_scraper.py:24`, `app/agent/item_search.py:56`),
so they still need a working `APIFY_API_TOKEN` and can fail with `RUN_ERROR` when the actor fails.
To keep a proof offline and deterministic, say so in the query — "用 mock 数据源（platform=mock）" —
and check the tool args in the trace. Without a Mongo instance, category cards and seller
preferences degrade silently.

```bash
# 1. API (port 8000 is what the frontend proxy defaults to)
USE_MOCK=true uv run uvicorn app.api.server:app --host 127.0.0.1 --port 8000

# 2. Frontend: production build, not the Vite dev server (see Gotchas)
pnpm --dir frontend build
pnpm --dir frontend exec vite preview --port 4173 --strictPort
```

Ready means usable: `GET /openapi.json` returns 200 with title `Lector Agent API`, and
`http://127.0.0.1:4173/` serves the app with `Lector 电商选品 Agent` in the document.
A run then takes **3–7 minutes** (`MAIN_AGENT_TIMEOUT_SEC=600`); readiness is not completion.

Teardown: kill the exact PIDs you started (the uvicorn process and the vite preview process),
never by process name.

## Doctor

Run this first whenever anything looks off. Read-only.

```bash
curl -s -o /dev/null -w 'api %{http_code}\n' http://127.0.0.1:8000/openapi.json
curl -s http://127.0.0.1:8000/openapi.json \
  | python3 -c "import json,sys; print('title', json.load(sys.stdin)['info']['title'])"
lsof -nP -iTCP:8000 -sTCP:LISTEN | tail -n +2      # who owns the port
curl -s http://127.0.0.1:4173/ | grep -o '<title>[^<]*</title>'
curl -s http://127.0.0.1:4173/ag-ui/runs/doctor-probe | head -c 80   # {"detail":"..."} = proxy wired
```

If the proxy probe returns HTML instead of JSON, the preview server is up but not proxying
`/ag-ui`; the app will start runs that never render.

## Drive

### API (fast, scriptable — use this for agent/tool changes)

```bash
uv run python .cursor/skills/verify-lector/agui_run.py \
  --query "美国站卖厨房小工具，中国货源，目标毛利 30%，给一个候选商品和简要理由"
```

The helper POSTs `/ag-ui/run`, saves the raw SSE stream to `.context/verify/<run-id>.sse.txt`,
reconnects with `after=<seq>` if the stream drops, and writes `<run-id>.summary.json`. Exit 0
means `RUN_FINISHED` was seen.

The request body needs `threadId`, `runId`, `messages`, `tools: []`, `context: []`
(omitting `tools`/`context` returns 422). `runId` must be unique forever; reusing one returns 409.
Reusing `threadId` continues that session's checkpoint — that is the follow-up-question path.

### UI (the user path — use this for frontend/render changes)

Use the browser tools. Stable handles:

- textarea by role `textbox`, accessible name `选品需求`
- submit button `发送`; while running it becomes `取消任务`; `新会话` appears after the first run
- trace rows: `.event-row` inside the `执行过程` region (rendered from `EventStream`)
- result: `<article class="final-answer">` containing an `h2` named `选品报告`

Poll with `Runtime.evaluate` instead of guessing:

```js
({rows: document.querySelectorAll('.event-row').length,
  running: document.body.innerText.includes('取消任务'),
  report: !!document.querySelector('.final-answer')})
```

Start the run only when `rows === 0` and `report === false`. Then fill, click `发送`, and poll
every 10–15s until `running === false`. `rows > 0` within 30s is the first proof the SSE path
renders; wait for `report === true` for the full proof. Screenshot with `fullPage: true`.

If the browser tool reports `Element reference is stale` immediately after a fresh snapshot, fall
back to `Runtime.evaluate`: set the textarea through React's value setter and dispatch an `input`
event, then click the button whose text is `发送`. Refs go stale after every re-render; do not
retry the same ref more than once.

## Evidence

Write artifacts to `.context/verify/<run-id>/` (or the flat files the helper writes):

| artifact | proves |
|---|---|
| `<run-id>.sse.txt` | the event stream: `RUN_STARTED` → `TOOL_CALL_*` → `MESSAGES_SNAPSHOT` → `RUN_FINISHED` |
| `<run-id>.summary.json` | run id, thread id, event counts, tool names, final answer head |
| `output/<thread-id>/evidence.jsonl` | the decision's evidence chain (method, source, confidence) |
| `output/<thread-id>/agui/<run-id>.jsonl` | the persisted run log, replayable after restart |
| screenshot + captured DOM text | the user actually saw the trace and the report |

Proof standards:

- Exercise the real path: POST `/ag-ui/run` or the form, not `run_agent_scoped` directly.
- A run is only proven when `RUN_FINISHED` has a `MESSAGES_SNAPSHOT` before it and the report
  text is non-empty. A 200 with `RUN_ERROR` is a failure, and so is `[error] ...` inside a tool
  result that the report ignored.
- Verify side effects, not just the screen: `evidence.jsonl` must be non-empty, and amounts in
  the report must appear in `selection_decision` or the evidence store. The `report_number_check`
  / `unverified_numbers` event is a failure signal, not decoration.
- For UI proofs, capture the trace **while** running (rows > 0) and the final report afterwards.
  A finished report alone does not prove the live stream works.

## Cleanup

```bash
kill <uvicorn-pid> <vite-preview-pid>          # the PIDs you started
cp -r output/<thread-id> .context/verify/<run-id>/output/   # keep evidence first
rm -rf output/<thread-id> uploaded/<thread-id>
```

Delete only thread ids this verification created. Keep `.context/verify/` — evidence outlives
teardown.

**Do not double-drive.** The stack binds fixed ports, and the Vite proxy target comes from
`frontend/.env.local` (absent → `http://127.0.0.1:8000`). If something already owns 8000/4173,
use it only if the doctor passes and it is yours; otherwise stop and report rather than killing it.

## Helpers

- `.cursor/skills/verify-lector/agui_run.py` — the API drive above; stdlib only.
- Feature map: `.cursor/skills/verify-lector/features/README.md`.

## Known findings (2026-10-19, not fixed)

- **Apify is still in the path.** `USE_MOCK=true` does not stop `product_scraper`/`item_search`
  from using `platform="amazon"`; the model chooses that itself. An Apify actor failure surfaces as
  `RUN_ERROR` code `internal_error` with the actor message (observed 2026-10-19:
  "Apify Actor automation-lab/amazon-scraper failed for query 'meat chopper hamburger smasher'").
  That is an external failure, not an app bug; ask for `platform=mock` to verify offline.
- **Dev-server UI renders no events.** With `pnpm --dir frontend dev`, `useLectorTask`'s effect
  cleanup sets `mountedRef=false`; React StrictMode's dev double-invoke leaves it false forever,
  so `pushEvent`/`setFinalAnswer` are suppressed. The run executes server-side and the UI shows
  only "运行中". Use the production build (`vite preview`) for UI proofs. `frontend/src/hooks/useLectorTask.ts`.
- `ToolCircuitBreaker` allows more than one half-open probe under concurrent tool calls; see
  `.cursor/skills/verify-circuit-breaker/`.
