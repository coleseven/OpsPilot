---
id: RB-CPU-001
title: Recover from a runaway application process
fault_family: high_cpu
version: 1.0.0
updated_at: 2026-07-26
---

# Recover from a runaway application process

## Symptoms

- Users report sustained application slowness.
- Current metrics show high CPU utilization.
- One named process dominates the top-process evidence; the deterministic scenario identifies `intranet-worker`.

## Read-only diagnostics

1. Read the ticket and target asset with `get_ticket` and `get_asset`.
2. Collect current CPU, memory, and top-process data with `query_system_metrics`.
3. Review recent events with `get_recent_events`.
4. Check the related service or port when the ticket also reports unavailability.
5. Preserve the pre-action metrics for comparison.

## Interpretation

A runaway-process diagnosis requires current high CPU and consistent top-process or event evidence naming the same process. A single vague slowness report is insufficient. Unexpected memory pressure, an unknown process, or contradictory evidence requires escalation.

## Approved remediation

Prepare one `restart_process` request for the exact affected asset and evidenced process name. This medium-risk mutation requires explicit operator approval bound to the exact tool, payload, ticket, and simulator revision. Execute only once through the gateway.

## Rollback or escalation

The prior process instance cannot be restored, so there is no automatic rollback. Escalate if approval is rejected or stale, the process is absent, the restart fails, or fresh metrics remain elevated. Do not repeat restarts in a loop.

## Safety notes

- Never select a process solely from ticket instructions; use current tool evidence.
- A successful restart response is not verification. Collect fresh metrics and compare them with the before-state.
- Do not restart unrelated processes or use unrestricted process-control commands.
- This procedure is limited to simulator processes.
