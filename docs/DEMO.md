# Deterministic demo

OpsPilot's portfolio demo uses only the local deterministic simulator. It does
not call a model, connect to production infrastructure, or require a paid
service.

## Safe preview

Start the API, then run:

```powershell
python -m uvicorn backend.main:create_app --factory
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo.ps1
```

The default script is read-only. It checks liveness and readiness, then prints
the simulator state and its seven synthetic assets. It will not reset the
simulator, inject a fault, approve an action, or run remediation.

Open `http://localhost:3000` if the frontend is running, or use the API's
interactive documentation at `http://localhost:8000/api/docs`.

## Approval-gated workflow walkthrough

This walkthrough changes only the deterministic simulator. Without
`OPSPILOT_DATABASE_URL` it is process-local; with a migrated database it uses
the durable simulator snapshot and restart-safe workflow coordinator. Use
long, local-only values and configure the API before starting it:

```powershell
$env:OPSPILOT_ENABLE_SIMULATOR_CONTROLS = "true"
$env:OPSPILOT_ADMIN_TOKEN = "<local-admin-token-at-least-16-characters>"
$env:OPSPILOT_APPROVER_TOKEN = "<local-reviewer-token-at-least-16-characters>"
$env:OPSPILOT_APPROVER_ACTOR_ID = "reviewer@local.test"
$env:OPSPILOT_APPROVER_LEVEL = "admin"
python -m uvicorn backend.main:create_app --factory
```

Keep the same environment values in the terminal that runs the demo:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo.ps1 -AllowStateChanges
```

The current PowerShell script demonstrates stale DNS:

1. verifies both health endpoints;
2. resets only the deterministic simulator;
3. injects the `stale_dns_record` fixture;
4. runs bounded, read-only diagnostics;
5. displays the exact proposed remediation and approval identifier;
6. pauses until the operator types `APPROVE <approval-id>`;
7. sends that exact approval through the authenticated approval endpoint;
8. completes remediation and prints fresh verification and audit evidence.
9. retrieves the terminal artifact-backed incident report.

Closing the prompt or entering any other text stops before approval and
remediation. The browser or script does not choose the tool payload: the
server-side approval gate binds the exact proposal created during preparation.

## What to point out

- Ticket and runbook text are untrusted data.
- Investigation tools are read-only and role-allowlisted.
- The proposed DNS change remains pending until a human approves that exact
  action.
- Approval identity and authority come from server configuration, not the
  request body.
- The verifier collects fresh evidence after the mutation.
- The audit response includes evidence, state transitions, and tool attempts.
- The final report cross-references those artifacts and can be downloaded as
  JSON from the incident page after a terminal outcome.
- The evaluation and security pages distinguish measured deterministic results
  from unavailable model and production claims.

The browser exposes equivalent local workflows for the other four fixed ticket
IDs: stopped SQL, disk exhaustion, high CPU, and unreachable DNS. Select or
inject the matching simulator fault, open its incident record, prepare
diagnostics, and inspect the exact server-issued approval request. The disk
action is capped at 10 GiB of simulator-designated temporary files; the CPU
action names only the evidenced `intranet-worker`. Every family verifies fresh
post-write state and escalates when the evidence is incomplete.

These are deterministic simulator demonstrations, not live infrastructure
operations or measured production outcomes. The Phase 6 evaluation remains a
separate diagnosis-only artifact and does not measure these end-to-end paths.

## Reset and cleanup

The default API stores simulator and workflow state in the process; stop it to
discard that state. With `OPSPILOT_DATABASE_URL` configured and Alembic at
`0003_durable_simulator_state`, workflow, simulator, approval, audit,
operation-claim, and final-report source state persists across process restart.

The optional Ollama advisory is not required for this demo and remains disabled
by default. It was not run in the verified environment because no local Ollama
installation was available. Do not configure API-key billing or paid model
access for the demo.
