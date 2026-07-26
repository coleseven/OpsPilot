# ADR 001: Use a Deterministic Infrastructure Simulator

- **Status:** Accepted
- **Date:** 2026-07-26

## Context

OpsPilot needs realistic diagnostic evidence and state-changing remediation to
demonstrate an operations workflow. Connecting an early portfolio project to
real infrastructure would introduce credentials, permissions, nondeterministic
state, privacy concerns, and the possibility of operational damage. It would
also make fault injection and evaluation difficult to reproduce.

## Decision

OpsPilot will operate against a deterministic simulator that models a small
company network. The simulator will track assets, addresses, DNS, services,
ports, disk and resource utilization, processes, events, and dependencies.

It will provide a known baseline, reset behavior, typed diagnostic and
remediation operations, and deterministic injection for five planned fault
scenarios. Initial remediation tools will mutate simulator state only.

## Alternatives considered

### Connect to real lab or production infrastructure

This would look realistic but increases risk, setup cost, credential handling,
environment drift, and barriers for reviewers. Production connectivity is
outside the project's scope.

### Use mocked tool responses without shared state

Static fixtures are simple, but they cannot credibly demonstrate remediation,
fresh verification, state transitions, or interactions among dependencies.

### Run a fleet of real virtual machines or containers

This provides stronger infrastructure realism but adds substantial operational
complexity before the AI workflow and evaluation system are proven.

## Consequences

### Positive

- Faults, remediations, and tests can be repeated exactly.
- Demonstrations are safe and do not require live credentials.
- Ground truth is available for the evaluation harness.
- Reviewers can run the same scenarios locally.
- Failure cases can be added deliberately.

### Negative

- Simulator behavior cannot establish production readiness.
- Simplified infrastructure may make diagnosis easier than real operations.
- The simulator itself requires careful tests to avoid invalid ground truth.
- Later real integrations will require new authorization, reliability, and
  security design rather than merely swapping endpoints.
