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

Phase 11 technical implementation is complete for the five v1 fault families.
The repository includes deterministic workflows, retrieval, browser UI,
evaluation and security suites, restart-safe PostgreSQL simulator/workflow
execution, exact approval-bound operation claims, fresh verification, and
artifact-backed final incident reports. An optional reviewer-authenticated
Ollama advisory is localhost-only, disabled by default, and non-authoritative;
deterministic operation remains the supported default.

Do not claim public deployment or live-model quality. The local Ollama adapter
has contract tests but was not exercised against an installed model. GitHub
publication, hosted CI inspection, public deployment, recorded demo, and
resume/portfolio updates are the remaining human-assisted handoff work.
