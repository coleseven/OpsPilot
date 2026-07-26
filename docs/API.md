# API

Run the Phase 2 service with:

```powershell
python -m uvicorn backend.main:create_app --factory
```

Interactive documentation is served at `/api/docs`; the OpenAPI document is
served at `/api/openapi.json`.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health/live` | Process liveness |
| `GET` | `/health/ready` | Ticket-store readiness |
| `POST` | `/api/tickets` | Create a strict ticket record |
| `GET` | `/api/tickets` | List tickets |
| `GET` | `/api/tickets/{ticket_id}` | Retrieve one ticket |
| `GET` | `/api/simulator/assets` | Inspect deterministic assets |
| `GET` | `/api/simulator/state` | Inspect fault, revision, and state counts |
| `POST` | `/api/simulator/reset` | Privileged deterministic reset |
| `POST` | `/api/simulator/faults/{scenario}` | Privileged fault injection |

The two state-changing simulator controls are test-environment controls, not
remediation endpoints. They are disabled unless both
`OPSPILOT_ENABLE_SIMULATOR_CONTROLS=true` and `OPSPILOT_ADMIN_TOKEN` are set.
An enabled request must send that secret in `X-Admin-Token`. Reset or fault
injection advances the simulator revision and therefore invalidates older
action approvals.

## Storage

When `OPSPILOT_DATABASE_URL` is unset, the service uses its deterministic,
process-local ticket repository. When it is set, the service uses
transaction-scoped SQLAlchemy sessions. Apply `alembic upgrade head` before
starting against a new database.

## Error model

Errors use one stable envelope:

```json
{
  "code": "validation_error",
  "message": "Request validation failed",
  "details": []
}
```

Validation returns `422`, missing tickets return `404`, uniqueness conflicts
return `409`, disabled controls return `403`, invalid control credentials return
`401`, invalid fault names return `400`, and unavailable storage readiness
returns `503`. Secrets and raw database exception messages are not included.
