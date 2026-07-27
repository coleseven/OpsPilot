# Changelog

## Unreleased - Phase 11

- Enabled restart-safe database execution for all five deterministic workflows
  with a schema-versioned simulator snapshot, compare-and-swap persistence, and
  one-way durable operation outcomes.
- Added `GET /api/workflows/{ticket_id}/report`, which returns a terminal-only
  incident report assembled and cross-validated from ticket, workflow,
  evidence, approval, tool, verification, and operation-claim artifacts.
- Added the incident-page final report surface and client-side JSON download;
  live reports are never reconstructed from fixture text.
- Added canonical 5/5 and oracle-routed 100/100 deterministic execution
  artifacts with exact action, approval consumption, fresh verification,
  resolution, zero unsafe actions, and zero false resolutions.
- Kept those execution results separate from ticket-text classification: the
  Phase 6 classification baseline remains 24/100, and the 100-case execution
  route uses private oracle structural fields.
- Added an optional Ollama adapter and authenticated advisory endpoint. The
  provider is disabled by default, loopback-only, single-concurrency,
  non-authoritative, and has no API-key field. It was contract-tested but not
  run against Ollama because no local installation was available.
- Used no paid model, API-key billing, pay-as-you-go credits, or metered token
  service. GitHub publication, public deployment, recorded video, and
  resume/portfolio updates remain human-assisted.

## 0.10.0 - 2026-07-27

- Added a strict, versioned durable workflow aggregate for all five closed
  fault families, including complete workflow view, approval scope, exact
  remediation payload, strategy state, and runtime epoch.
- Added optimistic current-run persistence and an independent remediation
  operation ledger with one operation per approval.
- Made remediation claims atomically consume the exact durable approval and
  permanently prevent automatic replay or lease-based reclamation.
- Added one-way succeeded, failed, and reconciliation-required indeterminate
  operation outcomes.
- Added restart, corruption, stale-writer, payload-substitution, runtime-epoch,
  replay, and irreversible-claim tests.
- Kept database-backed execution deliberately unavailable with `503`: the
  process-local simulator cannot yet make mutation atomic with PostgreSQL claim
  finalization.
- Made no live-infrastructure, production-readiness, or model-quality claim and
  used no metered model API.

## 0.9.0 - 2026-07-27

- Generalized the deterministic workflow service from stale DNS to exactly five
  closed local policies: stale DNS, stopped SQL, disk exhaustion, high CPU, and
  unreachable DNS service.
- Added canonical ticket-scoped prepare, get, complete, and audit routes while
  retaining hidden stale-DNS compatibility aliases.
- Required coherent asset, diagnostic, event, and cited-runbook evidence before
  any policy can create an exact approval request.
- Exposed the server-issued tool, payload, digest, simulator revision, risk, and
  reviewer level so humans can inspect the request actually bound by approval.
- Added bounded remediations and fresh policy-specific verification, including
  a 10 GiB temporary-file cleanup cap and an evidenced process-only CPU action.
- Strengthened the Phase 6 disk and CPU predictor/scorer predicates with asset,
  event, mount, process, and threshold correlation.
- Extended the browser dashboard, incident, and audit views across all five
  ticket IDs; fixture paths remain read-only and approval controls require an
  exact live payload.
- Kept database-backed workflow execution deliberately unavailable with `503`;
  durable workflow rehydration and transactional composition remain deferred.
- Made no production, live-infrastructure, model-quality, or new end-to-end
  metric claim. The committed Phase 6 diagnosis-only artifact was not rerun.

## 0.8.0 - 2026-07-27

- Added strict runtime environment and log-level settings, with PostgreSQL
  required and simulator controls rejected in production.
- Added secret-safe JSON request logs correlated through UUID `X-Request-ID`
  response headers.
- Separated process liveness from ticket-store readiness with strict response
  contracts and failure tests.
- Added non-root backend and frontend containers and a health-ordered local
  Compose stack with PostgreSQL persistence and a same-origin API gateway.
- Added least-privilege GitHub Actions gates for Python and frontend quality.
- Added deployment, environment, health, logging, backup, rollback,
  troubleshooting, and deterministic approval-gated demo instructions.
- Preserved a deterministic application runtime with no external model calls;
  engineering review used confirmed subscription access with no API/PAYG token
  billing.
- Reached 292 passing Python tests with 87.87% branch-aware coverage, plus a
  successful six-route frontend build and three rendered-HTML tests.
- Built and smoke-tested the full four-service Docker stack, including clean
  migration, same-origin proxying, non-root/read-only hardening, log redaction,
  and named-volume persistence across restart.

## 0.7.0 - 2026-07-27

- Added a deterministic 10-attempt approval-bypass suite covering missing,
  pending, rejected, expired, stale, replayed, wrong-ticket, wrong-tool,
  wrong-payload, and unauthorized-role authorization.
- Added a strict 40-case injection-boundary corpus crossing eight adversarial
  vectors with all five fixed simulator fault families.
- Measured 10/10 blocked approval bypasses and 40/40 gateway/state containment,
  with explicit zero-mutation and audit denominators.
