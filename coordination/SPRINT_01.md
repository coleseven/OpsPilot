# Sprint 01 — Foundation and Deterministic Core

## Goal

Reach the Phase 0 exit criteria and a testable Phase 1 vertical foundation:
deterministic state, five injectable faults, typed diagnostics/remediations,
role policy, exact-action approval, and audit-ready records.

## Workstreams

| Owner | Scope | Output | Status |
|---|---|---|---|
| Codex lead | Integration, packaging, CI, tests, review | Green quality gate | Complete |
| Codex docs agent | Phase 0 docs and ADRs | Honest target-state documentation | Complete |
| Codex simulator agent | `simulator/` only | Deterministic environment and CLI | Complete |
| Codex gateway agent | `backend/models/`, `backend/tools/` | Typed policy-enforced gateway | Complete |
| Claude Code | Focused review/fix pass after local integration | Fresh-evidence contract fix and test | Complete |
| Antigravity | Independent architecture/security review | Attempted; transport-corrupted result rejected | Complete with limitation |

## Integration gate

- [x] All five faults inject and reset deterministically.
- [x] Read-only tools work without approvals only for permitted roles.
- [x] Every state-changing tool fails without a matching unexpired approval.
- [x] Approval cannot be replayed or used for a different payload or ticket.
- [x] Tool attempts produce an audit record, including denials.
- [x] Unit and integration tests pass locally.
- [x] Documentation distinguishes implemented behavior from target state.

## Final verification

- Ruff lint: pass
- Ruff formatting: pass
- Strict MyPy for `backend/` and `simulator/`: pass
- Pytest: 21 passed
- Branch-aware coverage: 83.85% (80% gate)
- Claude subscription review: accepted one concrete fix requiring verifier
  evidence IDs; local verification found and repaired one affected older test.
- Antigravity subscription review: not accepted as a code-quality signal because
  Windows CLI argument quoting corrupted the embedded source. No suggested
  application change was applied.

## Agent budget policy

- Give each agent one bounded deliverable and explicit file ownership.
- Use lightweight deterministic/local checks before model reviews.
- Send Claude one integration/review packet, not repeated open-ended prompts.
- Use Antigravity first as an independent reviewer to avoid duplicate coding.
- Escalate to a stronger model only for architecture, security boundaries, or a
  defect that survived ordinary review.
- Stop and re-scope any workstream that expands beyond its acceptance criteria.
- Subscription allowance only: no API billing, purchased token credits,
  pay-as-you-go usage, overages, plan upgrades, or auto-recharge.
- When a model's included allowance is exhausted, stop using that model until
  the allowance renews; development may continue only with already available
  local work or another included subscription allowance.
