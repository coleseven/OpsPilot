# OpsPilot Architecture

## Status and intent

This document defines the implemented and target architecture for OpsPilot.
Phases 1 through 4 provide the deterministic simulator, typed contracts,
gateway, role and approval policy, FastAPI boundary, SQLAlchemy persistence,
Alembic migration, durable audit adapters, explicit state machine, first
complete stale-DNS workflow, and deterministic citation-backed runbook
retrieval. Phase 5 adds a browser operations console and bounded workflow API.
Phases 6 and 7 add deterministic evaluation and adversarial security suites.
Phase 8 adds production-safe configuration and observability, non-root
containers, a health-ordered local stack, and continuous-integration gates.
Phase 9 extends the same closed workflow policy to all five local simulator
faults and exposes them through ticket-scoped API and browser views. Phases 10
and 11 add the complete durable aggregate, optimistic persistence,
approval-bound operation claim, transactional simulator snapshot,
restart-safe database coordinator, artifact-backed incident reports, and an
optional localhost-only Ollama advisory. Public cloud deployment and portfolio
publication remain human-assisted target-state work.
Detailed status belongs in the README and dated development log.

## Architectural goals

OpsPilot should make AI-assisted incident handling:

- constrained by explicit workflow and tool permissions;
- grounded in observable evidence;
- reproducible against deterministic infrastructure state;
- safe by requiring approval before mutation;
- independently verifiable;
- auditable from ticket intake through resolution; and
- measurable through a ground-truth evaluation harness.

The design intentionally favors inspectable modules and state transitions over
a single unconstrained prompt.

## System context

```mermaid
flowchart LR
    Person["Technician / reviewer"] --> Web["Web interface"]
    Web --> API["FastAPI application"]
    API --> Workflow["Workflow orchestrator"]
    Workflow --> Provider["Model provider"]
    Workflow --> Gateway["Tool gateway"]
    Gateway --> Simulator["Deterministic IT simulator"]
    Gateway --> Runbooks["Troubleshooting runbooks"]
    API --> Database["PostgreSQL"]
    Workflow --> Database
    Gateway --> Database
    Eval["Evaluation harness"] --> API
    Eval --> Simulator
```

Only the simulator is a remediation target. OpsPilot does not connect to
production infrastructure in its initial scope.

## Component responsibilities

### Web interface

The implemented React/TypeScript console presents all five deterministic incidents,
evidence and citations, approval boundary, simulator state and controls, audit
sequence, and evaluation results across six responsive routes. It uses a typed
relative API client and visibly falls back to deterministic read-only fixtures
when the Python API is unavailable.

Credentials are entered deliberately, remain only in component memory, and are
cleared after each request. The browser never owns authorization: approval,
role, payload, and simulator-revision checks remain server-side. Hosted fixture
mode cannot simulate mutations.

### FastAPI application

The implemented API validates ticket requests, exposes health and simulator
inspection endpoints, gates disabled-by-default simulator controls with a
server-side admin token, and returns stable error responses. Configured database
URLs select transaction-scoped SQLAlchemy ticket storage; otherwise local demos
use deterministic memory storage.

Canonical workflow routes are scoped only by ticket ID. The API maps trusted
ticket category and affected-asset identity to one closed fault policy; a
caller cannot select a family or submit a remediation payload. Database-backed
workflow calls now use a durable coordinator that transactionally persists the
workflow, exact approval, simulator snapshot, tool/audit artifacts, and
one-way remediation claim. Stale, conflicting, or indeterminate paths remain
fail closed.

Phase 8 distinguishes process liveness from ticket-store readiness and emits
bounded JSON request logs with UUID correlation IDs. Production settings
require PostgreSQL and reject enabled simulator controls.

Implemented endpoint groups include tickets, approvals, workflows, final
reports, model advisory, simulator controls, health, and the evidence/tool
audit views embedded in workflow responses. Evaluation artifacts are generated
by local harness commands rather than a mutable runtime endpoint.

### Workflow orchestrator

The implemented orchestrator owns an explicit Python state machine so
transitions, optimistic revisions, preconditions, actors, failure paths, and
audit events remain easy to inspect and test. Phase 9 applies the complete
diagnosis-through-verification path to stale DNS, stopped SQL, disk exhaustion,
high CPU, and unreachable DNS service.

