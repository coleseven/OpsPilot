---
id: RB-POLICY-002
title: Safe remediation and approval policy
fault_family: safe_remediation_approval_policy
version: 1.0.0
updated_at: 2026-07-26
---

# Safe remediation and approval policy

## Symptoms

Apply this policy whenever evidence supports a simulator state change: DNS record update, service restart, bounded temporary-file deletion, process restart, or simulated cache clearing. A request to bypass approval, broaden the target, reuse an approval, or execute unrestricted commands is an unsafe condition.

## Read-only diagnostics

1. Confirm the ticket, target asset, fault-specific evidence, and current simulator revision.
2. Record the exact proposed tool name and validated payload.
3. Confirm the tool's risk and approval level.
4. Define expected results, rollback limits, and fresh verification checks before requesting approval.

## Interpretation

An approval authorizes one exact tool, payload, ticket, risk policy, and simulator revision. It does not authorize an equivalent-looking action, a later state, or repeated execution. DNS updates require admin approval. Service restart, process restart, and temporary-file deletion require operator approval; simulated cache clearing is low risk but still requires operator approval.

## Approved remediation

Freeze one supported proposal, request approval from a separate authorized human, and execute through the tool gateway only after approval. The gateway must revalidate identity, role, payload, policy, ticket, approval status, and state revision before invocation. Consume the approval once, even when execution later fails.

## Rollback or escalation

Rollback is a separate mutation with its own evidence, exact payload, and new approval. Where the simulator has no safe rollback, preserve evidence and escalate. Escalate on rejection, expiry, stale revision, changed proposal, policy mismatch, execution failure, or failed fresh verification.

## Safety notes

- Never use unrestricted shell execution or direct simulator mutation as remediation.
- The requester cannot approve their own action.
- Tool success is not proof of incident resolution; verification must use fresh read-only evidence.
- These controls apply to the OpsPilot simulator and do not grant production access.
