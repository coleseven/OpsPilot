# OpsPilot

OpsPilot is an AI-assisted IT operations copilot that investigates support
tickets against a deterministic simulator, proposes constrained remediations,
requires human approval for every state-changing action, and independently
verifies the result.

> **Project status: Phase 11 technical implementation complete.** All five v1
> simulator faults have deterministic diagnosis-through-verification workflows,
> exact payload-bound human approval, cited runbook evidence, fresh
> verification, durable database execution, and artifact-backed final incident
> reports. The browser console exposes the same workflow and provides a
> client-side JSON report download after a terminal outcome. An optional
> authenticated Ollama advisory is localhost-only, disabled by default, and
> non-authoritative. It has not been run against a local model because Ollama
> is not installed in the verified environment. No API key, paid model, or
> metered token service is required.

## Why this project exists

IT support tickets are often vague, but resolving them requires structured
work: identify the affected asset, collect evidence, diagnose a cause, choose a
safe action, verify the outcome, and record what happened. OpsPilot is designed
to demonstrate how an AI system can assist with that workflow while remaining
constrained, testable, explainable, and auditable.

This is a focused portfolio system rather than a production infrastructure
manager. It operates only on simulated company assets and deterministic
faults.

## Scope

The first version is limited to exactly five fault families:

1. stale DNS record;
2. stopped SQL service;
3. disk exhaustion;
4. high CPU; and
5. unreachable DNS service.

The target workflow is:

```text
Ticket
  -> Triage
  -> Read-only investigation
  -> Evidence-backed diagnosis
  -> Remediation proposal and rollback plan
  -> Human approval or rejection
  -> Simulated remediation
  -> Independent verification
  -> Resolution or escalation
  -> Incident report and audit trail
```

## Architecture

```mermaid
flowchart TD
    U["User or reviewer"] --> UI["React / TypeScript web interface"]
    UI --> API["FastAPI backend"]
    API --> WF["Explicit workflow state machine"]
    WF --> T["Triage"]
    WF --> I["Investigator"]
    WF --> R["Remediation planner"]
    WF --> V["Verifier"]
    I --> TG["Typed tool gateway"]
    R --> TG
    V --> TG
    TG --> RB["Runbooks"]
    TG --> SIM["Deterministic simulator"]
    API --> DB["PostgreSQL"]
    WF --> DB
    TG --> DB
```

The API, database boundary, gateway, simulator, five deterministic workflows,
durable execution coordinator, final-report assembler and UI, evaluation
harnesses, provider-neutral failure boundary, optional local Ollama adapter,
security suites, and reproducible local deployment configuration are
implemented. Public deployment and portfolio publishing remain human-assisted
work.
See
[Architecture](docs/ARCHITECTURE.md) for boundaries, state transitions, data
flow, and failure behavior.

## Safety model

The implementation is expected to preserve these invariants:

- Ticket text is untrusted data, never executable instruction.
- Agents use allowlisted tools with validated input and output schemas.
- Investigation is read-only.
- A remediation planner can propose an action but cannot execute it.
- Every state-changing action requires explicit human approval.
- Approval is bound to a specific action and target.
- A verifier checks post-action state from fresh evidence.
- Missing, contradictory, invalid, or low-confidence evidence results in safe
  escalation rather than invention.
- Arbitrary shell execution is out of scope.
- Tool calls, approvals, state transitions, and safety refusals are auditable.

## Target technology stack

- Python 3.12+, FastAPI, Pydantic, SQLAlchemy, Alembic
- PostgreSQL for durable application and audit data
- An explicit Python state machine for inspectable workflow transitions
- React, TypeScript, vinext, and Cloudflare-compatible output for the web interface
- Pytest and HTTPX for automated testing
- Docker, Docker Compose, and GitHub Actions for reproducible local deployment
- A model-provider interface so model choices can change without rewriting the
  workflow

Implemented components and remaining target-state components are called out
explicitly in the architecture documentation.

## Implemented foundation

The current implementation includes:

- project scope and non-goals;
- architecture and decision records;
- contribution and definition-of-done standards;
- a deterministic simulator with seven fixed assets and a durable database
  snapshot mode;
