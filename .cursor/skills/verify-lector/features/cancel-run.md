# Cancel a run

While a selection is running the user can stop it. Cancelling must end the run honestly: the task
is cancelled, the stream gets a terminal error, and no report is presented as a finished selection.

## Sub-features

- `cancel/ui` — `取消任务` replaces `发送` while running; clicking it aborts the stream and posts cancel.
- `cancel/api` — `POST /ag-ui/runs/{run_id}/cancel` returns the new status.
- `cancel/terminal` — the SSE stream ends with `RUN_ERROR` (code `CANCELLED`), and activity rows
  close as `cancelled` rather than staying `running`.
- `cancel/guard` — cancelling an already finished run is a no-op that returns its real status.

## How to get to it (user POV)

- Browser: start a run, then click `取消任务` in the query panel.
- API: `POST /ag-ui/runs/<run-id>/cancel`.

## Driving it with curl and the browser tools

Preconditions: one run in progress (`取消任务` visible, `GET /ag-ui/runs/<run-id>` says `running`).

- UI cancel: click the `取消任务` button → within ~2s the query panel returns to `发送`, the
  textbox is enabled, and an error banner (`role="alert"`) appears with the cancellation text.
- UI terminal: `.event-row` no longer grows, and no `article.final-answer` appears for this run.
- API cancel: `curl -s -X POST http://127.0.0.1:8000/ag-ui/runs/<run-id>/cancel` →
  `{"runId":"...","status":"cancelled"}`.
- Stream terminal: on the original SSE transcript, the last event is `RUN_ERROR` and its `code`
  is `CANCELLED`; the persisted JSONL ends the same way.
- Guard: cancel again → status stays `cancelled` (or `completed` if the run finished first);
  a 404 means the run id never existed.

## Gotchas

- The frontend aborts the local stream and posts cancel; the server-side task is cancelled in the
  same call. If only the stream dies (network), the run keeps going — that is resume, not cancel.
- Cancelling during a tool call can take a few seconds to unwind; poll for the button state before
  calling it a failure.
- A cancelled run may already have written `evidence.jsonl` rows. Do not reuse its thread directory
  as proof of a completed selection.
- Cancel on an unknown run id is 404; on a completed run it returns `completed`, not an error.