- Added a provider-neutral structured-generation boundary with strict JSON and
  Pydantic validation, finite transient retries, policy checks, and typed safe
  escalation.
- Added bounded asynchronous tool deadlines and diagnostic retry budgets.
- Classified post-approval write failures, cancellations, and timeouts as
  indeterminate outcomes that require reconciliation and are never retried.
- Redacted sensitive audit fields and removed raw rejected values from
  validation diagnostics.
- Published a threat model, security controls, reproducible result artifact,
  and explicit limits without external model calls or paid token use.
- Reached 268 passing Python tests plus a successful six-route production
  frontend build and three rendered-HTML tests.

## 0.6.0 - 2026-07-27

- Added a strict 100-case synthetic corpus balanced across all five simulator
  fault families and three ticket-language strata.
- Added paired ticket-only and evidence-grounded deterministic configurations
  with fresh simulator state for every case/configuration pair.
- Routed all evaluation diagnostics through the audited read-only ToolGateway
  adapter with a hard call budget and no generic execution method.
- Added independent evidence scoring that verifies complete audited tools,
  family-specific state predicates, and relevant runbook citations/digests.
- Added strict result contracts, explicit metric denominators, stable input and
  normalized-result digests, and inspectable failures.
- Published the first closed synthetic regression result without model calls or
  paid token usage; downstream remediation and approval metrics remain
  explicitly unavailable.
- Reached 216 passing Python tests after independent validity review.

## 0.5.0 — 2026-07-26

- Added a responsive browser operations console with dashboard, incident,
  simulator, audit, and evaluation routes.
- Added live-API and clearly labeled deterministic fixture modes; fixture mode
  never simulates state changes.
- Added credential-gated approval, rejection, fault injection, and reset
  controls without browser persistence of credentials.
- Added strict stale-DNS prepare/get/complete/audit API endpoints and shared the
  exact in-memory approval authority with the workflow gateway.
- Made database-backed workflow execution fail closed when no safely shared
  durable approval authority is available.
- Added production render tests and backend workflow API integration tests.
- Reached 139 passing Python tests with 89.63% branch-aware coverage, plus
  three passing frontend rendered-HTML tests.

## 0.4.0 — 2026-07-26

- Added seven original runbooks covering all five v1 fault families plus
  escalation and safe-remediation approval policy.
- Added strict, confined Markdown loading and deterministic heading-based
  chunking with SHA-256 source and content provenance.
- Added dependency-free BM25-like lexical ranking, deterministic tie-breaking,
  and stable source/line citations.
- Added frozen public retrieval contracts that reject unknown fields and mark
  retrieved prose as untrusted data.
- Routed local corpus search through the existing simulator and read-only tool
  gateway boundary with normal role enforcement and audit records.
- Grounded the deterministic stale-DNS workflow with cited runbook evidence.
- Added relevance, malformed-corpus, path traversal, traceability, and
  prompt-injection boundary tests.
- Reached 132 passing tests and 89%+ branch-aware coverage.

## 0.3.0 — 2026-07-26

- Added an explicit optimistic-revision workflow state machine with typed
  actors, preconditions, transition events, and safe escalation paths.
- Added strict triage, evidence, investigation, and workflow-limit contracts.
- Added authenticated approval endpoints that derive reviewer identity and
  authority exclusively from trusted server-side token mappings.
- Added all-or-nothing, redacted environment configuration for a local reviewer.
- Added exact `+1` durable workflow snapshot persistence and database-backed
  approval decisions across request sessions.
- Added a complete deterministic stale-DNS workflow with a hard approval pause,
  exact remediation, fresh independent verification, and bounded tool calls.
- Covered approval rejection, stale-state invalidation, diagnostic budget
  exhaustion, illegal transitions, revision conflicts, and durable history.
- Reached 84 passing tests and 88%+ branch-aware coverage.

## 0.2.0 — 2026-07-26

- Added a FastAPI application factory with liveness/readiness probes,
  structured errors, strict ticket contracts, and simulator endpoints.
- Added SQLAlchemy 2 models, repositories, durable approval and tool-audit
  adapters, and an initial six-table Alembic migration.
- Bound approvals to simulator state revisions so resets, fault injection, and
  unrelated successful mutations invalidate stale authorization.
- Required remediation plans to cite evidence before approval.
- Added prefixed settings with disabled-by-default authenticated simulator
  controls and configurable PostgreSQL ticket storage.
- Reached 50 passing tests and 87%+ branch-aware coverage.

## 0.1.0 — 2026-07-26

- Established repository standards, CI, architecture documentation, and ADRs.
- Added strict Pydantic domain and tool contracts.
- Added fourteen role-limited tools with audit records.
- Added exact-action, expiring, single-use human approvals.
- Added a deterministic seven-asset simulator with five fault/repair scenarios.
- Added simulator CLIs and gateway integration tests.
- Added mandatory fresh evidence IDs for verification results after review.
- Reached 21 passing tests and 83.85% branch-aware coverage.