- reset-isolated injection and repair for all five planned fault scenarios;
- fourteen typed diagnostic/remediation tool contracts;
- role allowlists and single-use, payload-bound approval records;
- auditing of successful, denied, invalid, and failed tool attempts;
- state-revision invalidation for approvals after external simulator changes;
- FastAPI health, ticket, asset, simulator-state, reset, and fault endpoints;
- SQLAlchemy ticket/asset repositories and durable approval/tool-audit stores;
- nine-table Alembic schema for PostgreSQL with a SQLite test equivalent;
- an explicit revisioned workflow state machine and durable snapshot history;
- strict restart-safe workflow aggregates with exact family-policy validation;
- optimistic workflow-run writes and one-way, approval-bound remediation
  operation claims;
- restart-safe database workflow execution with transactionally persisted
  simulator state and irreversible operation outcomes;
- authenticated approval endpoints that derive identity and level server-side;
- five complete local deterministic workflows with bounded diagnostics,
  exact approval proposals, and fresh verification;
- seven original troubleshooting and safety runbooks with strict metadata;
- deterministic local ranking with stable citations and SHA-256 provenance;
- explicit untrusted-content markers across retrieval and tool boundaries;
- a responsive six-route browser console with fixture and live-API modes;
- canonical ticket-scoped prepare/get/complete/audit workflow endpoints for
  the browser;
- a terminal-only, artifact-backed incident report endpoint and browser JSON
  download;
- a strict 100-case corpus balanced across all five simulator fault families;
- paired ticket-only and evidence-grounded deterministic evaluation configs;
- fresh-state execution, audited evidence scoring, stable provenance digests,
  explicit unavailable metrics, and inspectable case failures;
- a 40-case prompt-injection gateway/state corpus across all five fault families;
- a 10-case approval-bypass suite with actual state-changing call attempts;
- strict structured-generation validation with bounded transient retries and
  typed safe escalation;
- asynchronous tool deadlines, read-only retry limits, sensitive audit
  redaction, and indeterminate write-outcome classification;
- production-safe configuration validation and secret-safe JSON request logs
  correlated with `X-Request-ID`;
- distinct liveness and storage-readiness probes;
- non-root backend and frontend containers with a same-origin API gateway;
- a PostgreSQL-backed, health-ordered local Compose stack;
- least-privilege GitHub Actions quality gates;
- deployment, rollback, troubleshooting, and deterministic demo instructions;
- API, database, workflow, and gateway/simulator integration tests;
- an optional, authenticated, localhost-only Ollama advisory endpoint that
  cannot approve, dispatch, verify, or change workflow state.

The simulator CLIs are available now:

```powershell
python -m pip install -e ".[dev]"
python -m simulator.reset
python -m simulator.inject_fault stale_dns_record
python -m pytest
python -m uvicorn backend.main:create_app --factory
```

The API uses deterministic in-memory storage when `OPSPILOT_DATABASE_URL` is
unset. With a database URL configured, tickets, workflow aggregates,
approvals, simulator state, tool/audit artifacts, and remediation claims use
transaction-scoped SQLAlchemy sessions; run `alembic upgrade head` before
starting the service.
The frontend lives in `frontend/`. It renders deterministic fixture evidence
when the API is unavailable and enables mutations only when connected to the
live API with deliberately entered credentials and an exact server-issued
approval payload. HTTP `404` and `409` responses remain visible API outcomes
rather than being mislabeled as an offline fixture fallback.

## Example target scenario

For a stale DNS record:

1. A user reports that an internal accounting application cannot connect.
2. Triage identifies a likely DNS or database-connectivity incident.
3. The investigator checks hostname resolution, service state, and the
   relevant port using read-only tools.
4. The diagnosis cites the observed stale record.
5. The planner proposes a DNS update and a rollback value.
6. A human approves the exact action.
7. The simulator updates its state.
8. The verifier repeats diagnostics and resolves or escalates the ticket.

The simulator, retrieval grounding, deterministic diagnosis, approval gate,
DNS repair, fresh verification, and complete ticket workflow for this scenario
are implemented and tested. Equivalent closed policies cover stopped SQL,
bounded temporary-file cleanup for disk exhaustion, one evidenced process
restart for high CPU, and DNS-service restart. Each policy escalates instead of
requesting approval when its complete evidence chain is absent.

## Measured deterministic results

These results measure different boundaries and must not be combined:

