# Phase 02 Backlog — Backend API and Persistence

## Objective

Expose the deterministic core through a documented FastAPI service and persist
ticket, workflow, approval, tool-call, and audit state in PostgreSQL without
weakening the Phase 1 safety invariants.

## Status — completed 2026-07-26

The API, configurable ticket persistence, six-table schema, initial migration,
durable approval/tool-audit adapters, and state-revision invalidation are
implemented. The migration was exercised against the documented SQLite
equivalent; a live PostgreSQL service was not launched locally. Human approval
API and workflow transition services remain Phase 3 because they require the
authenticated workflow boundary rather than a standalone CRUD endpoint.

## Ready

### API foundation

- Add application settings with environment validation and safe defaults.
- Add FastAPI application factory, lifespan hooks, structured errors, and
  `/health/live` plus `/health/ready`.
- Add versioned `/api` router and OpenAPI metadata.

### Persistence

- Add SQLAlchemy 2 models and repositories for tickets, assets, approvals,
  tool calls, workflow state, and audit events.
- Add Alembic and an initial migration.
- Keep in-memory repositories available for fast deterministic tests.
- Document the schema in `docs/DATABASE.md`.

### Ticket and simulator endpoints

- `POST /api/tickets`
- `GET /api/tickets`
- `GET /api/tickets/{ticket_id}`
- `POST /api/simulator/reset`
- `POST /api/simulator/faults/{scenario}`
- `GET /api/simulator/assets`
- `GET /api/simulator/state`

### Safety carryovers

- Invalidate pending/approved actions when simulator state resets or changes
  outside the approved action; bind approvals to a simulator state revision.
- Require remediation plans to cite diagnosis evidence before they can reach
  approval.
- Authenticate the human approver in the API boundary; never accept an arbitrary
  approver name from an untrusted request.
- Preserve denied and invalid attempts in durable audit storage.

## Acceptance criteria

- API tests cover success, validation, not-found, and conflict paths.
- Database integration tests run against PostgreSQL in CI or a documented
  equivalent test service.
- Reset increments a state revision and invalidates stale approvals.
- No state-changing simulator endpoint or tool execution bypasses its policy.
- OpenAPI schemas match the Pydantic contracts.
- Ruff, formatting, strict MyPy, and the coverage gate remain green.

## Not in Phase 02

- Model calls
- Automated triage/investigation
- Retrieval
- Frontend
- Public deployment
