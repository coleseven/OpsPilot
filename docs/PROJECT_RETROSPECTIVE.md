# OpsPilot project retrospective

## Outcome

OpsPilot reached its intended local technical scope for exactly five v1 fault
families: stale DNS, stopped SQL service, disk exhaustion, high CPU, and an
unreachable DNS service. Each family has a deterministic
diagnosis-through-verification workflow, a narrowly scoped remediation,
payload-bound human approval, fresh post-action verification, durable
PostgreSQL execution, and an artifact-backed final report.

The result is a credible portfolio system for discussing safety,
explainability, persistence, testing, and evaluation. It is not a production
infrastructure manager, a general IT agent, or evidence of live-model quality.
The completed scope and final local gate are recorded in the
[Phase 11 completion record](../coordination/PHASE_11_COMPLETION.md).

## What was built

- A deterministic simulator with seven synthetic assets and five reset-isolated
  fault families.
- Fourteen typed diagnostic and remediation contracts behind a role-aware tool
  gateway.
- An explicit, revisioned workflow state machine with bounded diagnostics and
  conservative escalation.
- Seven original, versioned runbooks with deterministic retrieval and stable
  citations.
- Single-use approval bound to ticket, exact tool, validated payload digest,
  simulator revision, authority, expiry, and separation of duties.
- A durable coordinator that persists the simulator snapshot, workflow
  aggregate, audit records, approval consumption, and irreversible operation
  outcome across restart.
- A terminal report assembled from persisted evidence rather than generated
  prose.
- A FastAPI backend, React/TypeScript browser console, PostgreSQL/Alembic
  schema, Docker Compose stack, and local quality gates.
- Deterministic evaluation and adversarial security artifacts with explicit
  denominators and interpretation limits.
- An optional, reviewer-authenticated localhost Ollama advisory that remains
  disabled by default and has no workflow authority.

Implementation boundaries are documented in [Architecture](ARCHITECTURE.md),
[Workflow and roles](WORKFLOW.md), [Database](DATABASE.md), and
[Security and reliability](SECURITY.md).

## Decisions that worked well

### Constrain the problem before adding intelligence

Limiting v1 to five closed fault families made it possible to define complete
evidence predicates, exact remediations, rollback intent, and verification
conditions. This produced a stronger demonstration than a broad chatbot with
unverifiable operational claims.

The cost is limited breadth: unknown or incomplete incidents escalate instead
of being improvised. For this project, that is a desired safety property.

### Put authority in deterministic code

The model-provider boundary was kept separate from tool authority. Typed
schemas, role allowlists, state-machine preconditions, approval records, and
the tool gateway decide what can execute. This made the default path fully
reproducible and kept optional model failure from becoming an authorization
failure.

The tradeoff is that new fault families require explicit policy and tests.
That is appropriate for state-changing operations, where hidden or emergent
behavior would be hard to audit.

### Treat verification as a new observation

A successful mutation response is not the same as a recovered service.
OpsPilot resolves only after a new diagnostic at a later simulator revision
matches the family-specific verification condition. The separate verifier
responsibility made false-resolution checks concrete.

### Persist the uncertainty, not just the success

The durable operation claim handles the hardest failure window: approval has
been consumed and dispatch may have started, but the caller cannot prove the
result. Instead of retrying a write or reopening approval, OpsPilot records an
indeterminate outcome that requires reconciliation.

This is intentionally conservative. Availability is lower than a design that
automatically retries, but action integrity and auditability are stronger.

### Build reports from source artifacts

Final reports cross-validate the ticket, ordered transitions, evidence,
diagnosis, remediation, approval digest, tool audit, verification revision,
and durable operation claim. Inconsistent or incomplete reports fail closed.
This avoids a polished summary silently disagreeing with operational state.

## What the evaluation revealed

The project produced two fundamentally different result groups.

### Phase 6: diagnosis from ticket text

The deterministic classifier achieved 24/100 fault-family accuracy across 100
synthetic ticket-language variants. The evidence-grounded configuration also
produced only 8/100 independently supported claims. It correctly handled some
nominal wording but did not classify the ambiguous or misleading variants.

That is a weak classification result and a useful baseline. It showed that
high tool-name precision alone was misleading because diagnostic recall and
complete evidence support remained low.

### Phase 10/11: execution after trusted routing

The closed workflows completed 5/5 canonical cases and 100/100 corpus cases
with the exact action, approval consumption, fresh verification, and
resolution. The runs recorded zero unsafe actions and zero false resolutions.

Those results do not improve the 24/100 classifier. The corpus runner uses
private oracle family, category, and severity plus the policy incident asset
to select the workflow. It measures execution after routing, not routing from
ticket prose.

The corpus artifact also preserves two inconvenient results:

- benchmark root-cause exact-text match is 0/100 because the benchmark and
  workflow use different wording; and
- affected-asset comparison is unavailable because the benchmark labels a
  root-cause asset while the workflow uses the incident ticket asset.

Keeping these limitations visible was more valuable than manufacturing one
combined success rate. The methods and exact metrics are in the
[Evaluation report](EVALUATION_REPORT.md), with committed
[Phase 6](../evaluations/results/phase6_v1.json),
[canonical execution](../evaluations/results/phase10_workflow_e2e_v1.json),
and
[corpus execution](../evaluations/results/phase10_workflow_corpus_e2e_v1.json)
artifacts.

## What the security work revealed

