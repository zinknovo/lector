#!/usr/bin/env python3
"""Drive one Lector AG-UI run and save the raw event stream as verification evidence.

The API streams SSE independently of the HTTP request, so a dropped connection is not a
failed run: this helper reconnects with ``after=<last seq>`` until the run reaches a
terminal event or the timeout expires.

    uv run python .cursor/skills/verify-lector/agui_run.py \
        --query "美国站卖厨房小工具，中国货源，目标毛利 30%，给一个候选"

Writes ``<evidence-dir>/<run-id>.sse.txt`` (raw frames) and ``<run-id>.summary.json``.
Exit codes: 0 = RUN_FINISHED seen; 1 = RUN_ERROR or timeout without a terminal event.
"""

from __future__ import annotations

import argparse
import json
import socket
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

TERMINAL = {"RUN_FINISHED", "RUN_ERROR"}


def post_run(api: str, thread_id: str, run_id: str, query: str):
    body = json.dumps(
        {
            "threadId": thread_id,
            "runId": run_id,
            "messages": [{"id": f"m-{run_id}", "role": "user", "content": query}],
            "tools": [],
            "context": [],
            "forwardedProps": {"userId": "verify"},
        }
    ).encode()
    request = urllib.request.Request(
        f"{api}/ag-ui/run",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    return urllib.request.urlopen(request, timeout=30)


def get_events(api: str, run_id: str, after: int):
    request = urllib.request.Request(
        f"{api}/ag-ui/runs/{run_id}/events?after={after}",
        headers={"Accept": "text/event-stream"},
    )
    return urllib.request.urlopen(request, timeout=30)


def read_frames(response, handle, deadline: float) -> tuple[int, bool]:
    """Consume SSE frames until the response ends or the deadline passes."""
    last_seq = 0
    terminal = False
    for raw in response:
        if time.time() > deadline:
            break
        line = raw.decode("utf-8", errors="replace").rstrip("\n")
        handle.write(line + "\n")
        if line.startswith("id: "):
            last_seq = int(line.rsplit(":", 1)[1])
        elif line.startswith("data: "):
            try:
                event = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            if event.get("type") in TERMINAL:
                terminal = True
    return last_seq, terminal


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--thread-id", default=None, help="reuse a thread to continue a session")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--evidence-dir", type=Path, default=Path(".context/verify"))
    parser.add_argument("--timeout", type=float, default=480.0)
    args = parser.parse_args()

    run_id = args.run_id or f"verify-{uuid.uuid4().hex[:12]}"
    thread_id = args.thread_id or f"verify-thread-{uuid.uuid4().hex[:12]}"
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    raw_path = args.evidence_dir / f"{run_id}.sse.txt"
    deadline = time.time() + args.timeout

    last_seq = 0
    terminal = False
    with raw_path.open("w", encoding="utf-8") as handle:
        try:
            last_seq, terminal = read_frames(post_run(args.api, thread_id, run_id, args.query), handle, deadline)
            while not terminal and time.time() < deadline:
                last_seq, terminal = read_frames(get_events(args.api, run_id, last_seq), handle, deadline)
                if not terminal:
                    time.sleep(0.5)
        except urllib.error.HTTPError as error:
            print(f"HTTP {error.code}: {error.read().decode(errors='replace')[:400]}")
            return 1
        except (socket.timeout, TimeoutError, ConnectionError) as error:
            if not terminal:
                print(f"stream ended early ({error!r}); run id {run_id} is still replayable")
                return 1

    text = raw_path.read_text(encoding="utf-8").splitlines()
    types: dict[str, int] = {}
    tools: list[str] = []
    for line in text:
        if not line.startswith("data: "):
            continue
        try:
            event = json.loads(line[6:])
        except json.JSONDecodeError:
            continue
        kind = str(event.get("type", ""))
        types[kind] = types.get(kind, 0) + 1
        if kind == "TOOL_CALL_START":
            tools.append(str(event.get("toolCallName", "")))
    final = ""
    for line in reversed(text):
        if line.startswith("data: "):
            try:
                event = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            if event.get("type") == "MESSAGES_SNAPSHOT":
                final = str(event.get("messages", [{}])[-1].get("content", ""))[:2000]
                break

    summary = {
        "runId": run_id,
        "threadId": thread_id,
        "raw": str(raw_path),
        "lastSeq": last_seq,
        "terminal": terminal,
        "eventCounts": types,
        "toolCalls": tools,
        "finalAnswer": final,
        "next": f"GET {args.api}/ag-ui/runs/{run_id}/events?after={last_seq}",
    }
    (args.evidence_dir / f"{run_id}.summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if terminal and types.get("RUN_FINISHED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
