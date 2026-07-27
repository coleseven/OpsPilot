# Workflow and Roles

## Implemented scope

Phase 9 implements five deterministic incident workflows without a model call.
Phases 10 and 11 add the durable aggregate, irreversible dispatch claim,
transactional simulator snapshot, restart-safe database coordinator, and final
artifact-backed incident report:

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

Any unsupported, contradictory, stale, rejected, failed, or inconclusive path
ends in `ESCALATED` instead of guessing. Every transition supplies the expected
revision, a typed actor, a non-empty reason, and validated preconditions.
Accepted transitions increment the revision once and emit an immutable event.
Illegal edges, stale revisions, unauthorized actors, and missing preconditions
leave state unchanged.

The API selects a workflow from the trusted ticket category and affected asset.
Ticket text and request bodies cannot choose a family, tool, target, approval,
or payload.

## Five closed policies

| Fault family | Required evidence | Exact bounded action | Fresh verification |
|---|---|---|---|
| `stale_dns_record` | SQL inventory, mismatched resolution, recent state, `RB-DNS-001` | Update only `sql.internal` to the inventory address | Resolve the hostname again |
| `sql_service_stopped` | Correct DNS, stopped service, closed port 1433, correlated event, `RB-SQL-001` | Restart `mssqlserver` once | Service running and port 1433 reachable |
| `disk_full` | File-server inventory, root mount at least 95%, correlated disk event, `RB-DISK-001` | Delete at most 10 GiB of simulator-designated temporary files | Root mount below 90% and used bytes decreased |
| `high_cpu` | Web-server inventory, CPU at least 90%, named top process, correlated CPU event, `RB-CPU-001` | Restart the evidenced `intranet-worker` once | CPU below 80% |
| `dns_server_unreachable` | Resolver failure, DNS service/port state, correlated event, `RB-DNS-002` | Restart the DNS service once | Service running, port 53 reachable, and resolution restored |

Runbook content is cited untrusted evidence. It cannot modify these application
policies or authorize a write.

## Roles

| Role | Implemented responsibility | Mutation authority |
|---|---|---|
| Triage | Validate the ticket's closed policy and affected asset | None |
| Investigator | Collect typed inventory, diagnostic, event, and runbook evidence | None |
| Remediation planner | Produce one evidence-bound exact action and request approval | None |
| Human reviewer | Approve or reject as an authenticated independent identity | Decision only |
| Application/remediator | Revalidate and execute the exact approved payload | Approved gateway tool only |
| Verifier | Collect fresh post-write diagnostics and evaluate policy conditions | None |

The authenticated API maps an opaque bearer token to actor ID and approval
level in trusted server state. Decision request bodies are intentionally empty,
so clients cannot supply `approved_by` or elevate their own authority.

## Evidence and limits

Each evidence record references the audited tool-call ID, ticket, tool,
collector role, simulator revision, observation time, summary, and structured
result. Diagnosis and remediation plans cite their complete evidence set.

The default budget is twelve diagnostic calls, bounded by contract to at most
twenty. The largest current policy uses six preparation calls and three
verification calls. Read-only timeouts may retry only within the separate
per-tool attempt cap. Exhausting either bound escalates before additional work;
a state-changing call is never retried.

Verification requires observations newer than the approval revision and the
recorded remediation revision. Multi-check verification must come from one
coherent simulator revision. A partially recovered service or mixed-revision
snapshot cannot resolve a ticket.

## Approval boundary

Preparation returns a server-issued `approval_request` with:

- exact tool name and request payload;
- canonical payload digest;
- ticket identifier;
- simulator revision;
- risk level; and
- required reviewer level.

The gateway consumes approval before dispatch and permits only one use.
Rejection, expiry, replay, changed payload, changed policy, another ticket, or
changed simulator state fails closed. Disk cleanup is additionally bounded by
an exact byte maximum; process and service actions name only the evidenced
simulator target.

The browser locks approval controls when the exact payload is absent. A prose
remediation plan is not accepted as a substitute.

## Persistence

Workflow history storage enforces revision `0` followed by exact `+1`
snapshots. PostgreSQL has unique ticket/revision constraints, durable approval
records, and tool-call audit adapters.

Phase 10 adds a strict current-run aggregate containing the full workflow view,
closed-family remediation payload, approval digest and authority, strategy
state, runtime epoch, and write lifecycle. Repository updates use an
independent storage revision. Claiming a write atomically consumes the exact
approved record and inserts a unique operation for that approval. A claim is
never leased, expired, or automatically reclaimed; its terminal outcome can
advance only once to succeeded, failed, or indeterminate.

Database-backed workflow execution is now implemented. A singleton,
schema-versioned simulator snapshot and stable runtime epoch are persisted in
the database. Completion locks the workflow, approval, operation scope, and
simulator state; persists the exact mutation and one-way operation outcome; and
uses compare-and-swap checks to reject stale writers. A process restart
rehydrates both the workflow and simulator state. Once dispatch may have
started, a claim is never made reusable; uncertain outcomes remain
`indeterminate` and require reconciliation.

## Final incident report

The read-only report endpoint is available only after the workflow reaches
`RESOLVED`, `ESCALATED`, or `FAILED`. It assembles a versioned report from the
persisted ticket, workflow transitions, evidence, diagnosis, remediation plan,
approval, tool-call audit, verification, and (in database mode) durable
operation claim. It does not generate a fresh narrative or infer missing
facts.

Before returning, the assembler cross-validates ticket ownership, the complete
ordered transition sequence, cited evidence IDs, approval payload digest,
remediation audit, fresh verification revision, and operation-claim outcome.
Non-terminal work returns `409`; inconsistent artifacts return `503` rather
than a partial or invented report. Terminal reports survive database process
restart.

## Failure handling

| Condition | Result |
|---|---|
| Unsupported ticket signature or non-`NEW` ticket | Reject before starting |
| Missing, wrong-target, or contradictory evidence | Escalate before approval |
| Missing or irrelevant runbook | Escalate before approval |
| Tool-call or retry budget exhausted | Escalate before mutation |
| Approval pending | Remain at `AWAITING_APPROVAL` |
| Approval rejected, expired, insufficient, or stale | Escalate without mutation |
| Indeterminate write outcome | Record and escalate; never retry |
| Remediation result violates its exact contract | Escalate |
| Verification is stale, mixed-revision, or fails thresholds | Never resolve; escalate |

## Optional model advisory

The authoritative workflow remains deterministic and has no model or token
dependency. An optional authenticated Ollama advisory can review an
already-investigated `AWAITING_APPROVAL` workflow. The adapter accepts only the
loopback HTTP `/api/chat` endpoint, is disabled by default, and returns a strict
schema that must agree with the deterministic diagnosis, supplied evidence,
and allowed remediation. It cannot approve, dispatch, verify, or transition
the workflow. The adapter was not run in the verified environment because no
local Ollama installation was present. No API-key-billed provider is
authorized.
