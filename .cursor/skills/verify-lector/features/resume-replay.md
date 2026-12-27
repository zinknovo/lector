# Resume and replay

A dropped SSE connection, a page reload, or a server restart does not lose the run: events are
persisted per sequence number and can be read again from any cursor, without re-running the model.

## Sub-features

- `resume/api-cursor` — `GET /ag-ui/runs/{run_id}/events?after=N` streams every event with seq > N.
- `resume/last-event-id` — `Last-Event-ID: {run_id}:{seq}` on the same route resumes from that cursor.
- `resume/ui-reload` — reloading the page replays the stored run (key `lector.active-run` in
  sessionStorage) instead of starting a new one.
- `resume/after-restart` — a run with no terminal event is labelled `interrupted` on read-back,
  and already-received content is still replayable (the derived marker is not persisted).

## How to get to it (user POV)

- API: reconnect to `/ag-ui/runs/<run-id>/events?after=<last seq you saw>`.
- Browser: refresh the tab while a run is active or after it finished.

## Driving it with curl and the browser tools

Preconditions: a run id with a persisted log at `output/<thread-id>/agui/<run-id>.jsonl`.

- Cursor replay: `curl -sN "http://127.0.0.1:8000/ag-ui/runs/<run-id>/events?after=199" | grep '^id:'`
  → first id is `<run-id>:200`, then consecutive ids up to `lastSeq`, then the connection closes.
- Header cursor: same URL with `-H 'Last-Event-ID: <run-id>:199'` → identical first id; a header
  for a different run returns 409.
- No duplicates: pipe ids through `sort | uniq -d` → empty.
- Bad cursor: `after=-1` → 422; unknown run id → 404.
- UI reload: while running, run `sessionStorage.getItem('lector.active-run')` (or just refresh),
  then poll `.event-row` count → it returns to the previously seen count and keeps growing.
- UI after reload: the report reappears without a new run id in `output/<thread-id>/agui/`.

## Gotchas

- The log lives in process memory as well as on disk; the cursor is the SSE `id:` field, not an
  event type. Off-by-one means the resumed view silently drops or repeats the boundary event.
- Reusing `threadId` continues the session; reusing `runId` is a 409. Resume uses the run id.
- `GET /ag-ui/runs/<run-id>` returns `{runId, threadId, status, lastSeq}` and is the cheapest
  doctor check for "is this run done, and where does the log end?".
- A run that never emitted a terminal event is `interrupted`, not `completed`. Do not report it
  as a successful selection just because the report text was partially rendered before the drop.
