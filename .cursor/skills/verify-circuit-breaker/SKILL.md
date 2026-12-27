---
name: verify-circuit-breaker
description: Formally check Lector's per-tool circuit breaker (app/agent/breaker.py) — one half-open probe at a time, no superseded result changing state, no calls during cooldown, and a released probe restarting the cooldown — by exhaustively exploring interleavings of concurrent tool calls against the real class. Use whenever breaker.py or HarnessMiddleware._run_tool changes.
---

# Verify the tool circuit breaker

**Property:** after the cooldown, the breaker lets exactly **one** half-open probe through, a probe
that fails re-opens the circuit until a later probe succeeds, and a result that belongs to a
previous generation of the circuit changes nothing.

**Harm if broken:** a tool that is already failing gets several simultaneous retries instead of one
probe, or a result from a call that started before the failure closes the newly re-opened circuit,
so the guardrail stops protecting the model from a dead dependency.

Current status: **P1 to P5 pass** on the fixed breaker (`fix(breaker): attribute results with
permits`). Before that fix, P1 and P2 failed; the traces are in the git history of this file's
first version.

## Tool and why

An explicit-state model checker written in Python (`check_breaker.py`) that **calls the real
`ToolCircuitBreaker`** — `allow()`, `record()`, and `release()` are the shipped methods, not a
transcription. For a state machine this small, this beats a TLA+ spec: no install, no model/code
drift, and a counterexample is a runnable trace over the actual class. The clock is virtual, so
cooldown timing is explored deterministically.

Scope: one `(session, tool)` pair, **three** concurrent callers, traces up to **18** actions,
virtual clock up to **24s**, threshold 2, cooldown 2s. Time advances only by the model's `tick`
actions. Not covered: asyncio scheduling, real thread interleavings, other sessions' isolation,
middleware behaviour outside the breaker, or LangGraph's actual fan-out policy. Only that
concurrency is possible is assumed, which it is: `HarnessMiddleware._run_tool` awaits the handler
after `allow()`.

## Run it

```bash
uv run python .cursor/skills/verify-circuit-breaker/check_breaker.py; echo "exit=$?"
```

Exit 0 = every property holds inside the bounds. Exit 1 = at least one counterexample; each one is
printed as a numbered sequence of `allow()` / `record(success=...)` / `release()` calls plus clock
ticks. The current run reaches 15,132 states per property.

The checker imports `Permit` and `Refused`, so it only runs against the fixed breaker. On a
checkout that still has the boolean `probing` API it exits with a message saying so instead of
tracing an `ImportError`.

Reading a trace: every line names the worker and the transition, for example
`clock += 2s`, `worker 1: allow() -> Permit (probe, epoch 3)`,
`worker 0 (closed call): record(success=False) -> 'opened'`. Every label maps to one real method
call.

## Properties

- **P1** at most one half-open probe is outstanding per `(session, tool)`.
- **P2** a result from a call admitted before a re-open cannot close the circuit.
- **P3** while Open and the cooldown has not elapsed, `allow()` returns `Refused`.
- **P4** releasing a probe never closes the circuit and restarts the cooldown.
- **P5** a permit from a superseded generation leaves the state unchanged.

## Keeping it honest

- **A scratch break must fail the check.** Three measured sabotages on the fixed code, each
  restored afterwards:
  - delete the `state.probe is not None` refusal in `allow()`: P1 fails with two probe permits;
  - delete the `permit.epoch != state.epoch` guard in `record()`: P5 fails;
  - make `release()` set `opened_at = None`: P4 fails.
- **One case the checker does not model.** A released permit's late result is covered by
  `tests/test_breaker.py::test_released_probe_cannot_settle_the_next_probe`, not by this search,
  because the modelled call ends when it is released. If you change `release`, run both.
- **Re-run when:** `app/agent/breaker.py` changes, `_run_tool` changes how it calls
  `allow`/`record`/`release`, or tool calls stop being concurrent. If `_CircuitState` gains or
  loses fields, update `Node` and `node_of()` to match.
- **If the intended behaviour changes** (for example several probes per cooldown become
  acceptable), change the property text and the check together. Do not delete a check to get green.
- A failure is a finding. Do not weaken the property or the bounds to make it pass.

## Related

- `.cursor/skills/verify-lector/` proves the end-to-end selection path. This skill proves only the
  breaker state machine.
