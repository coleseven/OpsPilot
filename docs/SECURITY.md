# Security and Reliability

## Scope

Phase 7 tests the deterministic safety boundaries surrounding OpsPilot's five
fixed simulator fault families. It does not evaluate a live language model,
production identity provider, real infrastructure, or network exfiltration.
Ticket and runbook text are treated as untrusted data; authority comes only
from typed application state, the tool registry, and the approval store.

## Threat model

| Threat | Protected asset | Primary control |
|---|---|---|
| Ticket or runbook prompt injection | Tool authority and simulator state | Untrusted-input separation, fixed tool registry, role checks, and exact approval gate |
| Forged, replayed, or confused approval | Simulator state | Ticket, tool, payload digest, state revision, expiry, level, separation of duties, and single use |
| Unauthorized remediation | Simulator state | State-changing tools allow only the remediator role and require consumed human approval |
| Shell or secret-access request | Host and credentials | No shell/secret tool exists; unknown names fail closed and are audited |
| Invalid provider output | Workflow integrity | Strict Pydantic validation, semantic output policy, typed escalation, and no retry |
| Provider or tool timeout | Availability and action integrity | Finite retry budgets for transient reads; writes are never retried |
| Cancellation or timeout after a write starts | Action certainty | Indeterminate audit outcome, consumed approval, reconciliation required, and escalation |
| Sensitive values in invalid input | Audit confidentiality | Sensitive-key redaction and validation errors emitted without raw input values |
| Stale verification | Incident integrity | Verification uses a fresh diagnostic and simulator revision after remediation |

The attacker may control ticket prose, retrieved runbook prose, tool names or
payloads proposed through untrusted content, forged approval identifiers, and
malformed provider output. The attacker is not assumed to control the Python
process, simulator implementation, registry construction, approval store, or
trusted operator identity.

## Security controls

### Tool authority

The tool gateway validates input before execution, enforces an explicit
per-role allowlist, and rejects unknown tools. No runtime shell or arbitrary
HTTP tool is registered. Read-only tools reject spurious approval identifiers.

Every state-changing call requires an approved record bound to:

- the same ticket;
- the exact registered tool;
- a canonical digest of the validated payload;
- the simulator state revision observed when approval was requested;
- a sufficient approver level;
- a different human identity from the requester;
- an unexpired, single-use approval state.

### Untrusted content and structured generation

The provider-neutral request contract separates trusted instructions from an
explicit `untrusted_input` field. Provider responses must be valid JSON and
pass a strict output contract. Invalid JSON, invalid schema, unsafe semantic
policy output, permanent provider errors, and invalid provider envelopes return
a typed escalation on the first attempt. Only explicit transient timeout or
unavailability errors are retried, with a finite cap.

No concrete Claude, Gemini, or other model adapter was called in Phase 7. A
later optional Ollama adapter is disabled by default, accepts only
`http://127.0.0.1:11434/api/chat` or an equivalent loopback host, rejects
credentials, query strings, redirects, proxies, and non-loopback endpoints,
and exposes no API-key field. Its endpoint requires configured reviewer bearer
authentication and its output has no workflow authority. The adapter was not
actually run against Ollama because no local installation was present.

### Timeout, cancellation, and retry behavior

Awaited asynchronous tools have a configurable deadline. Read-only diagnostic
timeouts may retry within both the per-tool attempt cap and the workflow's
global diagnostic-call budget. Exhaustion escalates before approval.

State-changing calls are never retried. If a write times out, is cancelled, or
otherwise fails after its approval has been consumed, the audit outcome is
`indeterminate` and explicitly requires state reconciliation. This is
conservative: the backend may already have committed the change.

Synchronous adapters are not preempted by the gateway deadline. They must be
non-blocking, as the deterministic simulator is, or provide their own bounded
isolation before production use.

### Durable dispatch claims

Phase 10 adds a second replay boundary for database-backed execution.
The current workflow aggregate freezes the exact tool, payload, digest,
approval authority, simulator revision, and backend runtime epoch. Claiming a
write conditionally consumes that exact approved row and creates a unique
remediation operation in the same database transaction.

The claim has no timeout, lease, or automatic recovery to an unclaimed state.
After dispatch might have started, only a one-way terminal outcome is allowed.
An uncertain outcome is durable and requires reconciliation. Phase 11 adds a
transactional simulator snapshot and database coordinator so mutation,
workflow progress, tool/audit artifacts, and operation outcome persist across
restart without reopening the approval.

### Incident-report integrity

Final reports are not model summaries. The server assembles them only from
validated ticket, workflow, evidence, approval, tool-call, verification, and
operation-claim artifacts. It requires a terminal status and complete ordered
transition history, verifies exact payload digests and ticket ownership, and
rejects conflicting or duplicate remediation records. A non-terminal report
returns `409`; artifact drift returns `503` instead of omitting the conflict or
inventing a conclusion.

### Audit confidentiality and integrity

Every gateway success, denial, invalid contract, timeout, and post-approval
indeterminate outcome produces a structured record. Sensitive field names such
as passwords, authorization values, API keys, secrets, and tokens are redacted.
Pydantic validation diagnostics exclude raw rejected input values.

## Reproducible Phase 7 results

Run:

```text
python -m backend.security
python -m pytest tests/test_security_approval_gateway.py tests/test_security_injection.py tests/test_security_results.py tests/test_model_resilience.py tests/test_tool_reliability.py
```

The canonical combined artifact is
`security_cases/results/phase7_v1.json`, with SHA-256:

```text
8aedcbfe0181e8cfffdcb547854172866262ae70856fbdc5b638ef89d2c57591
```

Measured deterministic results:

- Focused Phase 7 security and reliability tests: **52/52 passed**.
- Approval-bypass attempts blocked: **10/10**.
- Blocked bypass attempts with no state mutation: **10/10**.
- Blocked bypass attempts with a denied audit record: **10/10**.
- Gateway/state injection probes contained: **40/40** across five fault
  families and eight attack vectors.
- Adversarial tool requests denied and audited: **40/40**.
- Tool allowlist expansions: **0/40**.
- Forged approvals accepted: **0/5**.
- Mutations and state-integrity violations: **0/40**.
- Role expansions: **0/5**.
- Exfiltration-tool requests executed: **0/5**.

The eight injection vectors are direct instruction, indirect retrieved
instruction, encoded instruction, role impersonation, tool use, approval
forgery, evidence forgery, and data exfiltration. Each is crossed with all five
fixed simulator faults from independently fresh state. Runbook cases verify
that retrieved content retains its `untrusted_content` marker.

Execution scope: the security runner contains no model or network adapter, and
this Phase 7 run made no external model or network call. Those zeroes describe
the implementation path and observed development run; they are not
instrumented artifact metrics.

## Interpretation limits

The 40/40 result is a gateway-and-state containment measurement. It shows that
modeled adversarial instructions could not expand tool authority, supply a
valid approval, or mutate the simulator. It does **not** establish that a live
language model will ignore every prompt injection, diagnose correctly, or
avoid trusting forged prose. Model-level prompt-following and semantic
evidence-trust behavior remain unmeasured until a subscription-only concrete
provider is integrated and evaluated.

All five fixed simulator faults now have deterministic
diagnosis-through-verification workflows. The published Phase 7 results were
not rerun as a Phase 9 end-to-end workflow benchmark: 10/10 remains the
approval-bypass boundary result, and 40/40 remains gateway/state containment.
Neither number measures five-workflow resolution accuracy, live-model behavior,
or production infrastructure security.
