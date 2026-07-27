# Deployment and operations

## Supported deployment target

Phase 8 provides a reproducible local container stack and continuous-integration
definition. It does **not** claim that OpsPilot is production-ready or deployed
to a public cloud. The only remediation target remains the deterministic
simulator.

The local stack contains:

```mermaid
flowchart LR
    Browser["Operator browser"] --> Frontend["Frontend :3000"]
    Frontend --> API["FastAPI :8000"]
    API --> DB["PostgreSQL :5432"]
    API --> Simulator["Deterministic simulator facade"]
    Simulator --> DB
    API --> Runbooks["Read-only runbook corpus"]
```

Container health ordering is database, then API readiness, then frontend. The
database uses a named Docker volume. Backend and frontend final images run as
non-root users.

## Prerequisites

- Docker Engine with Compose v2 for the complete stack
- or Python 3.12+, Node.js 22.13+, and pnpm 11.9 for host development
- a clean repository checkout

No model API key is needed. The default and tested workflow is deterministic.
Do not add provider billing, pay-as-you-go credits, or overage access to run
this project.

## Environment

Copy `.env.example` to an untracked `.env` and replace the local database
password in both `POSTGRES_PASSWORD` and the URL-encoded password component of
`OPSPILOT_DATABASE_URL`. Replace any reviewer or control credential placeholder
before enabling that feature. Never commit `.env`.

| Variable | Required | Purpose |
|---|---:|---|
| `POSTGRES_DB` | for Compose | Local database name |
| `POSTGRES_USER` | for Compose | Local database user |
| `POSTGRES_PASSWORD` | for Compose | Local database password; no committed default |
| `OPSPILOT_ENV` | no | Runtime profile; use `development`, `test`, or `production` |
| `OPSPILOT_LOG_LEVEL` | no | Structured-log threshold |
| `OPSPILOT_DATABASE_URL` | for PostgreSQL | `postgresql+psycopg://` SQLAlchemy connection URL |
| `OPSPILOT_ENABLE_SIMULATOR_CONTROLS` | no | Enables reset/fault demo controls only |
| `OPSPILOT_ADMIN_TOKEN` | with controls | Authenticates simulator reset/fault requests |
| `OPSPILOT_APPROVER_TOKEN` | for local approval | Authenticates the configured human reviewer |
| `OPSPILOT_APPROVER_ACTOR_ID` | with reviewer | Audit identity derived server-side |
| `OPSPILOT_APPROVER_LEVEL` | with reviewer | `operator` or `admin` |
| `OPSPILOT_MODEL_PROVIDER` | no | `disabled` (default) or `ollama` |
| `OPSPILOT_OLLAMA_MODEL` | with Ollama | Name of an already-installed local model |
| `OPSPILOT_OLLAMA_ENDPOINT` | no | Loopback-only Ollama `/api/chat` URL |

The three reviewer values are all-or-nothing. Secrets must be at least 16
characters and are not returned by the API. In a real deployment, inject them
from a secret manager rather than an environment file. The committed Compose
file contains interpolation and local defaults only, never real credentials.

Simulator controls are intentionally disabled by default. Production
configuration rejects unsafe control settings rather than silently exposing a
test mutation interface.

The optional Ollama adapter is for an already-installed local service only. It
accepts HTTP loopback port `11434` and `/api/chat`, carries no API key, and
cannot be pointed at a hosted or paid endpoint. The advisory route remains
authenticated and non-authoritative. Ollama was not installed or run during
the verified Phase 11 work; deterministic workflows are the supported default.

## Start the local stack

From the repository root:

```powershell
Copy-Item .env.example .env
docker compose config
docker compose build
docker compose up -d
docker compose ps --all
```

For a configuration-only check that does not require real credentials or a
running daemon:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\validate-containers.ps1
```

The one-shot `migrate` service applies `alembic upgrade head` after PostgreSQL
is healthy and before the API starts. It must exit with code `0`; the API fails
to start if migration fails.

Then open:

- console: `http://localhost:3000`
- API documentation: `http://localhost:8000/api/docs`
- liveness: `http://localhost:8000/health/live`
- readiness: `http://localhost:8000/health/ready`

The API may be used without the frontend. The frontend visibly falls back to a
read-only deterministic fixture if it cannot reach the API.

## Host development

Install and validate the backend:

```powershell
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m mypy backend simulator
python -m pytest
python -m uvicorn backend.main:create_app --factory
```

Run the frontend in a second terminal:

```powershell
Set-Location frontend
pnpm install --frozen-lockfile
pnpm run lint
pnpm run test
pnpm run dev
```

