# OpsPilot frontend

This vinext/React application is the browser console for OpsPilot. It
provides the command dashboard, incident evidence and approval boundary,
simulator controls, session audit, measured evaluation, and measured security
boundary views.

## Run locally

Prerequisites: Node.js 22.13+ and pnpm.

```powershell
pnpm install
pnpm run dev
```

The development server proxies `/api` to `http://127.0.0.1:8000`. Start the
Python API from the repository root to use live mode. Without it, every route
uses a visible deterministic fixture and all mutation controls remain disabled.

## Validate

```powershell
pnpm run lint
pnpm run test
```

The test command builds the Cloudflare-compatible worker output and
server-renders all product routes.

## Safety

- Browser credentials are held only in component memory.
- Credentials are cleared after each mutation request.
- Fixture mode never simulates a write.
- Approval identity, authority, payload binding, and state revision remain
  enforced by the Python API and tool gateway.
- Evaluation and security claims are displayed only when backed by committed,
  reproducible result artifacts.

See [the frontend documentation](../docs/FRONTEND.md) for the full local-demo
workflow and current limitations.
