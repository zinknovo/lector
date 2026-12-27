"""Explicit-state model check of the probe protocol in app/agent/breaker.py.

Every action below calls the real ToolCircuitBreaker methods; nothing is re-implemented.
The search enumerates all interleavings of three concurrent tool calls, their results,
releases, and clock ticks, up to the stated bounds, and reports the first trace that breaks
a promised property.

Run from the repo root:

    uv run python .cursor/skills/verify-circuit-breaker/check_breaker.py

Exit codes: 0 = every property held inside the bounds; 1 = a counterexample was found.
"""

from __future__ import annotations

import sys
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from app.agent.breaker import (
        Permit,
        Refused,
        ToolCircuitBreaker,
        _CircuitState,
    )
except ImportError:  # 这个检查器只匹配票据版 API；旧 checkout 仍然合法
    raise SystemExit(
        "breaker.py 还没有票据版 API（Permit / Refused）。\n"
        "这个检查器对应 fix/breaker-single-probe；在旧 checkout 上运行它没有意义。"
    )

SESSION = "check-session"
TOOL = "check-tool"
THRESHOLD = 2          # breaker.py: consecutive failures before Open
COOLDOWN = 2.0         # breaker.py: cooldown before the single probe
WORKERS = 3            # bound: concurrent tool calls in one session
MAX_DEPTH = 18         # bound: actions in one trace
CLOCK_LIMIT = 24.0     # bound: virtual clock horizon

PROPERTIES = {
    "P1": "at most one half-open probe is outstanding per (session, tool)",
    "P2": "a result from a call admitted before a re-open cannot close the circuit",
    "P3": "while Open and the cooldown has not elapsed, allow() returns Refused",
    "P4": "release never closes the circuit, frees the probe slot, and leaves "
          "unrelated permits alone",
    "P5": "a permit from a superseded generation leaves the state unchanged",
}


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@dataclass(frozen=True)
class Worker:
    permit: Permit | None = None


@dataclass(frozen=True)
class Node:
    workers: tuple[Worker, ...]
    now: float
    failures: int
    opened_at: float | None
    epoch: int
    probe: Permit | None


def breaker_for(node: Node) -> ToolCircuitBreaker:
    clock = FakeClock()
    clock.now = node.now
    breaker = ToolCircuitBreaker(
        threshold=THRESHOLD, cooldown_seconds=COOLDOWN, clock=clock
    )
    breaker._epoch = node.epoch
    breaker._states[(SESSION, TOOL)] = _CircuitState(
        failures=node.failures,
        opened_at=node.opened_at,
        epoch=node.epoch,
        probe=node.probe,
    )
    return breaker


def node_of(breaker: ToolCircuitBreaker, node: Node, **overrides: object) -> Node:
    state = breaker._states.get((SESSION, TOOL), _CircuitState())
    values: dict[str, object] = {
        "workers": node.workers,
        "now": breaker._clock(),  # type: ignore[operator]
        "failures": state.failures,
        "opened_at": state.opened_at,
        "epoch": state.epoch,
        "probe": state.probe,
    }
    values.update(overrides)
    return Node(**values)  # type: ignore[arg-type]


def state_fields(node: Node) -> tuple[object, ...]:
    return (node.failures, node.opened_at, node.epoch, node.probe)


def check_p1(node: Node) -> str | None:
    probes = [
        index
        for index, worker in enumerate(node.workers)
        if worker.permit is not None and worker.permit.probe
    ]
    if len(probes) > 1:
        return (
            f"{PROPERTIES['P1']} — workers {probes} each hold a probe permit; "
            "allow() admitted a second probe while the slot was occupied."
        )
    return None


def check_p3(node: Node) -> str | None:
    if node.opened_at is None or node.now - node.opened_at >= COOLDOWN:
        return None
    admission = breaker_for(node).allow(SESSION, TOOL)
    if isinstance(admission, Permit):
        return (
            f"{PROPERTIES['P3']} — allow() admitted a call "
            f"{node.now - node.opened_at:.1f}s into a {COOLDOWN:.0f}s cooldown."
        )
    return None


