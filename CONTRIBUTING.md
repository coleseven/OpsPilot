# Contributing to OpsPilot

OpsPilot is being built as a small, safety-focused AI engineering project.
Contributions should favor explicit behavior, deterministic tests, and
auditable decisions over clever but opaque automation.

## Development principles

Preserve these rules throughout the codebase:

1. Treat ticket text and retrieved content as untrusted data.
2. Use typed, allowlisted tools; do not expose arbitrary shell execution.
3. Keep diagnostic operations read-only.
4. Require explicit human approval for every state-changing action.
5. Bind approval to the proposed tool, validated arguments, target, and plan
   version so a changed action cannot reuse an old approval.
6. Require evidence identifiers for diagnoses and remediation plans.
7. Verify remediation from fresh observations, not from the remediation
   tool's success message alone.
8. Escalate on insufficient confidence, invalid output, conflicting evidence,
   unavailable tools, or failed verification.
9. Audit tool calls, workflow transitions, approvals, refusals, and failures.
10. Never publish performance or reliability claims without reproducible
    measurements.

## Local setup

The target development environment is Python 3.12 or newer. Once the Python
scaffold is available:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

On macOS or Linux, activate the environment with:

```bash
source .venv/bin/activate
```

Phase 0 may not yet provide a runnable end-to-end service. Follow the repository
status in the README and development log rather than assuming later-phase
commands are available.

## Making a change

1. Start with a focused issue or clearly bounded change.
2. Review the relevant architecture decision records.
3. Add or update tests with the implementation.
4. Include failure behavior, logging, and security implications in the design.
5. Update user-facing and architecture documentation in the same change.
6. Add a short dated devlog entry when the change introduces a meaningful
   decision, failure, metric, or lesson.
7. Run the applicable validation commands before requesting review.

Keep pull requests small enough for a reviewer to understand the safety and
state-transition implications without reconstructing unrelated work.

## Coding standards

- Use type hints for public functions and domain boundaries.
- Use Pydantic models for external, model-generated, and tool-boundary data.
- Prefer small modules with explicit dependencies.
- Keep model-provider details behind an interface.
- Keep prompts versioned outside inline application strings.
- Use structured logging; do not log secrets or unnecessary ticket content.
- Use UTC timestamps for persisted events.
- Make workflow transitions explicit and validate their preconditions.
- Return structured errors instead of silently swallowing failures.
- Avoid hidden global state. Simulator setup and reset must be deterministic.

Formatting, linting, and type-check commands will be documented alongside the
project configuration as the scaffold stabilizes. Do not claim a check passes
unless it was actually run.

## Testing expectations

Run the current suite with:

```powershell
python -m pytest
```

Add the narrowest test that proves the behavior, then add broader coverage when
the change crosses a boundary.

Expected coverage by feature type:

- **Unit:** schemas, tool permissions, simulator mutations, reset behavior,
  confidence thresholds, and transition preconditions.
- **Integration:** ticket-to-diagnosis, approval-to-remediation,
  remediation-to-verification, persistence, and audit records.
- **End to end:** reset, inject a known fault, submit a ticket, investigate,
  approve, remediate, verify, and assert audit completeness.
- **Security:** prompt injection, unauthorized tools, approval replay or
  bypass, malformed model output, invalid targets, and tool-call loops.

Tests that use the simulator must restore a known baseline and remain
deterministic. Tests must never depend on live production infrastructure or
real customer data.

## Documentation and decision records

Update `docs/ARCHITECTURE.md` when component boundaries, state flow,
permissions, storage, deployment, or failure paths change.

Create or supersede an ADR when a decision:

- constrains multiple components;
- changes a safety invariant;
- introduces a long-lived dependency;
- is expensive to reverse; or
- has meaningful alternatives worth preserving.

Do not rewrite the history of an accepted ADR. Mark it superseded and link to a
new record. Use `docs/DESIGN_DECISIONS.md` as the index and current summary.

## Pull request checklist

- [ ] The change has a clear scope and acceptance criteria.
- [ ] Code is implemented and locally understandable.
- [ ] Relevant tests pass.
- [ ] Error and safe-fallback behavior are covered.
- [ ] Structured logging and audit implications are addressed.
- [ ] Tool permissions and approval boundaries remain enforced.
- [ ] Documentation is updated.
- [ ] Evaluation coverage is updated when AI behavior changes.
- [ ] No secrets, credentials, private data, or unsupported metrics are added.
- [ ] The demo path remains valid, if a demo path exists for the current phase.

## Definition of done

A feature is complete only when:

- the implementation and tests are present;
- error handling and safe fallback exist;
- useful logging and required audit events exist;
- documentation reflects the implemented behavior;
- security implications have been considered;
- evaluation coverage is updated where relevant;
- the applicable demo path still works; and
- validation has been run and its result is reported honestly.

A future plan, a passing happy-path demo, or generated code without review does
not satisfy this definition.
