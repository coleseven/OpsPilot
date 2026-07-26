# ADR 005: Use PostgreSQL for Durable State

- **Status:** Accepted
- **Date:** 2026-07-26

## Context

The target system needs durable relational records for tickets, assets,
workflow artifacts, tool calls, approvals, verification, evaluations, prompt
versions, and an audit sequence. The data has relationships and transactional
requirements, especially around workflow transitions and approval consumption.
The intended local and cloud deployment paths also need a widely supported
database.

## Decision

OpsPilot will use PostgreSQL as the durable application database, accessed
through SQLAlchemy with versioned Alembic migrations.

Audit events will be append-oriented application records correlated with
tickets, agent runs, tool calls, and approvals. The database is not treated as
tamper-proof merely because audit events are stored there. Simulator state may
begin behind an in-memory abstraction for deterministic unit tests, but the
backend's durable state will use PostgreSQL.

## Alternatives considered

### SQLite

SQLite is easy for local setup and testing but differs from the target
transaction and concurrency behavior. It may still be used for isolated tests
only if compatibility is intentional and verified.

### Document database

Flexible documents fit model payloads, but the core data is relational and
benefits from constraints, joins, transactions, and migrations.

### In-memory state only

This is useful for simulator unit tests but cannot support durable tickets,
approval integrity, audit review, or multi-process deployment.

### Event store as the primary database

Event sourcing could provide strong history but adds projection and operational
complexity beyond the initial project's needs.

## Consequences

### Positive

- Relational constraints can protect workflow and approval integrity.
- Transactions can make state changes and audit writes atomic.
- JSON columns remain available for validated model and tool payloads where
  appropriate.
- PostgreSQL is well supported by Docker and small cloud platforms.
- The stack demonstrates production-relevant schema and migration skills.

### Negative

- Local development requires a database service or container.
- Schema design, migrations, connection management, and backups add work.
- Append-oriented audit tables require retention and indexing decisions.
- Application-level authorization and tamper resistance are still necessary.