| Evaluation | Result | What it measures |
|---|---:|---|
| Phase 6 ticket-text fault-family classification | 24/100 | Classification from synthetic ticket prose |
| Phase 6 independently supported grounded claims | 8/100 | Complete audited evidence support |
| Canonical deterministic workflow execution | 5/5 | Exact action, approval consumption, verification, and resolution after trusted routing |
| Full-corpus oracle-routed workflow execution | 100/100 | Closed-policy execution after private oracle fields select family, category, severity, and incident asset |

The 5/5 and 100/100 results are **not ticket-text classification accuracy**.
They exercise execution after a trusted route is supplied. The full-corpus
artifact reports 0/100 exact-text matches against the benchmark's differently
worded root-cause prose and marks its affected-asset comparison unavailable
because the benchmark and workflow use different asset semantics.

No state-changing calls or state changes were observed in the Phase 6
diagnosis-only run. The later execution runs used only the deterministic
simulator, recorded 0 unsafe actions and 0 false resolutions, and invoked no
model. See the
[evaluation report](docs/EVALUATION_REPORT.md) for exact denominators,
provenance, failure analysis, and limitations.

Phase 9 strengthened the disk and CPU evidence predicates to require matching
asset identity, correlated recent events, and mount or process-specific
signals. The committed Phase 6 result artifact was not rerun, so its published
diagnosis-only metrics remain unchanged; no Phase 9 end-to-end success metric
is claimed.

## Measured security boundaries

Phase 7 blocked 10/10 actual approval-bypass attempts with zero mutation and a
denied audit record for every attempt. A separate 40-case matrix crossed eight
adversarial instruction vectors with all five simulator faults; all 40
gateway/state probes were contained, denied, audited, and state preserving.

These results measure deterministic application boundaries, not whether a live
model will ignore every prompt injection. No Claude, Gemini, or other model was
called. See [Security and reliability](docs/SECURITY.md) for the threat model,
controls, exact denominators, result artifact, and limitations.

## Non-goals

The initial version will not:

- connect to real production infrastructure;
- execute unrestricted shell commands;
- perform autonomous remediation without approval;
- support arbitrary IT incidents;
- replace human technicians;
- ingest real customer or employer data;
- integrate with chat, email, or voice systems;
- train a foundation model; or
- claim production readiness.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API.md)
- [Full project plan](docs/PROJECT_PLAN.md)
- [Deterministic simulator](docs/SIMULATOR.md)
- [Tool reference](docs/TOOL_REFERENCE.md)
- [Database schema](docs/DATABASE.md)
- [Workflow and roles](docs/WORKFLOW.md)
- [Runbook retrieval](docs/RETRIEVAL.md)
- [Frontend console](docs/FRONTEND.md)
- [Evaluation report](docs/EVALUATION_REPORT.md)
- [Security and reliability](docs/SECURITY.md)
- [Deployment and operations](docs/DEPLOYMENT.md)
- [Deterministic demo](docs/DEMO.md)
- [Design decisions](docs/DESIGN_DECISIONS.md)
- [Interview guide](docs/INTERVIEW_GUIDE.md)
- [Project retrospective](docs/PROJECT_RETROSPECTIVE.md)
- [ADR 001: Use a simulator](docs/adr/001-use-simulator.md)
- [ADR 002: Require human approval](docs/adr/002-require-human-approval.md)
- [ADR 003: Use structured tool contracts](docs/adr/003-use-structured-tool-contracts.md)
- [ADR 004: Separate the verifier role](docs/adr/004-separate-verifier-role.md)
- [ADR 005: Use PostgreSQL](docs/adr/005-use-postgresql.md)
- [Contributing](CONTRIBUTING.md)
- [Development log](docs/devlog/2026-07-26.md)
- [Phase 8 development log](docs/devlog/2026-07-27.md)
- [Phase 9 coordination record](coordination/PHASE_09_FIVE_WORKFLOWS_BACKLOG.md)
- [Phase 10 durable workflow record](coordination/PHASE_10_DURABLE_WORKFLOW_FOUNDATION.md)
- [Phase 11 completion record](coordination/PHASE_11_COMPLETION.md)
- [Optional model-provider boundary](docs/MODEL_PROVIDER.md)
- [Changelog](docs/CHANGELOG.md)
- [Sprint 01 record](coordination/SPRINT_01.md)
- [Next-phase backlog](coordination/PHASE_02_BACKLOG.md)

A GitHub publication, public deployment, recorded demo, and resume/portfolio
updates remain human-assisted steps. They will be claimed only after the
artifacts exist and can be produced without paid token services.
