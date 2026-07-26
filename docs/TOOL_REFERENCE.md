# Tool Reference

All runtime tools are registered in a fail-closed catalog with strict Pydantic
input/output contracts. The gateway validates input, checks the calling role,
consumes any required exact-action approval, invokes the simulator, validates
output, and records the attempt.

## Read-only tools

| Tool | Allowed roles |
|---|---|
| `get_asset` | triage, investigator, verifier |
| `get_ticket` | triage, investigator, verifier |
| `resolve_hostname` | investigator, verifier |
| `check_service_status` | investigator, verifier |
| `query_system_metrics` | investigator, verifier |
| `check_disk_usage` | investigator, verifier |
| `check_port` | investigator, verifier |
| `search_runbooks` | investigator |
| `get_recent_events` | investigator, verifier |

Read-only calls reject a supplied approval ID so approval objects cannot be
smuggled into unrelated operations.

`search_runbooks` results include a stable `runbook://` source/line citation,
the retrieved content's SHA-256 digest, and `untrusted_content: true`. These
fields survive output validation, evidence recording, and tool-call auditing.
Retrieved prose cannot authorize or directly dispatch a mutation.

## State-changing tools

| Tool | Executing role | Risk | Approval |
|---|---|---|---|
| `restart_service` | remediator | medium | operator |
| `update_dns_record` | remediator | high | admin |
| `delete_temp_files` | remediator | medium | operator |
| `restart_process` | remediator | medium | operator |
| `clear_simulated_cache` | remediator | low | operator |

The remediation planner does not execute tools. Only the deterministic
remediator role may execute a registered mutation after the gateway consumes a
valid approval.

## Approval properties

- Bound to ticket ID
- Bound to tool name
- Bound to the canonical validated input-payload digest
- Bound to risk and required approval level
- Cannot be self-approved by its requester
- Expires after a bounded TTL
- Single use; replay is denied
- Bound to the simulator state revision that produced the evidence
- Defensive copies prevent mutation-based bypass

A reset, fault injection, or unrelated successful mutation invalidates an older
approval before dispatch.

## Audit outcomes

Every attempted tool call records one of:

- `succeeded`
- `denied`
- `invalid`
- `failed`

Records include actor role and identity, ticket, request/response payloads,
duration, risk, approval metadata, outcome, and stable error information.