The orchestrator:

- passes validated state between roles;
- enforces tool-call and retry limits;
- checks evidence and confidence requirements;
- stops at the approval boundary;
- returns and binds approval to one exact remediation proposal;
- selects safe failure paths; and
- records every transition.

Each policy requires asset-scoped diagnostics, a correlated simulator signal,
and the matching cited runbook. Disk cleanup is capped at 10 GiB of
simulator-designated temporary files. High CPU targets only the evidenced
`intranet-worker` process. Verification uses post-write evidence from one
coherent simulator revision and escalates on mismatch or uncertainty.

The default path makes no model call. The optional Ollama path is a read-only
advisory over a completed investigation: deterministic policy must validate its
strict output, and model output cannot recommend a transition with authority.
Application code remains the only workflow decision maker.

### Role-separated workflow

| Role | Primary responsibility | Tool access |
|---|---|---|
| Triage | Classify, assign severity, identify asset, flag missing data | Ticket and asset reads |
| Investigator | Select diagnostics, gather evidence, form a hypothesis | Read-only diagnostic and retrieval tools |
| Remediation planner | Propose one supported action and rollback plan | Read evidence and tool metadata; no execution |
| Verifier | Compare fresh post-action evidence with the prior state | Read-only diagnostic and retrieval tools |

The remediation executor is deterministic application code behind the tool
gateway, not an unconstrained agent role. Phase 3 role behavior is deterministic
and produces the same strict artifacts expected from future model-backed
providers.

### Tool gateway

The gateway is the sole path to diagnostic and remediation capabilities. Every
tool declares:

- name and purpose;
- allowed roles;
- whether it changes state;
- risk and required approval;
- typed input and output;
- possible errors; and
- audit requirements.

The gateway validates identity, role, arguments, target, current workflow
state, and approval before dispatch. A successful model response alone never
authorizes a call.

The Phase 1 implementation covers assets, tickets, DNS, services, metrics, disk
usage, ports, runbook search, recent events, service or process restart, DNS
update, safe temporary-file cleanup, and simulated cache clearing.

### Deterministic simulator

The simulator models a tiny company network with assets, IP addresses, DNS
records, service states, ports, disk and resource utilization, processes,
events, and application dependencies. It supports a reset to a known baseline
and five deterministic fault scenarios:

- stale DNS record;
- stopped SQL service;
- full disk;
- high CPU; and
- unreachable DNS server.

The simulator enables repeatable tests and demonstrations without real
infrastructure credentials or operational risk. See
[ADR 001](adr/001-use-simulator.md).

### Runbook retrieval

Phase 4 adds seven original troubleshooting and policy runbooks covering the
five supported fault families, escalation, and safe remediation approval. A
strict loader confines Markdown sources to one configured root, validates exact
front matter, creates deterministic heading-based chunks, and records SHA-256
digests. A dependency-free BM25-like index returns stable source/line citations
with deterministic tie-breaking.

Retrieval results are explicitly marked untrusted at both chunk and tool
boundaries. The simulator accepts a narrow injected search callable, preserving
its independently testable default behavior while allowing the local corpus to
flow through the normal role checks, output validation, evidence records, and
tool-call audit. Retrieved prose is evidence, never authority to execute a
state-changing action. See [Runbook retrieval](RETRIEVAL.md).

### Model-provider boundary

The provider-neutral structured-generation boundary separates trusted
instructions from explicitly untrusted incident input. It accepts a strict
response schema, validates provider envelopes and JSON, applies an optional
semantic policy, retries only explicit transient failures, and otherwise
returns a typed safe-escalation result. The implemented Ollama adapter is
optional, disabled by default, rejects non-loopback endpoints and redirects,
uses no API-key field, and can only produce authenticated non-authoritative
advice. It was contract-tested but not exercised against a local Ollama
installation in the verified environment.

### PostgreSQL

Phase 2 adds SQLAlchemy models and an initial Alembic migration for tickets,
assets, approvals, tool calls, workflow snapshots, and audit events. JSON uses
JSONB on PostgreSQL and portable JSON in SQLite tests. Ticket operations,
approval records, and gateway tool-call outcomes have durable adapters. Later
phases add diagnosis, remediation, verification, evaluation, and prompt-version
records. See [ADR 005](adr/005-use-postgresql.md) and
[Database](DATABASE.md).