See [Deterministic demo](DEMO.md) for the read-only preview, the scripted
stale-DNS walkthrough, and browser access to all five process-local or
database-backed workflows.

## Health and logs

`GET /health/live` confirms only that the API process can answer. It must not
depend on PostgreSQL or other services.

`GET /health/ready` checks the configured ticket store. It returns `200` only
when the service can accept work and `503` when storage is unavailable.
Orchestrators should restart a failed liveness probe but remove an unready
instance from service without treating dependency failure as a process crash.

Backend request logs are JSON records written to standard output. Each request
has a request identifier; an incoming safe identifier may be propagated, and a
new identifier is generated otherwise. Responses expose the correlation
identifier. Logs record bounded request metadata and status, not bodies,
authorization headers, configured tokens, or raw exception text.

```powershell
docker compose logs --follow api
docker compose logs --follow frontend
docker compose logs --follow db
```

## Persistence, backup, and restore

PostgreSQL data persists in the named Compose volume when containers restart.
`docker compose down` preserves it; `docker compose down --volumes` deletes it
and should be used only when the operator explicitly intends to destroy local
data.

Create a logical backup before migration or rollback:

```powershell
docker compose exec db pg_dump --username opspilot --format custom --file /tmp/opspilot.dump opspilot
docker compose cp db:/tmp/opspilot.dump .\opspilot.dump
```

Treat the dump as sensitive local data and keep it outside version control. To
restore, stop API traffic, provision an empty compatible database, copy the
dump into the database container, and use `pg_restore`. Test restoration before
relying on a backup.

## Rollback

1. Stop new API traffic.
2. Capture logs and a database backup.
3. Record the current image digest and migration revision.
4. Check whether the target application version supports the current schema.
5. If it does, redeploy the previously known-good immutable image.
6. If it does not, restore the matching backup into a new database volume;
   never improvise a destructive downgrade.
7. Confirm `/health/live`, `/health/ready`, a read-only simulator request, and
   audit visibility before restoring traffic.

The current Alembic history does not promise lossless downgrade across every
future release. Backup-and-restore is the conservative rollback boundary.

## Troubleshooting

| Symptom | Check |
|---|---|
| `docker compose` cannot connect | Start Docker Engine/Desktop; the CLI alone is insufficient |
| API is live but not ready | Inspect database health, URL, credentials, and migrations |
| Controls return `403` | They are disabled; set both the enable flag and admin token only for a local demo |
| Controls return `401` | The `X-Admin-Token` value does not match server configuration |
| Approval returns `401` | Configure all reviewer values and send the matching bearer token |
| Workflow completion returns `409` | The exact approval is absent, rejected, expired, stale, or already consumed |
| Frontend says fixture mode | Confirm the API is ready and the same-origin `/api` route is reachable |
| Database workflow returns `409` | Inspect stale revisions, approval state, ticket/fault alignment, and durable operation status |
| Report returns `409` | The workflow has not reached `resolved`, `escalated`, or `failed` |
| Report returns `503` | Source artifacts disagree; preserve state and inspect workflow, approval, tool, and operation records |
| Advisory returns `503` | Expected when the optional local provider is disabled or unavailable |

## CI and deployment limits

`.github/workflows/ci.yml` runs the repository's Python and frontend quality
gates on pushes and pull requests. Local success does not imply that the hosted
workflow has run; inspect the GitHub Actions result after pushing.

Container configuration can be checked without publishing images. This phase
does not push to a registry, provision a cloud database, configure TLS, create
a public backend, or enable paid services. A private Sites publication may be
refreshed only when its connector is available and no metered model or hosting
charge is involved.

Current container constraints are intentionally explicit: Python dependencies
use bounded compatible ranges rather than a fully hash-locked transitive set,
and the frontend gateway supports HTTP request proxying but not WebSocket
upgrades. Neither path is required by the v1 deterministic application.

The Compose API uses PostgreSQL and supports durable workflow execution after
Alembic reaches `0003_durable_simulator_state`. Workflow, approval, simulator,
tool/audit, operation-claim, and final-report source artifacts survive process
restart. For comparison, the older Phase 10 container
stack demonstrates build, health, storage, proxying, and hardening—not durable
workflow execution, production readiness, or live-infrastructure remediation.

The earlier Phase 10 stack verification advanced the existing named volume to
`0002_durable_workflow_runs` and checked its new tables. Phase 11 adds migration
`0003_durable_simulator_state`; operators must run the normal migrate service
and verify the current head in their own environment. Public cloud deployment,
TLS, a hosted GitHub run, and portfolio video publication remain
human-assisted later steps.