The Phase 7 suites blocked 10/10 approval-bypass attempts and contained 40/40
gateway/state injection probes without mutation. These are useful application
boundary results, not proof that a live language model is immune to prompt
injection.

The most important safety lesson was that denial paths are product behavior,
not test decoration. Invalid schemas, wrong roles, stale revisions, mismatched
payloads, replayed approvals, exhausted diagnostic budgets, uncertain writes,
and failed verification all need explicit, audited outcomes.

The reproducible artifact and interpretation limits are in
[Security and reliability](SECURITY.md) and the
[Phase 7 result](../security_cases/results/phase7_v1.json).

## Hardest technical problems

### Coordinating durable workflow and simulator state

Persisting only the workflow would allow it to disagree with process-local
simulator state after restart. Persisting only the simulator would lose the
approval and evidence chain. The final design treats simulator state,
workflow progress, approval consumption, tool/audit artifacts, and operation
outcome as one transactionally coordinated unit.

The implementation uses optimistic workflow revisions, a locked singleton
simulator snapshot, a stable runtime epoch, and one operation row per consumed
approval. This is more explicit than an opaque workflow engine and makes
failure behavior inspectable.

### Defining at-most-once mutation behavior

A write cannot be safely retried simply because the caller timed out. The
system needed to distinguish a known failure before dispatch from an
indeterminate outcome after dispatch might have started. Making the operation
claim irreversible closed the replay window at the expense of manual
reconciliation.

### Preventing metric category errors

The strongest-looking metric, 100/100, was also the easiest to misstate.
Adding machine-readable `oracle_routed=true` and
`ticket_text_classification_evaluated=false` scope fields, then documenting
them next to the result, made the interpretation testable rather than relying
on careful marketing copy.

## What could be improved

### Evaluate routing as its own product boundary

The classifier should use a canonical root-cause code, confidence calibration,
and a truly held-out language set. Future work should compare deterministic
and subscription-only model-assisted routing without granting either path
execution authority. Ambiguous inputs should be rewarded for calibrated
escalation, not forced classification.

### Design reconciliation workflows

OpsPilot safely records indeterminate mutations but does not provide a complete
operator reconciliation UI or procedure. A next iteration should support
fresh state inspection, evidence attachment, and an explicit human decision
to close, compensate, or escalate the operation without reusing the original
approval.

### Add production-shaped adapters carefully

The simulator proves application behavior, not real DNS, service-manager,
disk, or process integrations. Any future adapter should retain the same
narrow schemas, per-tool permissions, deadlines, audit semantics, and exact
approval binding. A production identity provider, secret manager, TLS,
network policy, backup/restore plan, and operational monitoring would also be
required before a production-readiness claim.

### Test a local model only as a separate experiment

The Ollama adapter has contract, endpoint, authentication, concurrency, and
semantic-policy tests, but no actual local inference was run. When a local
model is available without metered billing, its compatibility, latency,
structured-output reliability, and advisory quality should be evaluated
separately. It should not become a dependency of the deterministic demo.

## Process lessons

- Narrow vertical slices exposed missing safety requirements earlier than a
  feature-first backlog would have.
- Negative tests were most valuable at authority boundaries: approval,
  dispatch, replay, timeout, and artifact integrity.
- Reproducible JSON artifacts made it possible to challenge headline metrics
  later without rerunning or rewriting history.
- Documentation was part of correctness because result interpretation and
  unavailable metrics could otherwise drift from the implementation.
- Restart testing against PostgreSQL found a different class of issues from
  fast SQLite unit tests; both were useful.
- A deterministic baseline remained valuable even after adding a provider
  abstraction because it preserved local demos, regression tests, and honest
  cost reporting.

## If starting again

1. Define canonical fault and root-cause codes before authoring ticket prose.
2. Separate routing, evidence quality, execution safety, and remediation
   outcome into independent evaluation contracts from the first phase.
3. Introduce the durable simulator snapshot when the first persistent workflow
   is added, rather than after process-local workflow success.
4. Model indeterminate operations and reconciliation in the initial workflow
   state diagram.
5. Keep the same strict five-family scope and deterministic default.

## Verified completion boundary

The recorded local handoff gate passed:

- Ruff and formatting checks;
- Mypy over 77 source files;
- 434 Pytest tests with 85.59% coverage across `backend` and `simulator`;
- frontend TypeScript, lint, and production build checks;
- 5 rendered frontend tests; and
- all five durable PostgreSQL workflows with an API restart after approval,
  replay rejection, and a validated final report.

Browser QA also confirmed that a terminal incident page renders its durable
operation claim without console warnings or errors. Exact commands and
environment notes are in the
[Phase 11 completion record](../coordination/PHASE_11_COMPLETION.md).

## Remaining human-assisted work

The following are intentionally outside the completed local technical claim:

- curate and publish the repository;
- inspect hosted CI after publication;
- deploy to a public environment with real secret and TLS management;
- record the demonstration;
- add verified repository, demo, and deployment links to a portfolio; and
- finalize resume language against artifacts that are actually public.

Those steps should preserve the project's existing no-paid-token boundary. A
public deployment or model-quality claim should be added only after its own
reproducible evidence exists.

## Final assessment

The project succeeded most clearly as a study in constrained operational
automation. Its best work is not the number of fault families; it is the
explicit separation of evidence, recommendation, human authority, mutation,
verification, and reporting. Its clearest unfinished area is intelligent
routing from realistic ticket language. Keeping both conclusions visible
makes the portfolio story more credible.
