# ADR 003: Use Structured Tool Contracts

- **Status:** Accepted
- **Date:** 2026-07-26

## Context

OpsPilot must connect probabilistic model output to deterministic diagnostics
and state changes. Free-form commands would make inputs ambiguous, permission
checks inconsistent, errors difficult to handle, and audit records hard to
compare. They would also make malformed or invented values more likely to
reach the simulator.

## Decision

Every tool will expose a named, narrow contract with typed input, typed output,
declared role permissions, state-changing classification, risk, approval
requirements, expected errors, and audit behavior.

Pydantic models will validate data at tool and model boundaries. The gateway
will reject unknown tools, extra or invalid arguments, unauthorized roles,
invalid workflow states, and writes without matching approval. Arbitrary shell
commands will not be a tool.

## Alternatives considered

### Free-form shell or command execution

This is flexible but conflicts with simulator scope, least privilege,
repeatability, approval binding, and meaningful auditing.

### Untyped dictionaries

Dictionaries reduce initial code but move errors deeper into execution and
make contracts less discoverable and harder to test.

### Provider-specific function schemas as the source of truth

Provider schemas can help model tool selection, but coupling domain contracts
to one SDK makes migration and deterministic testing harder. Provider schemas
should be derived from or adapted to application-owned models.

## Consequences

### Positive

- Inputs fail early with explicit validation errors.
- Permissions and approval requirements are testable in one gateway.
- Tool calls can be audited and compared consistently.
- Model providers can change without redefining domain behavior.
- Generated API and developer documentation can reuse schemas.

### Negative

- Each tool requires more up-front design and maintenance.
- Schema evolution and persisted payload compatibility need care.
- Validation does not prove semantic correctness; cross-field and domain
  checks are still required.
- Tool granularity must balance safety against excessive orchestration calls.
