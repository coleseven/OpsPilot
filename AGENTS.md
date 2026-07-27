# OpsPilot Engineering Instructions

## Mission

Build a small, credible, portfolio-ready AI IT operations copilot. Favor
reliability, safety, evaluation, and explainability over feature count.

## Product invariants

- Support exactly five v1 fault families: stale DNS, stopped SQL service, disk
  exhaustion, high CPU, and unreachable DNS service.
- Diagnostics are read-only. Every state-changing tool call requires explicit
  human approval bound to the exact tool name and request payload.
- Never provide unrestricted shell execution to a runtime agent.
- Persist or expose enough evidence to audit every conclusion and action.
- Verification must use fresh evidence and may escalate instead of guessing.
- Keep model providers behind an interface; deterministic operation must remain
  available for tests and local demos.

## Engineering rules

- Python is 3.12+, Pydantic is v2, and public contracts reject unknown fields.
- Prefer a small explicit state machine over hidden framework behavior.
- Keep simulator behavior deterministic and independently testable.
- Add tests with every behavior change. Security boundaries need negative tests.
- Do not claim a feature, metric, deployment, or benchmark result until it is
  implemented and reproducible.
- Keep changes inside the assigned workstream. Do not rewrite unrelated files.
- Never add secrets, tokens, generated environments, caches, or local state.

## Model spending boundary

- Use only model access included in the user's existing monthly subscriptions.
- Never use API-key billing, pay-as-you-go credits, overages, auto-recharge, or
  any other metered token purchase.
- Do not add a billing method, buy credits, upgrade a plan, or enable paid APIs.
- If a subscription model reports an allowance or rate-limit exhaustion, stop
  assigning work to it and wait for the allowance to renew.
- Model availability is not authorization to incur cost.

## Quality gate

Run the relevant subset first, then the full gate before handoff:

```text
python -m ruff check .
python -m ruff format --check .
python -m mypy backend simulator
python -m pytest
```

Report failures honestly and include the exact command used.

## Current phase

Phase 0 foundation, Phase 1 deterministic simulator/tool gateway, Phase 2
backend API/persistence, and the Phase 3 deterministic stale-DNS workflow are
implemented. Phase 4 deterministic, citation-backed runbook retrieval is also
implemented. Phase 5 provides the browser operations console and safe workflow
API surface. Phase 6 provides the deterministic 100-case evaluation harness,
paired read-only configurations, independent evidence scoring, and reproducible
result artifacts. Phase 7 provides deterministic approval-bypass and
prompt-injection boundary suites, provider-output failure handling, bounded
asynchronous timeouts, retry limits, and indeterminate write-outcome auditing.
Phase 8 adds production-safe configuration and request observability, distinct
health semantics, non-root containers, a health-ordered local Compose stack,
continuous-integration gates, and deployment/demo operations documentation.
Additional fault workflows, concrete model-provider adapters, and public cloud
deployment remain future work unless explicitly assigned.
