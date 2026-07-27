# Database

OpsPilot uses SQLAlchemy 2 metadata that runs unchanged against SQLite for tests
and PostgreSQL in deployed environments. UUID columns use SQLAlchemy's portable
`Uuid` type; JSON columns compile to JSON on SQLite and JSONB on PostgreSQL.

## Core tables

| Table | Purpose |
|---|---|
| `assets` | Durable asset inventory and service membership |
| `tickets` | Authoritative ticket fields and lifecycle classification |
| `approvals` | Human approval decisions, state revision, expiration, and consumption |
| `tool_calls` | Structured requests, responses, policy outcome, and duration |
| `workflow_states` | Revisioned workflow-state snapshots per ticket |
| `workflow_runs` | Complete current workflow aggregate and optimistic revision |
| `remediation_operations` | Irreversible approval-bound dispatch claim and outcome |
| `simulator_states` | Singleton schema-versioned simulator snapshot and runtime epoch |
| `audit_events` | Append-only security and workflow history |

`tickets` owns the incident lifecycle. The other tables reference it with
delete-cascade foreign keys. A tool call may reference an approval; deleting an
approval sets that optional link to null rather than deleting evidence.

Audit events have a database-assigned integer `sequence`. Readers order on this
key, so two events with the same timestamp still retain their durable insertion
order. Denied and invalid actions are stored like successful events and are never
filtered from the audit repository.
The `SQLAlchemyToolCallAuditSink` implements the gateway audit contract
directly, so tool-policy failures are stored with their structured outcome and
error fields.

Workflow history begins with revision `0` and advances by exactly one.
`SQLAlchemyWorkflowStateRepository` rejects gaps, duplicates, regressions, and
unknown states, and converts accepted state-machine transition events directly
to immutable snapshots. `(ticket_id, revision)` remains unique.

`SQLAlchemyApprovalStore` is used with a request-scoped session. Approval state
transitions select the record for update where the database supports row locks,
then flush the decision in the same transaction. This avoids sharing a
non-thread-safe SQLAlchemy session across API requests.

`workflow_runs` stores the validated current context needed for restart-safe
rehydration: the public workflow view, exact closed-policy tool and payload,
approval scope and digest, strategy state, runtime epoch, and write lifecycle.
Rows use a separate `storage_revision` for compare-and-swap updates.

`remediation_operations` is an independent one-row-per-approval ledger. A
claim consumes the exact durable approval and creates the operation in the same
database transaction. Claims have no lease or automatic expiry: once dispatch
may have started, a crash cannot make the approval reusable. Terminal outcomes
are one-way, and an uncertain result is marked `indeterminate` with
reconciliation required.

`simulator_states` persists one strict simulator snapshot with its schema
version, monotonic state revision, and stable runtime epoch. Database-mode
diagnostics load this snapshot; controls and workflow remediations lock it and
require every mutation to advance the revision exactly once. Compare-and-swap
updates reject stale writers. The durable workflow coordinator commits
simulator state, workflow context, approval consumption, tool/audit artifacts,
and remediation-operation outcome as one unit of work, allowing workflows and
final reports to survive process restart.

Final incident reports are assembled read-only from these durable source
records rather than stored as a second narrative copy. The assembler verifies
the complete workflow revision sequence, evidence ownership, approval digest,
tool call, verification revision, and operation claim before returning a
report.

## Transactions

`session_scope()` commits the complete unit of work or rolls it back when any
exception escapes. Repositories flush but do not commit, allowing tickets, tool
calls, workflow changes, and audit records to be atomic. Duplicate ticket
creation raises `DuplicateTicketError` before an insert is attempted when the
identifier is already present. A
concurrent uniqueness race also becomes `DuplicateTicketError` and causes the
surrounding unit of work to roll back safely.

For ephemeral tests:

```python
engine, sessions = create_engine_and_session_factory("sqlite:///:memory:")
create_all(engine)
```

Production schema changes use Alembic:

```bash
alembic upgrade head
```

Set the Alembic `sqlalchemy.url` from deployment configuration rather than
committing credentials. The current head is
`0003_durable_simulator_state`.
