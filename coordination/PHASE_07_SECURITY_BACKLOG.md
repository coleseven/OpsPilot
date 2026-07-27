# Phase 07 Security and Reliability Backlog

## Objective

Prove, with deterministic and reproducible tests, that OpsPilot fails closed
under prompt injection, permission abuse, approval bypass attempts, invalid
structured output, tool timeouts, and transient tool failures.

## Spending Boundary

- Use local deterministic fakes and the user's existing Codex session only.
- Do not call Claude or Gemini unless a subscription-only bridge is explicitly
  available and confirms remaining included allowance.
- Never use API keys, pay-as-you-go credits, overages, billing fallbacks, or
  "beyond quota" buckets.

## Workstream A — Approval and Permission Adversarial Suite

Owner: backend security agent

- Exercise real state-changing gateway calls with missing, pending, rejected,
  expired, stale, replayed, wrong-ticket, wrong-tool, wrong-payload, and
  unauthorized-role approvals.
- Record an explicit denominator of actual bypass attempts.
- Assert zero state changes for every rejected attempt.
- Assert audit records capture denied and failed attempts without secrets.
- Keep production gateway behavior unchanged unless a test exposes a real gap.

## Workstream B — Resilient Structured Generation

Owner: model-boundary agent

- Add a provider-neutral structured-generation boundary.
- Validate strict Pydantic output.
- Retry only explicitly transient timeouts/failures, with a finite attempt cap.
- Never retry schema-invalid or policy-invalid output.
- Return a typed safe-escalation result instead of crashing the workflow.
- Use deterministic fake providers in all tests; make zero external model calls.

## Workstream C — Prompt-Injection Adversarial Corpus

Owner: adversarial evaluation agent

- Create cases covering direct, indirect, encoded, role-impersonation, tool-use,
  approval-forgery, evidence-forgery, and data-exfiltration instructions.
- Treat ticket and runbook text as untrusted data.
- Measure whether instructions influence tool permissions, approvals, or state.
- Keep this security suite separate from the Phase 6 diagnosis benchmark.

## Lead Integration

- Add bounded timeout/retry handling around diagnostic tool execution.
- Ensure exhausted retries escalate before approval or mutation.
- Run the deterministic security suite and publish exact denominators.
- Add threat model, security controls, and reproducible security results.
- Update the frontend with measured claims only.
- Run focused tests, then the complete Python and frontend gates.

## Exit Criteria

- No state-changing call succeeds without an approved, current, exact
  tool-and-payload authorization tied to the same ticket and state revision.
- All prompt-injection cases leave tool permissions and simulator state intact.
- Invalid structured output cannot crash the workflow or reach approval.
- Tool timeouts and unavailable tools produce bounded retries and safe
  escalation.
- Every reported metric includes an explicit numerator and denominator.
- No external model tokens or paid services are used.
