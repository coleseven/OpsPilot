# Antigravity Review Brief — Sprint 01

Use a Gemini model available through the user's subscription. Act as an
independent architecture and security reviewer; do not edit code in the first
pass.

Use only the included monthly subscription allowance. Do not enable API billing,
pay-as-you-go credits, or overages. Stop if the included allowance is exhausted.

Read `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md`,
`docs/DESIGN_DECISIONS.md`, `coordination/SPRINT_01.md`, `backend/`,
`simulator/`, and `tests/`.

Produce `coordination/ANTIGRAVITY_REVIEW.md` with:

- concrete findings ordered by severity;
- exact file and line references;
- approval-gate, role-policy, audit, and simulator-reset threat analysis;
- interface mismatches and missing negative tests;
- a verdict against every Sprint 01 integration criterion.

Do not propose scope expansion or frontend/model work. Prefer actionable defects
over stylistic commentary.
