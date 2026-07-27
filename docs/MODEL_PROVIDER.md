# Optional model provider

## Authoritative boundary

OpsPilot's five workflows are deterministic and remain fully available with
model support disabled. A model cannot classify the route used for execution,
approve an action, construct or change a remediation payload, dispatch a tool,
verify recovery, transition workflow state, or produce the final incident
report.

The only concrete adapter is an optional local Ollama advisory. It reviews an
already-investigated workflow in `awaiting_approval` and must agree with the
trusted deterministic diagnosis, supplied evidence IDs, and allowed
remediation tool. Invalid, conflicting, timed-out, or unavailable output passes
through the existing structured-generation failure boundary and cannot gain
authority.

## Configuration

The default is disabled:

```text
OPSPILOT_MODEL_PROVIDER=disabled
OPSPILOT_OLLAMA_MODEL=
OPSPILOT_OLLAMA_ENDPOINT=http://127.0.0.1:11434/api/chat
```

To use an Ollama model that is already installed locally:

```text
OPSPILOT_MODEL_PROVIDER=ollama
OPSPILOT_OLLAMA_MODEL=<local-model-name>
OPSPILOT_OLLAMA_ENDPOINT=http://127.0.0.1:11434/api/chat
OPSPILOT_APPROVER_TOKEN=<local-reviewer-bearer-token>
OPSPILOT_APPROVER_ACTOR_ID=<reviewer-identity>
OPSPILOT_APPROVER_LEVEL=admin
```

The endpoint contract permits only plain HTTP to port `11434`, path
`/api/chat`, and host `127.0.0.1`, `localhost`, or `::1`. It rejects embedded
credentials, query strings, fragments, redirects, proxy use, and every
non-loopback host. The adapter has no API-key field.

Ollama mode fails configuration closed unless the complete reviewer
authentication tuple is configured. These credentials protect the advisory
endpoint; they do not grant the model approval or execution authority.

The standard Compose stack keeps this provider disabled. Because loopback
inside the API container refers to that container, a host-installed Ollama
service is intended for a directly host-run API. Containerized Ollama access is
not claimed as verified unless a loopback-only co-location arrangement is
deliberately supplied.

`POST /api/workflows/{ticket_id}/advisory` accepts exactly `{}` and requires the
configured reviewer bearer credential. A workflow must exist, contain
validated evidence, and be paused at `awaiting_approval`. The service permits
one local inference at a time; concurrent requests return
`429 model_advisory_busy`. Disabled configuration returns
`503 model_advisory_unavailable`.

## Output constraints

The advisory response is a strict object containing:

- one of the five supported fault families;
- the exact trusted deterministic root cause;
- confidence;
- only evidence IDs already present in the workflow;
- either the deterministic policy's tool name or an escalation decision; and
- explicit limitations.

Ticket and workflow content is serialized into a marked untrusted-input field.
Temperature is fixed at zero. Responses must be valid JSON matching the strict
schema, and the deterministic semantic policy rejects disagreement.

## Verification and spending status

The adapter, configuration rejection rules, authentication boundary,
single-concurrency behavior, response validation, and no-authority policy have
automated tests. No actual Ollama inference was run during Phase 11 because the
verified development environment did not have a local Ollama installation.
Accordingly, there is no claim about model accuracy, latency, compatibility, or
quality.

No Claude, Gemini, hosted Ollama, or other paid/API-key model is part of the
runtime. Do not add API-key billing, pay-as-you-go credits, auto-recharge,
overages, or metered token access. If a monthly subscription allowance is
exhausted during engineering work, stop using that model until it renews.
