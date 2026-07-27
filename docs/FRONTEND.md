# Frontend operations console

## Implemented routes

The Phase 5 console is a React/TypeScript application in `frontend/`:

| Route | Purpose |
|---|---|
| `/` | Active-incident command view and simulator summary |
| `/incidents/{id}` | Diagnosis, evidence, citation, exact approval, and completion |
| `/simulator` | Exactly five deterministic fault families and privileged controls |
| `/audit` | Session evidence, workflow transitions, and tool-call outcomes |
| `/evaluation` | Measured Phase 6 deterministic evaluation and limitations |
| `/security` | Measured Phase 7 boundary results, controls, and limitations |

The design uses a warm, editorial mission-control presentation rather than
generic dashboard chrome. Navigation, inputs, buttons, status messages, and
responsive layouts support keyboard, touch, reduced-motion, and small-screen
use.

## Fixture and live modes

Every read first attempts the relative `/api` boundary. During local
development, the vinext server proxies that path to
`http://127.0.0.1:8000`. If the API is unavailable, the console visibly uses a
deterministic fixture matching the stale-DNS simulator case.

Fixture mode is read-only. It disables approval, fault injection, and reset
instead of pretending a mutation occurred. Live mode enables a control only
after the required credential is entered deliberately. Credentials remain in
component memory, are never placed in browser storage, and are cleared after a
request.

Approval and completion are separate server calls. The approval route
authenticates the human and binds the exact action. The complete route can only
consume that server-side approval through the tool gateway.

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

`pnpm run test` performs a production build and server-renders all six routes.
The tests also verify that starter preview markers are absent, real simulator
identifiers are used, mutation routes are wired, and browser credential storage
APIs are not used.

## Current limitations

- Only the stale-DNS workflow has a connected end-to-end workflow API.
- Hosted fixture mode cannot reach a developer's local Python API.
- The audit view is session-scoped in the in-memory demo.
- Security and evaluation pages report only deterministic measured results and
  label unavailable model/production claims.
- Browser screenshots and visual-regression baselines are not yet published.
