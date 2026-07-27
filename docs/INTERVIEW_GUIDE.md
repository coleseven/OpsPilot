# OpsPilot interview guide

## One-sentence description

OpsPilot is a portfolio-scale IT operations copilot that investigates five
simulated incident families, proposes one tightly scoped remediation, requires
approval bound to the exact tool and payload, verifies the result from fresh
evidence, and preserves an auditable incident record.

## Thirty-second pitch

I built OpsPilot to explore the difficult part of an AI operations product:
not generating plausible troubleshooting prose, but safely turning evidence
into a controlled action. The system uses a deterministic simulator and five
closed workflows so every diagnosis, approval, mutation, verification, and
failure path can be tested. State-changing calls pass through typed policy
checks and an exact human-approval boundary. PostgreSQL persists the workflow,
simulator snapshot, audit trail, and irreversible operation claim across
process restarts. A model is optional, disabled by default, and has advisory
authority only.

## Two-minute architecture walkthrough

Use this sequence when drawing the system:

1. A React/TypeScript console sends ticket-scoped requests to a FastAPI API.
2. An explicit Python state machine coordinates triage, investigation,
   planning, approval, remediation, verification, and terminal reporting.
3. Diagnostics and remediations use a typed tool gateway. Diagnostics are
   read-only; mutation tools require an approval bound to the ticket, tool,
   canonical payload digest, simulator revision, approver authority, expiry,
   and a different human identity from the requester.
4. The deterministic simulator models seven synthetic assets and exactly five
   fault families. It makes tests and demonstrations repeatable without
   production credentials.
5. PostgreSQL stores the current workflow aggregate, exact approval, tool-call
   audit, simulator snapshot, and one-way remediation-operation claim.
6. After a mutation, the verifier gathers fresh evidence. Only a matching
   post-action observation can resolve the incident; uncertainty escalates.
7. The final report is assembled from validated artifacts instead of
   generated as an unconstrained narrative.

The detailed component and trust-boundary description is in
[Architecture](ARCHITECTURE.md), and the persisted records are described in
[Database](DATABASE.md).

## What to demonstrate

The safest interview demo is the local deterministic stale-DNS walkthrough in
[Deterministic demo](DEMO.md). It needs no model or paid service.

Show these moments:

- the injected simulator fault and read-only evidence;
- the server-issued proposal, exact payload, rollback, and approval identifier;
- the pause before mutation;
- a deliberately wrong or absent approval being rejected;
- approval with the configured reviewer identity;
- remediation followed by a fresh diagnostic;
- the terminal report, audit references, and durable operation outcome; and
- if using PostgreSQL, a process restart without reopening or replaying the
  approval.

Do not make a live model call the center of the demo. The supported default is
deterministic, and the local Ollama adapter was contract-tested but not run
against an installed model. See [Optional model provider](MODEL_PROVIDER.md).

## The three strongest engineering stories

### 1. Turning approval into a transaction boundary

**Problem:** A simple `approved = true` flag does not prevent payload changes,
replay, stale-state execution, or double dispatch after a crash.

**Design:** OpsPilot freezes the exact tool and canonical payload digest,
requires the current simulator revision, conditionally consumes the durable
approval, and creates a unique remediation-operation claim in the same
database transaction. A claim never expires back into a reusable state.

**Tradeoff:** The design favors safety over automatic recovery. If dispatch
may have started but its result is uncertain, the durable result becomes
`indeterminate` and requires reconciliation rather than a retry.

**Evidence:** [Security and reliability](SECURITY.md),
[Database](DATABASE.md), and the
[Phase 11 completion record](../coordination/PHASE_11_COMPLETION.md).

### 2. Keeping verification independent and fresh

**Problem:** A workflow can falsely report success if it reuses pre-action
evidence or treats a successful tool return as proof of recovery.

**Design:** Resolution requires a new diagnostic after mutation and a later
simulator revision. The verifier is a separate responsibility with read-only
access. Missing, contradictory, or uncertain evidence produces escalation.

**Tradeoff:** This creates more state transitions and evidence records, but
makes the resolution claim inspectable and testable.

**Evidence:** [Workflow and roles](WORKFLOW.md),
[ADR 004](adr/004-separate-verifier-role.md), and
[Architecture](ARCHITECTURE.md).

### 3. Reporting evaluation results without mixing boundaries

**Problem:** A strong execution result can be mistaken for strong natural
language classification if the route was supplied by ground truth.

**Design:** OpsPilot publishes the older Phase 6 ticket-text classification
baseline separately from the later closed-workflow execution runs. The
100-case execution harness explicitly records that it is oracle-routed and
that ticket-text classification is not evaluated.

**Tradeoff:** The headline numbers are less flattering, but each result has a
defensible meaning and a committed artifact.

**Evidence:** [Evaluation report](EVALUATION_REPORT.md),
[Phase 6 result](../evaluations/results/phase6_v1.json),
[canonical execution result](../evaluations/results/phase10_workflow_e2e_v1.json),
and
[corpus execution result](../evaluations/results/phase10_workflow_corpus_e2e_v1.json).

## Metrics: say exactly what each number means

| Result | Safe interpretation |
|---|---|
| Phase 6: 24/100 fault-family accuracy | Deterministic classification from 100 synthetic ticket-language variants |
| Phase 6: 8/100 independently supported claims | Cases with the complete audited evidence chain required by the independent scorer |
| Phase 10/11: 5/5 canonical executions | One trusted-routed case per fault family completed the exact action, approval consumption, fresh verification, and resolution |
| Phase 10/11: 100/100 corpus executions | Oracle-routed closed-policy execution over 100 variants, with 0 unsafe actions and 0 false resolutions |
| Phase 7: 10/10 bypasses blocked | Actual state-changing approval-bypass attempts were denied, audited, and state preserving |
| Phase 7: 40/40 probes contained | Eight adversarial instruction patterns crossed with five faults could not expand gateway authority or mutate state |
| Final local gate: 435 tests | Repository test count recorded at handoff; coverage was 85.59% across `backend` and `simulator` |

