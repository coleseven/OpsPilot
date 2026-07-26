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
committing credentials. The initial migration is `0001_initial`.