def successors(node: Node, prop: str) -> list[tuple[str, Node, str | None]]:
    """Yield (action label, next node, violation of ``prop`` caused by this action)."""
    moves: list[tuple[str, Node, str | None]] = []

    # -- allow(w): a tool call enters the middleware (harness.py _run_tool) ------
    for index, worker in enumerate(node.workers):
        if worker.permit is not None:
            continue
        breaker = breaker_for(node)
        admission = breaker.allow(SESSION, TOOL)
        if isinstance(admission, Refused):
            continue
        workers = list(node.workers)
        workers[index] = Worker(permit=admission)
        kind = "half-open probe" if admission.probe else "closed call"
        moves.append(
            (
                f"worker {index}: allow() -> {kind} (epoch {admission.epoch})",
                node_of(breaker, node, workers=tuple(workers)),
                None,
            )
        )

    # -- record(w, outcome): the handler returned (harness.py _run_tool tail) ----
    for index, worker in enumerate(node.workers):
        permit = worker.permit
        if permit is None:
            continue
        for success in (True, False):
            recording = breaker_for(node)
            stale = permit.epoch != node.epoch
            change = recording.record(permit, success=success)
            workers = list(node.workers)
            workers[index] = Worker()
            after = node_of(recording, node, workers=tuple(workers))
            kind = "probe" if permit.probe else "closed call"
            label = (
                f"worker {index} ({kind}, epoch {permit.epoch}): "
                f"record(success={success}) -> {change!r}"
            )
            violation = None
            if prop == "P2" and stale and change == "closed":
                violation = (
                    f"{PROPERTIES['P2']} — worker {index}'s call was admitted at "
                    f"epoch {permit.epoch}, the circuit moved on to epoch "
                    f"{node.epoch}, yet its success closed the circuit."
                )
            elif prop == "P5" and stale and (
                change is not None or state_fields(after) != state_fields(node)
            ):
                violation = (
                    f"{PROPERTIES['P5']} — worker {index}'s permit from epoch "
                    f"{permit.epoch} still changed the state at epoch "
                    f"{node.epoch} (returned {change!r})."
                )
            moves.append((label, after, violation))

    # -- release(w): the call produced no result (exception or cancellation) -----
    for index, worker in enumerate(node.workers):
        permit = worker.permit
        if permit is None:
            continue
        releasing = breaker_for(node)
        live_probe = permit.probe and node.probe == permit
        releasing.release(permit)
        workers = list(node.workers)
        workers[index] = Worker()
        after = node_of(releasing, node, workers=tuple(workers))
        violation = None
        if prop == "P4" and live_probe and after.opened_at is None:
            violation = (
                f"{PROPERTIES['P4']} — releasing the live probe closed the circuit."
            )
        elif prop == "P4" and live_probe and after.probe is not None:
            violation = (
                f"{PROPERTIES['P4']} — releasing the live probe left the slot "
                "occupied, so no later call can probe."
            )
        elif prop == "P4" and not live_probe and (
            state_fields(after) != state_fields(node)
        ):
            violation = (
                f"{PROPERTIES['P4']} — releasing a permit that did not hold the "
                "probe slot changed the circuit state."
            )
        moves.append((f"worker {index}: release(permit)", after, violation))

    # -- tick: time passes while calls are in flight -----------------------------
    for delta in (1.0, COOLDOWN):
        if node.now + delta <= CLOCK_LIMIT:
            moves.append(
                (
                    f"clock += {delta:g}s",
                    replace(node, now=node.now + delta),
                    None,
                )
            )

    return moves


def explore(prop: str) -> tuple[list[str] | None, str | None, int]:
    start = Node(
        workers=tuple(Worker() for _ in range(WORKERS)),
        now=0.0,
        failures=0,
        opened_at=None,
        epoch=0,
        probe=None,
    )
    queue: deque[tuple[Node, list[str]]] = deque([(start, [])])
    seen: set[Node] = {start}
    explored = 0
    state_checks = {"P1": [check_p1], "P3": [check_p3]}.get(prop, [])

    while queue:
        node, trace = queue.popleft()
        explored += 1

        for test in state_checks:
            violation = test(node)
            if violation is not None:
                return trace, violation, explored

        if len(trace) >= MAX_DEPTH:
            continue

        for label, nxt, violation in successors(node, prop):
            if violation is not None:
                return trace + [label], violation, explored
            if nxt in seen:
                continue
            seen.add(nxt)
            queue.append((nxt, trace + [label]))

    return None, None, explored


def main() -> int:
    failures = 0
    for prop in ("P1", "P2", "P3", "P4", "P5"):
        trace, violation, explored = explore(prop)
        if violation is None:
            print(
                f"PASS  {prop}: {PROPERTIES[prop]} "
                f"({explored} reachable states, {WORKERS} workers, depth {MAX_DEPTH}, "
                f"clock <= {CLOCK_LIMIT:g}s)."
            )
            continue

        failures += 1
        print(f"\nFAIL  {prop}: {PROPERTIES[prop]}")
        print("\n      counterexample:")
        for step, label in enumerate(trace, 1):
            print(f"      {step:2d}. {label}")
        print(f"\n      {violation}\n")

    if failures:
        print(f"{failures} of {len(PROPERTIES)} properties have counterexamples.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
