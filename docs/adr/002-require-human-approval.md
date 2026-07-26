# ADR 002: Require Human Approval for State-Changing Actions

- **Status:** Accepted
- **Date:** 2026-07-26

## Context

Diagnostic reads and remediation writes have different risk. A probabilistic
model can produce an incorrect diagnosis, select an inappropriate target, or
be influenced by malicious ticket text. Letting the same workflow mutate state
without a clear authorization boundary would make the system unsafe and
difficult to audit.

## Decision

Every state-changing tool call will require explicit human approval, including
low-risk changes in the simulator. The remediation planner may propose one
action with evidence, expected result, risk, and rollback plan, but it cannot
execute the action.

Approval will be stored as a first-class record and bound to the exact plan
version, tool, validated arguments, and target. A changed, expired, rejected,
or previously consumed proposal requires a new approval. The tool gateway will
enforce the rule server-side immediately before dispatch.

## Alternatives considered

### Permit autonomous low-risk actions

This could reduce latency but requires a mature policy taxonomy, confidence
calibration, rollback guarantees, and production-grade authorization that the
initial project does not have.

### Rely on a prompt telling the model to ask

Prompt instructions are not an authorization boundary and can fail under
prompt injection, malformed output, or application bugs.

### Approve a ticket or session broadly

Broad approval is convenient but can be replayed for a different action or
target and weakens accountability.

## Consequences

### Positive

- A person remains accountable for every mutation.
- Prompt injection cannot directly authorize a write.
- Audit records can show who approved exactly what.
- Proposed remediations remain reviewable and explainable.
- Approval-bypass behavior can be tested as a hard invariant.

### Negative

- The workflow is not fully autonomous.
- A technician must be available, increasing time to resolution.
- The application needs approval identity, expiry, replay prevention, and
  concurrency handling.
- Human approval can still be mistaken, so validation, rollback planning, and
  independent verification remain necessary.
