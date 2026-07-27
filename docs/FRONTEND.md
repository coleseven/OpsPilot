# Frontend operations console

## Implemented routes

The Phase 5 console is a React/TypeScript application in `frontend/`:

| Route | Purpose |
|---|---|
| `/` | Five-incident command queue and simulator summary |
| `/incidents/{id}` | Diagnosis, evidence, exact approval, completion, and final incident report |
| `/simulator` | Exactly five deterministic fault families and privileged controls |
| `/audit` | Ticket-selectable evidence, workflow transitions, and tool-call outcomes |
| `/evaluation` | Measured Phase 6 deterministic evaluation and limitations |
| `/security` | Measured Phase 7 boundary results, controls, and limitations |

The design uses a warm, editorial mission-control presentation rather than
generic dashboard chrome. Navigation, inputs, buttons, status messages, and
responsive layouts support keyboard, touch, reduced-motion, and small-screen
use.

## Fixture and live modes

Every read first attempts the relative `/api` boundary. During local
development, the vinext server proxies that path to
`http://127.0.0.1:8000`. If the API is unavailable, the console visibly uses
one of five ticket-keyed deterministic fixtures covering stale DNS, stopped
SQL, disk exhaustion, high CPU, and unreachable DNS.

Fixture mode is read-only. It disables approval, fault injection, and reset
instead of pretending a mutation occurred. Live mode enables a control only
after the required credential is entered deliberately. Credentials remain in
component memory, are never placed in browser storage, and are cleared after a
request.

The incident and audit views use canonical ticket-scoped workflow paths:

```text
/api/workflows/{ticket_id}
/api/workflows/{ticket_id}/prepare
/api/workflows/{ticket_id}/complete
/api/workflows/{ticket_id}/audit
/api/workflows/{ticket_id}/report
```

Approval and completion are separate server calls. The approval route
authenticates the human and binds the exact action. Approval controls stay
locked unless a live response includes both the server-issued tool name and a
non-empty exact request payload. A remediation-plan sentence is displayed only
as a preview and never substitutes for the payload. If the approval or
rejection request fails, the browser does not call completion.

API `404` and `409` responses are shown as connected server outcomes. They are
not treated as proof that the API is offline and do not silently activate
fixture behavior. Only transport unavailability selects the read-only fixture
path.

## Final report surface

The incident page requests a report only after the live workflow reaches
`resolved`, `escalated`, or `failed`. It renders the terminal outcome,
diagnosis, cited evidence, remediation and exact approved payload, human
approval details, fresh verification, operation-claim provenance, and stable
audit references. It does not manufacture a report from fixture copy or from a
client-side interpretation of the workflow.

The download control serializes the validated API response as JSON entirely in
the browser. It does not create a second server-side artifact or expose
credentials. Non-terminal `409` responses remain visible as "not ready," and
report integrity failures remain connected server errors.

## Local development

Run the API:

```powershell
python -m uvicorn backend.main:create_app --factory
```

In a second terminal:

```powershell
cd frontend
pnpm install
pnpm run dev
```

To exercise live mutation controls, explicitly configure the backend simulator
and reviewer credentials described in [API](API.md). Do not place those
credentials in frontend environment files.

## Container deployment

The production container runs a small same-origin gateway on port 3000. Exact
`/api` paths are forwarded to the internal API service; all other requests go
to the loopback-only vinext server. This keeps browser live mode functional
without exposing an internal container hostname to the client. `/healthz` is
reserved for the frontend container probe.

See [Deployment and operations](DEPLOYMENT.md) for the complete health-ordered
Compose stack.

## Validation

```powershell
cd frontend
pnpm run lint
pnpm run test
```

`pnpm run test` performs a production build and server-renders the operations
routes, including all five deterministic incident identifiers. The tests also
verify canonical workflow paths, server-issued approval rendering, disabled
fixture mutations, absence of stale-DNS-specific write controls, and no browser
credential storage.

## Current limitations

- Hosted fixture mode cannot reach a developer's local Python API.
- The audit view is session-scoped only in the process-local demo; database
  mode persists its workflow and audit sources.
- Database-backed workflows and final reports are available after migrations
  are applied; stale or inconsistent durable state fails closed.
- Security and evaluation pages report only deterministic measured results and
  label unavailable model/production claims.
- Browser screenshots and visual-regression baselines are not yet published.
