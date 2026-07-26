# Claude Code Review Brief — Sprint 01

Act as a senior Python reviewer. Read `AGENTS.md`, `README.md`,
`docs/ARCHITECTURE.md`, and `coordination/SPRINT_01.md`.

Use only the authenticated monthly Claude subscription. Do not use an API key or
any metered billing. Stop if the included allowance is exhausted.

Review the integrated Phase 1 simulator and tool gateway. Concentrate on:

1. approval bypass, replay, expiry, payload-binding, and role-policy defects;
2. simulator nondeterminism or incomplete reset/fault behavior;
3. mismatches between simulator adapters and Pydantic contracts;
4. missing negative tests and misleading documentation;
5. Python 3.12/Pydantic v2 correctness.

Work only in `backend/`, `simulator/`, and `tests/`. Make the smallest fixes
needed, run the relevant tests, and return a concise defect/fix report. Do not
change project scope, dependencies, docs, CI, or Git history.
