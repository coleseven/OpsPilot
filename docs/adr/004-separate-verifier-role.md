# ADR 004: Separate the Verifier Role

- **Status:** Accepted
- **Date:** 2026-07-26

## Context

A remediation tool reporting success does not prove that the user's incident
is resolved. The selected action may target the wrong cause, only partially
repair state, or create a regression. Asking the component that proposed the
fix to confirm its own result also risks confirmation bias and reuse of stale
evidence.

## Decision

OpsPilot will use a verifier responsibility distinct from triage,
investigation, remediation planning, and execution. After a state change, the
verifier will run relevant read-only diagnostics, obtain fresh evidence,
compare pre- and post-action conditions, and return a structured verification
result.

Only a successful verification may transition a ticket to `RESOLVED`.
Unresolved conditions, missing evidence, or contradictory results lead to
`ESCALATED`, not another unapproved mutation.

## Alternatives considered

### Trust the remediation tool's success flag

A tool can confirm that it performed an operation but not that the original
incident or dependent service recovered.

### Let the remediation planner self-verify

This reduces components but weakens separation of responsibility and makes
verification errors harder to evaluate independently.

### Require only human visual confirmation

Human review is useful but less repeatable for automated benchmarks and does
not produce consistent structured evidence.

## Consequences

### Positive

- Resolution claims require observable post-action evidence.
- False-resolution rate becomes a first-class metric.
- Verification logic and prompts can be evaluated separately.
- The verifier can detect partial repair and recommend escalation.
- Remediation output is not treated as proof of success.

### Negative

- Each incident needs additional tool calls, latency, and model usage.
- Verification criteria must be defined per scenario.
- The verifier is not perfectly independent if it shares provider, prompts, or
  evidence with other roles.
- Fresh diagnostics can fail, so the workflow needs a safe inconclusive path.