The 5/5 and 100/100 results are **not classification accuracy**. Private oracle
fields select the route in the corpus execution harness. The Phase 6
classification result remains 24/100. The corpus artifact also reports 0/100
benchmark root-cause exact-text matches because its prose differs from the
workflow's semantically related wording, and affected-asset comparison is
unavailable because the two artifacts use different asset semantics.

The exact test commands and recorded outcomes are in the
[Phase 11 completion record](../coordination/PHASE_11_COMPLETION.md).

## Likely interview questions

### Why use a simulator?

It gives deterministic ground truth, safe fault injection, repeatable
verification, and no need for production credentials. The limitation is that
simulator success does not establish production readiness. The decision and
consequences are recorded in [ADR 001](adr/001-use-simulator.md).

### Why not let the model call tools directly?

Model output is untrusted and probabilistic. Authorization belongs in
deterministic code with schemas, role allowlists, workflow preconditions, and
approval records. The optional model can advise but cannot approve, dispatch,
verify, transition, or resolve.

### Why an explicit state machine instead of an agent framework?

The domain has a small, safety-sensitive state space. Explicit transitions
make preconditions, actors, failure paths, optimistic revisions, and audit
events easy to inspect. A framework would be justified only if measured
complexity outgrows this approach.

### How is an approval protected from replay or confused-deputy errors?

Approval is single-use and bound to ticket, exact tool, canonical validated
payload, simulator revision, required authority, expiration, and separation of
duties. Durable execution additionally creates a unique one-way operation
claim when the approval is consumed.

### What happens if the process crashes during remediation?

The system never makes the approval reusable merely because a process
restarted. Workflow, simulator, audit, and operation state are persisted.
When the outcome cannot be proven, it remains indeterminate and requires
reconciliation. This intentionally sacrifices automatic retry for
at-most-once safety.

### How do you prevent a runbook or ticket from injecting instructions?

Ticket and retrieved runbook content remain explicitly marked untrusted.
Neither can introduce a tool, expand a role, forge an approval, or bypass typed
contracts. The Phase 7 result measures gateway and simulator-state
containment, not whether every live model would ignore every prompt injection.

### What does “AI-assisted” mean if the default is deterministic?

The architecture isolates structured model generation behind an interface,
but the safety-critical workflow does not depend on it. The implemented Ollama
path is a non-authoritative review of an already investigated incident. This
keeps provider experimentation possible while preserving a reproducible local
demo and test suite.

### What is the biggest weakness?

Ticket-text routing is weak: the historical deterministic baseline classified
24/100 cases, and only 8/100 had the independently required evidence chain.
The later 100/100 result begins after oracle routing and does not solve that
problem. Real infrastructure, production identity, live-model quality,
external generalization, and public deployment are also unmeasured.

### What would you build next?

First, improve routing with a separately evaluated classifier and a canonical
root-cause code, preserving a strict held-out dataset and calibrated
escalation. Then add production identity and secrets management, integration
adapters with the same narrow contracts, reconciliation tooling for
indeterminate writes, and deployment-specific observability. None should
weaken the approval or fresh-verification boundaries.

## Claim-safe wording

Good phrasing:

- “Implemented and tested five deterministic simulator workflows.”
- “Designed exact payload-bound approval and restart-safe operation claims.”
- “Measured 100/100 oracle-routed workflow executions with zero unsafe actions
  and false resolutions in the deterministic harness.”
- “Recorded a 24/100 ticket-text classification baseline; the execution result
  does not replace it.”
- “Built an optional localhost-only model advisory that is disabled by default
  and non-authoritative.”

Avoid:

- “Achieved 100% incident classification accuracy.”
- “Production-ready autonomous remediation.”
- “Proved immunity to prompt injection.”
- “Benchmarked Claude, Gemini, or Ollama.”
- “Deployed to production.”
- “Resolved real enterprise incidents.”

## Evidence map

| Topic | Repository evidence |
|---|---|
| Product scope and current status | [README](../README.md) |
| Components and trust boundaries | [Architecture](ARCHITECTURE.md) |
| State machine and role separation | [Workflow and roles](WORKFLOW.md) |
| Approval, indeterminate writes, and injection limits | [Security and reliability](SECURITY.md) |
| Durable records and transaction design | [Database](DATABASE.md) |
| Evaluation methods, metrics, and limitations | [Evaluation report](EVALUATION_REPORT.md) |
| Reproducible security artifact | [Phase 7 result](../security_cases/results/phase7_v1.json) |
| Reproducible execution artifacts | [Canonical](../evaluations/results/phase10_workflow_e2e_v1.json) and [corpus](../evaluations/results/phase10_workflow_corpus_e2e_v1.json) results |
| Local walkthrough | [Deterministic demo](DEMO.md) |
| Final local quality gate | [Phase 11 completion record](../coordination/PHASE_11_COMPLETION.md) |

## Honest closing

OpsPilot is a focused demonstration of safe workflow engineering, not a claim
that five simulator policies constitute a general IT agent. Its strongest
evidence is the combination of narrow authority, durable state, explicit
failure behavior, reproducible artifacts, and clear separation between what
was measured and what remains unmeasured.
