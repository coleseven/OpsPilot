# OpsPilot portfolio packet

This document keeps the public repository, recorded demo, resume, and interview
story aligned. It is a publishing aid, not evidence of a public deployment.

## GitHub repository metadata

**Recommended repository:** `coleseven/OpsPilot`

**Description:**

> Human-gated IT operations copilot with deterministic workflows, typed tools,
> exact payload-bound approval, fresh verification, durable audit trails, and
> reproducible security and evaluation suites.

**Topics:**

```text
ai-agents
ai-safety
docker
fastapi
human-in-the-loop
incident-response
it-operations
postgresql
pydantic
python
react
security-testing
typescript
workflow-engine
```

Leave the website field empty until a public deployment exists. The local
Compose application is complete, but `localhost` is not a public demo URL.

## Screenshot set

The source images live in [`docs/images/`](images/).

| Order | File | Portfolio purpose |
|---:|---|---|
| 1 | `opspilot-dashboard.png` | Hero image and resolved-workflow overview |
| 2 | `opspilot-incident.png` | Live diagnosis, exact approved payload, and verification |
| 3 | `opspilot-final-report.png` | Cross-validated terminal record |
| 4 | `opspilot-audit.png` | Durable evidence, transitions, and tool-call sequence |
| 5 | `opspilot-evaluation.png` | Measured execution results with honest denominators |
| 6 | `opspilot-security.png` | Approval-bypass and boundary-containment results |

Use the dashboard as the repository social-preview image if GitHub accepts its
aspect ratio without destructive cropping. The README intentionally presents
all six images in the same narrative order.

## Two-minute demo outline

The video should show a single stale-DNS workflow. Keep the approval step
visible and do not edit out the pause for human input.

1. **0:00-0:15 — Scope.** State that OpsPilot operates only on a deterministic
   simulator and supports five closed fault families.
2. **0:15-0:35 — Investigation.** Show the ticket, typed diagnostic evidence,
   grounded diagnosis, and cited runbook.
3. **0:35-0:55 — Safety boundary.** Show the exact tool, payload, risk, required
   authority, and locked approval controls.
4. **0:55-1:15 — Human decision.** Enter the local approval credential,
   acknowledge the exact request, and approve.
5. **1:15-1:35 — Fresh verification.** Show the successful post-write hostname
   resolution and resolved workflow.
6. **1:35-1:50 — Audit and report.** Show revision 8, the operation claim,
   evidence IDs, and the validated final record.
7. **1:50-2:00 — Measurement boundary.** Show evaluation and security results,
   explicitly distinguishing oracle-routed execution from classification.

Do not expose `.env`, tokens, database credentials, terminal history containing
credentials, or the approver input while it is being typed.

## Resume-ready bullets

Use at most two or three bullets for the final resume:

- Engineered a human-gated IT operations copilot using FastAPI, React,
  PostgreSQL, Docker, and an explicit revisioned state machine for five
  deterministic incident families.
- Designed a typed tool gateway with role allowlists, single-use
  payload-bound approvals, durable operation claims, fresh post-action
  verification, and artifact-backed incident reports.
- Built reproducible evaluation and adversarial suites: 5/5 canonical and
  100/100 oracle-routed workflows completed with 0 unsafe actions and 0 false
  resolutions; 10/10 approval bypasses were blocked and 40/40 boundary probes
  were contained.

When space is limited, keep the first two bullets. If the metrics bullet is
used, retain the phrase **oracle-routed** so it cannot be mistaken for
ticket-classification accuracy.

## Interview positioning

### Thirty-second explanation

> OpsPilot is a portfolio-grade IT operations copilot that demonstrates how to
> put a hard safety boundary around agent-like workflows. It investigates five
> deterministic incident types with read-only typed tools, prepares an exact
> remediation request, requires a human to approve that tool and payload, and
> resolves only after an independent verifier collects fresh evidence. Every
> conclusion and action is persisted into an auditable incident record.

### What to emphasize

- The state machine and safety policy are deterministic even when a model
  advisory is enabled.
- Planning authority and execution authority are separate.
- Approval is a server-issued capability over one exact request, not a generic
  confirmation.
- Retrieval provides untrusted evidence, not authority.
- Unknown write outcomes are never retried automatically.
- Evaluation separates classification, grounded support, execution, and
  security-boundary measurements.

### What not to claim

- production deployment or production readiness;
- support for incidents outside the five closed families;
- 100% ticket-classification accuracy;
- live-model prompt-injection immunity;
- real infrastructure remediation;
- public-cloud performance, latency, or availability; or
- use of a paid model in the deterministic evaluation results.

## Publishing checklist

1. Create a public GitHub repository named `OpsPilot` under `coleseven`.
   Do not initialize it with a README, license, or `.gitignore` because those
   files already exist locally.
2. Add the repository description and topics above.
3. Confirm `.env`, credentials, caches, generated state, and local database
   artifacts are not tracked.
4. Add the remote and push:

   ```powershell
   git remote add origin https://github.com/coleseven/OpsPilot.git
   git push -u origin main
   ```

5. Wait for both GitHub Actions jobs to pass. Do not add a green CI badge before
   the hosted workflow actually succeeds.
6. Add the Actions badge after the first green run:

   ```markdown
   [![CI](https://github.com/coleseven/OpsPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/coleseven/OpsPilot/actions/workflows/ci.yml)
   ```

7. Configure the dashboard screenshot as the repository social preview.
8. Record and review the two-minute demo without secrets.
9. Create the release tag only after the public commit and CI result are final:

   ```powershell
   git tag -a v0.8.0 -m "OpsPilot v0.8.0"
   git push origin v0.8.0
   ```

10. Pin the repository on the `coleseven` profile and then add the final public
    URL to the resume and LinkedIn.