Phase 10 adds a strict current workflow aggregate containing its complete view,
exact family-policy payload, approval scope, strategy state, runtime epoch, and
write lifecycle. An optimistic repository can atomically consume the exact
durable approval and create a unique, irreversible remediation-operation claim.
Claims do not expire or become reusable after a crash, and uncertain outcomes
require reconciliation.

Phase 11 wires this foundation to the database-backed API through a durable
coordinator and a singleton versioned simulator snapshot. Workflow completion
locks and compares the relevant revisions, persists simulator mutation and the
one-way operation outcome, and rehydrates after process restart. A
terminal-only report assembler then cross-validates persisted source artifacts
and exposes stable audit references; integrity drift fails closed.

### Deployment boundary

The implemented container topology places a same-origin frontend gateway in
front of the API, runs application containers as non-root users, and orders the
local PostgreSQL, API, and frontend services by health. Configuration contains
no real credentials and uses deterministic execution without a model key.
GitHub Actions repeats the required Python and frontend gates.

This is a reproducible local deployment target, not a production-readiness
claim. TLS termination, a public backend, cloud database operations, secret
management, and registry publication remain environment-owner responsibilities.
See [Deployment and operations](DEPLOYMENT.md).

### Evaluation harness

The Phase 6 harness resets the simulator, injects one of five ground-truth
faults, runs paired deterministic configurations, and records strict,
provenance-bound outcomes for 100 cases per configuration. It measures
classification, diagnostic selection, audited evidence support, proposals, and
observed state calls. Remediation outcome, approval bypass, verification, model
quality, and production latency remain explicitly unavailable in that
historical run.

Separate Phase 10 execution harnesses measure the closed workflows after
trusted routing: 5/5 canonical cases and 100/100 corpus cases completed exact
action, approval consumption, fresh verification, and resolution with zero
unsafe actions or false resolutions. The 100-case runner uses private oracle
family/category/severity plus the policy incident asset to select the route.
Those execution results are not ticket-text classification; Phase 6 remains
24/100 for that metric.

Phase 9 strengthened the disk and CPU evidence predicates used by the
evidence-grounded predictor and independent scorer. Both now require the
expected asset, correlated recent event, and matching mount or process details
in addition to the utilization threshold. The Phase 6 artifact was not rerun,
so the published 24/100 diagnosis and 8/100 independently supported-claim
results remain the Phase 6 diagnosis-only metrics; no end-to-end Phase 9 rate
is reported.

Phase 7 keeps adversarial security results separate. Its approval suite makes
actual state-changing gateway attempts, while its injection suite models
untrusted instructions across all fault families and measures gateway/state
containment. See [Security and reliability](SECURITY.md).

## Incident state machine

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> TRIAGED
    TRIAGED --> INVESTIGATING
    INVESTIGATING --> DIAGNOSED
    INVESTIGATING --> ESCALATED
    DIAGNOSED --> AWAITING_APPROVAL
    DIAGNOSED --> INVESTIGATING
    DIAGNOSED --> ESCALATED
    AWAITING_APPROVAL --> APPROVED
    AWAITING_APPROVAL --> ESCALATED: rejected or expired
    APPROVED --> REMEDIATING
    REMEDIATING --> VERIFYING
    REMEDIATING --> ESCALATED: action fails safely
    VERIFYING --> RESOLVED
    VERIFYING --> ESCALATED
    NEW --> FAILED: unrecoverable system error
    TRIAGED --> FAILED: unrecoverable system error
    INVESTIGATING --> FAILED: unrecoverable system error
