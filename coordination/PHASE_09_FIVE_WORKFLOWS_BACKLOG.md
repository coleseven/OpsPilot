# Phase 9 - Five Deterministic Local Workflows

## Objective

Extend the existing safety architecture across exactly five simulator fault
families without adding model calls, real infrastructure, or claims unsupported
by reproducible evidence.

## Completed scope

### Workflow service

- Closed `FaultFamily` vocabulary for stale DNS, stopped SQL, disk exhaustion,
  high CPU, and unreachable DNS service.
- One explicit deterministic strategy per family.
- Trusted ticket category/affected-asset routing; request bodies cannot select
  policy, tool, target, approval, or payload.
- Bounded read-only diagnostics plus the relevant cited runbook before
  diagnosis.
- Exact server-issued approval request with canonical payload digest, simulator
  revision, risk, and required reviewer level.
- Single approved state change followed by fresh, coherent, policy-specific
  verification.
- Safe escalation for missing evidence, mismatched targets, stale approvals,
  write failures, and inconclusive verification.

### API and frontend

- Canonical ticket-scoped prepare, get, complete, and audit endpoints.
- Hidden stale-DNS compatibility aliases for existing clients.
- Five-ticket dashboard and dynamic incident routes.
- Generic evidence, runbook, plan, and server-issued approval-payload
  presentation without hardcoded DNS write controls.
- Ticket-selectable audit view.
- Read-only fixture coverage for every family.
- Connected HTTP errors remain explicit; only transport unavailability selects
  fixture mode.
- Failed approval/rejection calls never trigger completion.

### Evaluation predicate hardening

- Disk claims require the expected asset, root-mount usage at or above 95%, and
  a correlated disk-exhaustion event with matching mount and threshold.
- High-CPU claims require the expected asset, CPU at or above 90%, the named
  `intranet-worker`, and a correlated high-CPU event for that process.
- The independent scorer mirrors those predicates.

## Explicitly deferred

- Rehydrating complete workflow evidence, exact pending payload, strategy
  state, and verification context from PostgreSQL.
- Transactional durable workflow/approval/tool-audit composition. Database mode
  continues to return `503` for workflow routes.
- Any connection to real hosts, DNS, services, disks, processes, or production
  infrastructure.
- Concrete subscription-authenticated model adapters and model-level
  evaluation.
- Public backend deployment or production-readiness claim.
- New Phase 9 end-to-end benchmark results.

## Evaluation boundary

Phase 6 remains a separate deterministic diagnosis-only artifact. Its published
24/100 fault-family accuracy and 8/100 independently supported-claim result
remain unchanged. The scorer implementation is stricter, but the committed
artifact was not rerun; no remediation success, verification success,
false-resolution, or overall workflow-success rate is reported.

## Exit status

The five local in-memory workflows, canonical API surface, and all-five browser
views are implemented. Exact approval and fresh verification boundaries remain
application-enforced. Durable database execution and live infrastructure are
honest blockers, not completed features.
