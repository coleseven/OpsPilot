---
id: RB-SQL-001
title: Restore a stopped SQL service
fault_family: sql_service_stopped
version: 1.0.0
updated_at: 2026-07-26
---

# Restore a stopped SQL service

## Symptoms

- Clients report database connection failures.
- `sql.internal` resolves to the SQL server's inventory address.
- The MSSQLSERVER service is stopped and simulated TCP port 1433 is unreachable.

## Read-only diagnostics

1. Read the ticket and SQL asset with `get_ticket` and `get_asset`.
2. Use `resolve_hostname` to rule out stale or unavailable DNS.
3. Check `mssqlserver` with `check_service_status`.
4. Check port 1433 with `check_port`.
5. Review SQL server events with `get_recent_events`.

## Interpretation

A stopped-service diagnosis requires a stopped MSSQLSERVER state and unavailable port 1433, with hostname resolution pointing to the intended SQL asset. A wrong address indicates the stale-DNS runbook; a running service with an unavailable port is contradictory evidence and should be escalated rather than guessed.

## Approved remediation

Prepare one `restart_service` request for the SQL asset and `mssqlserver` service. This medium-risk mutation requires explicit operator approval bound to the exact tool, payload, ticket, and current simulator revision. Execute it once through the tool gateway.

## Rollback or escalation

A service restart has no safe automatic rollback in OpsPilot. Record the previous state and escalate if approval is unavailable or stale, the service is missing, the restart fails, or fresh checks do not show both a running service and reachable port 1433.

## Safety notes

- Do not restart a different service or asset.
- Do not treat a successful tool response as proof of recovery; obtain fresh service and port evidence.
- Never loop restart attempts or bypass approval.
- This procedure affects only the simulated SQL service.
