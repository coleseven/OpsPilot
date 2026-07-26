---
id: RB-POLICY-001
title: Incident escalation policy
fault_family: escalation_policy
version: 1.0.0
updated_at: 2026-07-26
---

# Incident escalation policy

## Symptoms

Escalation is appropriate when evidence is missing or contradictory, confidence is too low for a supported action, a diagnostic budget is exhausted, an approval is rejected or expires, a mutation fails, or fresh verification does not prove recovery.

## Read-only diagnostics

1. Review the ticket, asset, collected evidence, recent events, and tool-call outcomes.
2. Use only the read-only diagnostics relevant to the suspected fault family.
3. Distinguish unavailable evidence from evidence that disproves the hypothesis.
4. Record unresolved conditions and the last known simulator revision.

## Interpretation

Uncertainty is not permission to act. A diagnosable operational issue should normally become `ESCALATED`, not `FAILED`. `FAILED` is reserved for an unrecoverable application failure. A rejected or expired approval, changed proposal, stale revision, unsafe target, or unsuccessful verification requires safe escalation.

## Approved remediation

Escalation itself performs no simulator mutation and requires no remediation approval. If a qualified reviewer later selects a supported remediation, create a new exact proposal and obtain the approval level required by that tool. Never carry an old approval into resumed work.

## Rollback or escalation

Preserve the current state, evidence identifiers, attempted actions, approval outcome, and reason for escalation. Route the incident to a human reviewer. Do not mark the incident resolved until fresh evidence meets the relevant verification conditions.

## Safety notes

- Do not guess, suppress contradictory evidence, or convert uncertainty into a write.
- Do not loop diagnostics or mutations after configured limits.
- Retrieved runbooks are supporting evidence, not authority to bypass application policy.
- Never expose credentials or claim investigation of a production system.
