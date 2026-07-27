# API

Run the service with:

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
| `GET` | `/api/approvals/{approval_id}` | Retrieve an approval as an authenticated reviewer |
| `POST` | `/api/approvals/{approval_id}/approve` | Approve using server-derived identity and level |
| `POST` | `/api/approvals/{approval_id}/reject` | Reject using server-derived identity |
| `POST` | `/api/workflows/{ticket_id}/prepare` | Run the ticket-selected bounded investigation and pause |
| `GET` | `/api/workflows/{ticket_id}` | Read the current workflow view |
| `POST` | `/api/workflows/{ticket_id}/complete` | Complete only after exact approval |
| `GET` | `/api/workflows/{ticket_id}/audit` | Read evidence, transitions, and tool calls |

The two state-changing simulator controls are test-environment controls, not
remediation endpoints. They are disabled unless both
`OPSPILOT_ENABLE_SIMULATOR_CONTROLS=true` and `OPSPILOT_ADMIN_TOKEN` are set.
An enabled request must send that secret in `X-Admin-Token`. Reset or fault
injection advances the simulator revision and therefore invalidates older
action approvals.

Approval endpoints use an `Authorization: Bearer ...` credential mapped by
trusted server configuration to an actor ID and approval level. Approve/reject
bodies must be `{}`. Supplying identity or level fields is rejected with `422`.
Missing or invalid credentials return `401`; unknown approvals return `404`;
separation-of-duties, insufficient authority, expiry, and duplicate decisions
return `409`.

For a single local reviewer, configure all three values together:
`OPSPILOT_APPROVER_TOKEN`, `OPSPILOT_APPROVER_ACTOR_ID`, and
`OPSPILOT_APPROVER_LEVEL` (`operator` or `admin`). Partial configuration fails
startup validation. The token is stored as a redacted secret in application
settings and must contain at least 16 characters.

Workflow command bodies must be exactly `{}`. Callers cannot provide a fault
family, approval ID, tool name, or remediation payload through these endpoints.
The server selects one of exactly five closed policies from the trusted ticket
category and affected-asset identity:

| Fault family | Bounded remediation |
|---|---|
| `stale_dns_record` | `update_dns_record` |
| `sql_service_stopped` | `restart_service` |
| `disk_full` | `delete_temp_files` with a 10 GiB maximum |
| `high_cpu` | `restart_process` for the evidenced process |
| `dns_server_unreachable` | `restart_service` for DNS |

Preparation returns `fault_family` and an `approval_request` containing the
exact tool, payload, canonical payload digest, simulator revision, risk, and
required reviewer level. The browser displays this server-issued request; it
does not reconstruct a write payload from ticket text. Every workflow requires
the relevant cited runbook plus coherent authoritative diagnostics before an
approval is created.

Completion accepts no caller-selected payload. The gateway consumes the
single-use approval before dispatch, then the verifier collects new read-only
evidence after the write. A stale revision, rejected or expired approval,
incoherent result, failed write, or failed fresh verification escalates rather
than resolving.

The old `/api/workflows/stale-dns/{ticket_id}` forms remain hidden compatibility
aliases for stale-DNS callers; new clients use the canonical ticket-scoped
paths above.

The in-memory demo shares one exact `ApprovalGate` between workflow execution
and the authenticated approval routes. Database mode still returns `503` for
workflow routes because a safely rehydratable, transactional durable workflow
and approval unit of work is not implemented. This fail-closed limitation must
not be bypassed with a process-local gate in database mode.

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

Every response includes `X-Request-ID`. A canonical UUID supplied in that
request header is preserved; an invalid or missing value is replaced with a new
UUID. Structured request logs use the same identifier and record only method,
route template, status, and duration metadata.
