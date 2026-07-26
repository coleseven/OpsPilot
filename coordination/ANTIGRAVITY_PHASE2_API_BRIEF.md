# Antigravity Phase 2 API Workstream

Use Gemini Flash and only the included monthly subscription allowance. Never
use API keys, personal credits, pay-as-you-go billing, overages, or purchased
tokens. Stop if the included allowance is exhausted.

Read `AGENTS.md`, `coordination/PHASE_02_BACKLOG.md`, existing domain contracts,
and the simulator public API.

## File ownership

Create or edit only:

- `backend/config.py`
- `backend/main.py`
- `backend/api/**`
- `tests/test_api.py`

Do not edit simulator, tools, database, migrations, documentation, dependency
files, CI, or other tests.

## Deliverable

Implement a small FastAPI application factory with:

- explicit injectable runtime dependencies;
- safe environment-derived settings without committing secrets;
- `/health/live` and `/health/ready`;
- versioned `/api` routing and stable structured error responses;
- `POST /api/tickets`;
- `GET /api/tickets`;
- `GET /api/tickets/{ticket_id}`;
- `POST /api/simulator/reset`;
- `POST /api/simulator/faults/{scenario}`;
- `GET /api/simulator/assets`;
- `GET /api/simulator/state`.

Use a strict ticket-create contract and a thread-safe in-memory ticket
repository behind a Protocol so SQL persistence can replace it during
integration.

Simulator reset and fault injection are privileged demo controls. Disable them
by default unless an admin token is provided through settings. When enabled,
require the token in a header and compare it in constant time. Never log or
return the configured token.

The app factory must accept injected settings, simulator, and ticket repository
for deterministic tests. Do not create global mutable runtime state on import.
Do not add model calls or unrestricted shell behavior.

Add focused API tests for:

- health;
- ticket create/list/get and strict validation;
- not-found error shape;
- disabled simulator controls;
- missing/wrong/correct admin token;
- all five fault names and invalid fault conflicts;
- asset/state responses;
- OpenAPI paths and schemas.

Do not run shell commands; the lead will install dependencies and execute all
quality gates. Make the edits, then report changed files and assumptions.
