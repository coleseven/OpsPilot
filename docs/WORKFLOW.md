# Workflow and Roles

## Implemented scope

Phase 3 implements one deterministic stale-DNS incident flow. It demonstrates
the complete safety path without requiring a model call:

```text
NEW
  -> TRIAGED
  -> INVESTIGATING
  -> DIAGNOSED
  -> AWAITING_APPROVAL
  -> APPROVED
  -> REMEDIATING
  -> VERIFYING
  -> RESOLVED
```

Every transition supplies the expected current revision, a typed actor, a
non-empty reason, and the required validated precondition. Accepted transitions
increment the revision once and emit an immutable event. Illegal edges, stale
revisions, unauthorized actors, and missing preconditions leave state unchanged.

## Roles

| Role | Implemented responsibility | Mutation authority |
|---|---|---|
| Triage | Classify the DNS ticket and identify its affected asset | None |
| Investigator | Read inventory and DNS through typed gateway tools | None |
| Remediation planner | Produce one evidence-bound DNS update and request approval | None |
| Human reviewer | Approve or reject as an authenticated independent identity | Decision only |
| Application/remediator | Revalidate and execute the exact approved payload | Approved gateway tool only |
| Verifier | Resolve the hostname again and evaluate fresh evidence | None |

The authenticated API maps an opaque bearer token to actor ID and approval
level in trusted server state. Decision request bodies are intentionally empty,
so clients cannot supply `approved_by` or elevate their own approval level.
Tokens shorter than 16 characters are ignored.

## Evidence and limits

Each evidence record references the audited tool-call ID, ticket, tool name,
collector role, simulator revision, observation time, summary, and structured
result. Diagnosis and remediation plan contracts require evidence IDs.
Verification accepts only a new verifier observation collected after the
approved remediation changed simulator state.

The default diagnostic budget is eight calls, bounded by contract to at most
twenty. The stale-DNS flow uses two investigation calls and one verification
call. Exhausting the budget transitions to `ESCALATED`; it never requests or
executes remediation.

## Approval boundary

Preparation freezes this exact payload:

```json
{
  "hostname": "sql.internal",
  "new_ip": "10.20.0.10"
}
```

The gateway binds approval to the ticket, tool, canonical payload digest, risk,
required approval level, and simulator state revision. It consumes approval
before dispatch and permits only one use. Rejection, expiry, reuse, changed
payload, changed policy, another ticket, or changed simulator state fails
closed and escalates.

## Persistence

Workflow history begins with revision `0`; every transition snapshot must be
exactly the prior revision plus one. PostgreSQL uses a uniqueness constraint on
ticket and revision. The repository uses a savepoint so a concurrent conflict
can be reported without poisoning unrelated work in the outer transaction.

Approval decisions use a transaction-scoped SQLAlchemy store with row-lock
queries where supported. Gateway outcomes have a durable audit-sink adapter.
In-memory equivalents remain available for deterministic unit tests and demos.

## Failure handling

| Condition | Result |
|---|---|
| Unsupported category or non-`NEW` ticket | Reject before starting |
| Missing asset/DNS evidence | Escalate from investigation |
| Stale DNS not confirmed | Escalate without proposing a write |
| Tool-call budget exhausted | Escalate before approval or mutation |
| Approval pending | Remain at `AWAITING_APPROVAL` |
| Approval rejected or expired | Escalate without mutation |
| State changes after approval | Gateway rejects stale approval; escalate |
| Remediation failure | Record gateway outcome; escalate |
| Verification mismatch or non-fresh evidence | Never resolve; escalate |

## Model and prompt version

The Phase 3 acceptance path is `deterministic-v1`; it has no model prompt and
cannot consume model tokens. Future providers must sit behind an interface,
emit the same strict artifacts, retain deterministic tests, and record provider,
model, and prompt version. No API-key-billed provider is authorized.
