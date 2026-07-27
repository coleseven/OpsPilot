# Phase 10: Durable workflow safety foundation

## Objective

Persist enough validated workflow context to rehydrate safely after a backend
restart, while ensuring that a state-changing operation can never be replayed
because of a stale writer, expired lease, or uncertain crash.

## Delivered scope

- A frozen, schema-versioned aggregate for exactly five v1 fault families.
- Exact closed-policy tool, payload, approval digest, authority, state
  revision, strategy state, runtime epoch, and public workflow-view validation.
- A current-run table with optimistic `storage_revision` compare-and-swap.
- A remediation-operation table with a unique approval binding.
- One transaction that consumes the exact approval, creates the operation
  claim, and advances the workflow aggregate.
- One-way operation outcomes: succeeded, failed, or reconciliation-required
  indeterminate.
- Negative coverage for corrupt rows, forged copied models, payload and digest
  substitution, runtime-epoch mismatch, stale writers, duplicate operations,
  and claimed-state rollback.

## Non-goals

- Database-backed workflow routes are not enabled in this phase.
- The process-local simulator is not claimed to provide atomic exactly-once
  mutation with PostgreSQL.
- No lease, timeout, or automatic reclaim can make a claimed approval reusable.
- No concrete model provider, live infrastructure adapter, or public deployment
  is introduced.

## Runtime decision

The API continues to return `503` for workflow execution when database storage
is configured. A database transaction can durably claim an operation, but it
cannot atomically commit the current in-memory simulator mutation. Enabling the
route before a safe dispatch/finalization adapter exists could permit replay or
misreport an uncertain write. Fail-closed behavior remains the truthful
boundary.

## Acceptance gate

```text
python -m ruff check .
python -m ruff format --check .
python -m mypy backend simulator
python -m pytest
```

The Docker database must also migrate to
`0002_durable_workflow_runs` without deleting or recreating the named volume.
