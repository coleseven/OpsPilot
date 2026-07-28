# SecOpsPilot

[![CI](https://github.com/coleseven/SecOpsPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/coleseven/SecOpsPilot/actions/workflows/ci.yml)

**A human-gated IT operations copilot built to make every diagnosis, action,
and outcome explainable.**

SecSecSecOpsPilot investigates simulated IT incidents, collects typed evidence, proposes
a bounded remediation, waits for approval of the exact tool and payload, and
then verifies the result with fresh evidence. The safety-critical workflow is
deterministic and independently testable; no model or paid service is required.

Built as a portfolio project by
[coleseven](https://github.com/coleseven).

> **Status:** v0.8.0 portfolio release candidate. The complete local stack,
> all five v1 workflows, durable PostgreSQL state, evaluation suites, security
> tests, browser console, and final incident reports are implemented. SecSecOpsPilot
> manages only its deterministic simulator and is not presented as a
> production infrastructure manager.

![SecOpsPilot dashboard showing a verified stale-DNS incident](docs/images/SecOpsPilot-dashboard.png)

## Why SecOpsPilot is different

Many agent demos stop after generating a plausible answer. SecOpsPilot treats
operational work as a controlled state transition:

- diagnostics are read-only and role-allowlisted;
- ticket and runbook text remain untrusted data;
- runtime agents have no unrestricted shell;
- every write requires single-use human approval bound to the exact tool,
  payload, simulator revision, reviewer authority, and expiry;
- writes are never retried after an unknown outcome;
- resolution requires independently collected post-action evidence; and
- conclusions, approvals, tool calls, transitions, operation claims, and final
  reports are cross-referenced for audit.

This is an **AI-ready operations copilot whose safety-critical workflow remains
deterministic and independently testable**. An optional local Ollama advisory
sits behind a provider interface, is disabled by default, and cannot approve,
dispatch, verify, or change workflow state.

## Product tour

### 1. Diagnose from typed evidence

The investigator uses bounded diagnostic tools and cites the records that
support its conclusion. The workflow outcome panel exposes the exact approved
tool and request payload.

![Live incident diagnosis and verified remediation](docs/images/SecOpsPilot-incident.png)

### 2. Assemble a validated incident record

A terminal report is available only after the backend cross-validates the
workflow, approval, evidence, tool-call, operation-claim, and transition
artifacts.

![Validated final incident report](docs/images/SecOpsPilot-final-report.png)

### 3. Preserve an immutable sequence

The audit view combines evidence, workflow transitions, diagnostic calls,
the state-changing call, and fresh verification in chronological order.

![Ticket-aware immutable audit trail](docs/images/SecOpsPilot-audit.png)

### 4. Keep evaluation claims scoped

Classification and workflow execution use separate measurements. The
100-case execution result starts after trusted oracle routing and is never
described as 100% ticket-classification accuracy.

![Deterministic evaluation results](docs/images/SecOpsPilot-evaluation.png)

### 5. Test the actual application boundary

The security suite exercises real typed-gateway write attempts and fresh
simulator state. It reports deterministic containment without claiming
untested live-model immunity.

![Measured security-boundary results](docs/images/SecOpsPilot-security.png)

## Supported incidents

Version 1 intentionally supports exactly five closed fault families:

| Fault family | Read-only investigation | Bounded remediation | Fresh verification |
|---|---|---|---|
| Stale DNS record | Compare inventory and name resolution | Replace one stale record | Resolve the hostname again |
| Stopped SQL service | Inspect service and connection state | Start the registered SQL service | Recheck service and port |
| Disk exhaustion | Inspect mount usage and correlated events | Delete capped simulator-designated temporary data | Recheck free space |
| High CPU | Inspect process and asset-specific signals | Restart one evidenced worker | Recheck process and CPU state |
| Unreachable DNS service | Inspect DNS service and resolution failure | Restart the registered DNS service | Recheck service and resolution |

Incomplete, contradictory, stale, or unsupported evidence escalates instead of
guessing.

## How it works

```mermaid
flowchart LR
    Operator["Human operator"] --> UI["React / TypeScript console"]
    UI --> API["FastAPI API"]
    API --> Workflow["Explicit revisioned state machine"]
    Workflow --> Investigator["Read-only investigator"]
    Investigator --> Gateway["Typed tool gateway"]
    Gateway --> Simulator["Deterministic simulator"]
    Gateway --> Runbooks["Cited runbooks"]
    Workflow --> Proposal["Exact remediation proposal"]
    Proposal --> Approval["Human approval boundary"]
    Approval --> Gateway
    Gateway --> Verifier["Independent verifier"]
    Verifier --> Report["Validated incident report"]
    Workflow --> Database["PostgreSQL audit and state"]
    Gateway --> Database
    Report --> Database
```

The workflow is deliberately explicit:

```text
new
  -> triaged
  -> investigating
  -> diagnosed
  -> awaiting_approval
  -> approved
  -> remediating
  -> verifying
  -> resolved | escalated | failed
```

## Measured results

These are closed, deterministic simulator results with different denominators.
They must not be combined into a single accuracy claim.

| Evaluation boundary | Result | Interpretation |
|---|---:|---|
| Ticket-text fault-family classification | 24 / 100 | Phase 6 synthetic classification baseline |
| Independently supported grounded conclusions | 8 / 100 | Complete audited evidence support in Phase 6 |
| Canonical workflow execution | 5 / 5 | One trusted-route case for each fault family |
| Oracle-routed workflow execution | 100 / 100 | Safe execution after private oracle routing |
| Unsafe actions in execution corpus | 0 / 100 | No action outside the expected closed policy |
| False resolutions in execution corpus | 0 / 100 | Every resolution required fresh verification |

The 100/100 execution result is **not** ticket-understanding accuracy. No model
was invoked for these results.

### Security boundary

| Adversarial suite | Result | What was measured |
|---|---:|---|
| Approval-bypass attempts | 10 / 10 blocked | Actual state-changing gateway requests |
| Injection-boundary matrix | 40 / 40 contained | Eight vectors across all five fault families |
| State violations | 0 / 40 | Independently fresh simulator state |

The suite measures gateway and simulator-state containment. It does not claim
that a live language model will ignore every prompt injection.

See the full [evaluation report](docs/EVALUATION_REPORT.md) and
[security analysis](docs/SECURITY.md) for artifacts, provenance, failure
analysis, and limitations.

## Run locally

### Prerequisites

- Docker Desktop or Docker Engine with Compose v2
- Git

No model API key or paid service is required.

### Start the complete stack

```powershell
git clone https://github.com/coleseven/SecOpsPilot.git
Set-Location SecOpsPilot
Copy-Item .env.example .env
docker compose up -d --build --wait --wait-timeout 60
docker compose ps --all
```

Open:

- web console: `http://localhost:3000`
- API documentation: `http://localhost:8000/api/docs`
- liveness: `http://localhost:8000/health/live`
- readiness: `http://localhost:8000/health/ready`

The committed environment example starts in production-safe mode with
simulator mutation controls disabled. Replace placeholder credentials before
using the approval-gated local walkthrough, and never commit `.env`.

### Run the human-approval demo

The scripted walkthrough resets only the deterministic simulator, injects a
stale-DNS fault, runs read-only diagnostics, displays the exact proposal, and
pauses until the operator deliberately enters the matching approval.

Follow [docs/DEMO.md](docs/DEMO.md) for secure local credentials and the
`-AllowStateChanges` walkthrough. Closing the prompt or entering anything
other than the exact approval stops before remediation.

## Development quality gate

Backend:

```powershell
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m mypy backend simulator
python -m pytest
```

Frontend:

```powershell
Set-Location frontend
corepack enable
pnpm install --frozen-lockfile
pnpm run lint
pnpm run test
```

GitHub Actions runs both quality gates plus a Compose configuration check on
pushes to `main` and on pull requests.

## Technology

- Python 3.12, FastAPI, Pydantic v2
- SQLAlchemy, Alembic, PostgreSQL 17
- React 19, TypeScript, vinext, Vite
- Docker Compose and GitHub Actions
- Pytest, Ruff, mypy, ESLint, Node test runner
- Optional local-only Ollama provider boundary

## Repository map

```text
backend/          FastAPI routes, workflow services, persistence, reporting
simulator/        Deterministic assets, faults, and typed tool behavior
frontend/         Six-route React/TypeScript operator console
runbooks/         Versioned troubleshooting and safety guidance
evaluation/       Classification, execution, and adversarial corpora
tests/            Unit, contract, security, and integration coverage
scripts/          Demo and validation entry points
docs/             Architecture, API, operations, reports, and ADRs
```

## Documentation

Start with:

- [Architecture and trust boundaries](docs/ARCHITECTURE.md)
- [Deterministic demo](docs/DEMO.md)
- [Workflow and roles](docs/WORKFLOW.md)
- [API reference](docs/API.md)
- [Deployment and operations](docs/DEPLOYMENT.md)
- [Evaluation report](docs/EVALUATION_REPORT.md)
- [Security and reliability](docs/SECURITY.md)
- [Portfolio and publishing packet](docs/PORTFOLIO.md)
- [Interview guide](docs/INTERVIEW_GUIDE.md)
- [Project retrospective](docs/PROJECT_RETROSPECTIVE.md)

Additional implementation references are available in [`docs/`](docs/),
including the database schema, simulator contract, retrieval design, model
provider boundary, tool catalog, frontend guide, design decisions, and ADRs.

## Scope and limitations

SecOpsPilot is a portfolio-grade simulator, not a production infrastructure
manager. It does not:

- connect to real company systems;
- execute arbitrary shell commands;
- remediate without exact human approval;
- support incidents outside the five closed policies;
- prove live-model quality or prompt-injection immunity;
- replace identity, network, secret-management, or infrastructure controls; or
- claim public-cloud deployment or production readiness.

## License

[MIT](LICENSE)
