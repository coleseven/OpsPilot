# Deterministic Simulator

## Purpose

The Phase 1 simulator models a tiny company network without connecting to real
infrastructure. Every instance starts from the same fixed IDs, timestamps,
assets, DNS records, services, ports, metrics, processes, tickets, runbooks, and
events.

The same deterministic core supports two storage modes. With no database URL,
state is process-local and in-memory. Database mode persists a strict,
schema-versioned snapshot and runtime epoch, uses transactional
compare-and-swap updates, and rehydrates state across API process restart.

## Assets

- `ACCOUNTING-PC-01`
- `ACCOUNTING-PC-02`
- `ACCOUNTING-PC-03`
- `FILE-SERVER-01`
- `SQL-SERVER-01`
- `DNS-SERVER-01`
- `INTRANET-WEB-01`

## Fault catalog

| Scenario | Mutation | Repair |
|---|---|---|
| `stale_dns_record` | `sql.internal` resolves to a retired IP | `update_dns_record` |
| `sql_service_stopped` | SQL service stops and port 1433 closes | `restart_service` |
| `disk_full` | File server reaches 99% utilization | `delete_temp_files` |
| `high_cpu` | Intranet worker reaches sustained 96% CPU | `restart_process` |
| `dns_server_unreachable` | DNS service stops and port 53 closes | `restart_service` |

Each injection resets the simulator before applying exactly one fault.

## CLI

```powershell
python -m simulator.reset
python -m simulator.inject_fault stale_dns_record
python -m simulator.inject_fault sql_service_stopped
python -m simulator.inject_fault disk_full
python -m simulator.inject_fault high_cpu
python -m simulator.inject_fault dns_server_unreachable
```

The CLIs construct and summarize a deterministic state inside their own process.
They do not mutate a long-running API server because that server does not exist
yet.

## Python API

```python
from simulator import Simulator

simulator = Simulator()
simulator.inject_fault("sql_service_stopped")
```

Tool calls should normally pass through `ToolGateway`, which validates schemas,
roles, approvals, outputs, and audit records. Direct simulator mutation is for
tests and deterministic setup only.

## Determinism guarantees

- Fixed UUIDs and base timestamps
- No random values
- Deterministic latency function
- Reset before every injected fault
- Defensive copies for returned ticket/event data
- Bounded allowlisted remediation behavior