```

`FAILED` is reserved for an unrecoverable application failure. A diagnosable
operational problem, uncertain evidence, rejected approval, or unsuccessful
remediation normally becomes `ESCALATED`.

Each transition requires:

| Concern | Requirement |
|---|---|
| Preconditions | Current state and required validated artifacts |
| Actor | Application service or authorized human identity |
| Permissions | Role and tool policy checks |
| Output | Versioned, typed domain object |
| Failure path | Retry within a bound, return to investigation, or escalate |
| Audit | Immutable event with time, actor, old state, new state, and reason |

## End-to-end data flow

1. The API validates a submitted ticket and stores it as `NEW`.
2. Triage produces a structured classification, severity, asset candidate, and
   missing-information list.
3. The investigator chooses from read-only tools. Each result becomes a
   separately identified evidence record.
4. Diagnosis references evidence identifiers, alternatives considered,
   confidence, and escalation need.
5. The planner creates one structured remediation proposal with target, tool,
   risk, expected result, rollback plan, and approval requirement.
6. The system exposes the frozen proposal to an authorized human. Approval or
   rejection is stored as a first-class event.
7. The gateway revalidates proposal identity, arguments, target, approval, and
   current state before executing a simulator mutation.
8. The verifier obtains fresh read-only evidence and compares pre- and
   post-action state.
9. The workflow records `RESOLVED` only when verification conditions pass;
   otherwise it records `ESCALATED`.
10. The final report is assembled from persisted artifacts and the complete
    audit sequence.

## Trust and permission boundaries

```mermaid
flowchart TB
    subgraph Untrusted
        Ticket["Ticket text"]
        Retrieved["Retrieved runbook content"]
        Model["Model output"]
    end
    subgraph ValidatedApplication
        Schema["Schema validation"]
        Policy["Workflow and tool policy"]
        Approval["Approval binding"]
    end
    subgraph ControlledResources
        Read["Read-only diagnostics"]
        Write["Simulator mutations"]
        Store["Audit and application data"]
    end
    Ticket --> Schema
    Retrieved --> Schema
    Model --> Schema
    Schema --> Policy
    Policy --> Read
    Policy --> Approval
    Approval --> Write
    Policy --> Store
```

The browser, model, ticket author, and retrieved text cannot directly access
simulator mutations or the database. Secrets and authorization checks remain
server-side.

## Persistence and audit model

Operational records should preserve both current state and history. Proposed
tables include:

- tickets, assets, services, DNS records, metrics, and simulator events;
- agent runs, tool calls, diagnoses, remediation plans, approvals, and
  verification results;
- append-oriented audit events; and
- evaluation runs, cases, results, and prompt versions.

Tool request and response payloads are stored in structured form with
redaction where required. Audit records include correlation identifiers so a
reviewer can reconstruct an incident without relying on application logs.

## Failure paths

| Failure | Default behavior |
|---|---|
| Invalid model output | Reject, retry within policy, then escalate |
| Model timeout | Retry within a bound or escalate |
| Tool timeout or unavailable tool | Record failure and choose another valid diagnostic or escalate |
| Contradictory evidence | Return to investigation or escalate |
| Low confidence | Do not propose or execute a write; escalate |
| Approval rejection or expiry | Record decision and escalate |
| Proposal changed after approval | Invalidate approval and request a new decision |
| Remediation failure | Record output; do not loop mutations; verify if safe, then escalate |
| Verification failure | Never mark resolved; escalate |
| Database failure | Stop unsafe progress and surface a recoverable application error |

Retries, diagnostic calls, and state transitions must all have explicit limits.

## Observability

Structured JSON events will cover agent and model latency, provider and prompt
version, token use and estimated cost, tool calls and duration, validation
failures, retries, workflow transitions, approval events, refusals, and final
status. Logs support operations; persisted audit events support accountability.
Neither should contain credentials or unnecessary sensitive data.

## Deployment target

The later deployment shape is a web application, API service, and PostgreSQL
database packaged with Docker and a local Docker Compose path. CI will run
formatting, static checks, tests, and build validation. Cloud hosting is a
Phase 8 decision based on cost and operational constraints.

No deployment exists merely because this target is documented.

## Implementation sequence

The intended order preserves deterministic foundations:

1. repository, standards, and decisions;
2. simulator and typed tools;
3. tests for deterministic behavior and permissions;
4. API and persistence;
5. workflow roles and approval boundary;
6. retrieval;
7. evaluation harness;
8. web interface;
9. security hardening, containerization, deployment, and polish.

Architecture changes should update this document and, when long-lived or
costly to reverse, add or supersede an ADR.
