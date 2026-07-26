# Phase 03 Backlog — Deterministic Agent Workflow

## Objective

Implement one complete, inspectable incident workflow over the existing
simulator and tool gateway. Keep model providers optional: deterministic
operation is the acceptance path for tests and local demos.

## Status — completed 2026-07-26

The explicit state machine, durable workflow history, authenticated approval
boundary, strict workflow artifacts, bounded investigation, and complete
stale-DNS scenario are implemented and covered by positive and negative tests.
No runtime model provider or paid model API is required.

## Workstreams

### Explicit state machine

- Define allowed ticket transitions and safe escalation/failure paths.
- Require an expected revision for every transition.
- Emit immutable, ordered transition evidence.
- Reject illegal or stale transitions with typed errors.

### Workflow artifacts

- Add strict triage and evidence contracts.
- Keep diagnosis, remediation plan, and verification evidence-bound.
- Set bounded diagnostic/tool-call limits.
- Treat ticket text and future model output as untrusted data.

### Human approval boundary

- Expose approval lookup, approval, and rejection endpoints.
- Derive approver identity and level from server-side authentication.
- Never accept an approver identity or authorization level from request JSON.
- Preserve separation of duties and exact payload/state-revision binding.

### Persistence

- Store ordered workflow snapshots with monotonic revisions.
- Persist approval state and gateway outcomes through the existing durable
  adapters.
- Keep deterministic in-memory implementations for unit tests and demos.

### First complete scenario

- Drive one stale-DNS incident from `NEW` through triage, investigation,
  diagnosis, approval pause, remediation, fresh verification, and `RESOLVED`.
- Stop at `AWAITING_APPROVAL` until a separate authenticated actor approves.
- Escalate on missing evidence, stale approval, tool failure, failed
  verification, or exhausted tool-call budget.

## Acceptance criteria

- One complete deterministic stale-DNS scenario passes end to end.
- No state-changing action occurs without exact, non-stale approval.
- All public artifacts reject unknown fields and cite evidence where required.
- Illegal and stale workflow transitions fail closed.
- Tool-call limits have negative tests.
- Human identity is established at the API boundary, not supplied in JSON.
- Workflow snapshots, approvals, and tool outcomes have durable adapters.
- Ruff, formatting, strict MyPy, tests, and branch-aware coverage remain green.

## Not in Phase 03

- Retrieval or runbook indexing
- Frontend
- Evaluation benchmark suite
- Public deployment
- API-key-billed model calls
