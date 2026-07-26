# Changelog

## 0.2.0 — 2026-07-26

- Added a FastAPI application factory with liveness/readiness probes,
  structured errors, strict ticket contracts, and simulator endpoints.
- Added SQLAlchemy 2 models, repositories, durable approval and tool-audit
  adapters, and an initial six-table Alembic migration.
- Bound approvals to simulator state revisions so resets, fault injection, and
  unrelated successful mutations invalidate stale authorization.
- Required remediation plans to cite evidence before approval.
- Added prefixed settings with disabled-by-default authenticated simulator
  controls and configurable PostgreSQL ticket storage.
- Reached 50 passing tests and 87%+ branch-aware coverage.

## 0.1.0 — 2026-07-26

- Established repository standards, CI, architecture documentation, and ADRs.
- Added strict Pydantic domain and tool contracts.
- Added fourteen role-limited tools with audit records.
- Added exact-action, expiring, single-use human approvals.
- Added a deterministic seven-asset simulator with five fault/repair scenarios.
- Added simulator CLIs and gateway integration tests.
- Added mandatory fresh evidence IDs for verification results after review.
- Reached 21 passing tests and 83.85% branch-aware coverage.
