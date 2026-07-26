# Design Decisions

This document is the current index of OpsPilot's cross-cutting design choices.
Architecture Decision Records preserve the context, alternatives, and
consequences of decisions that are expensive or unsafe to change casually.

All entries below are decisions for the target system. Phase 1 implements the
simulator, typed tools, approval, audit, and verification evidence contracts;
acceptance of a decision does not imply every later component is complete.

## ADR index

| ADR | Status | Decision |
|---|---|---|
| [001](adr/001-use-simulator.md) | Accepted | Use a deterministic simulator instead of production infrastructure |
| [002](adr/002-require-human-approval.md) | Accepted | Require human approval for every state-changing action |
| [003](adr/003-use-structured-tool-contracts.md) | Accepted | Put typed, validated contracts around every tool |
| [004](adr/004-separate-verifier-role.md) | Accepted | Verify outcomes independently from planning and execution |
| [005](adr/005-use-postgresql.md) | Accepted | Use PostgreSQL for durable application and audit data |

## Supporting design choices

### Limit version one to five incident categories

**Decision:** Support DNS failure, service unavailable, database connection
failure, disk-space exhaustion, and high CPU or memory usage.

**Why:** The set is broad enough to exercise different diagnostic paths but
small enough to build deterministic faults, strong tests, runbooks, and
ground-truth evaluation cases. Breadth without evaluation would weaken the
portfolio value.

### Use an explicit Python state machine first

**Decision:** Implement workflow transitions in application code before
considering a workflow framework.

**Why:** Explicit transitions make preconditions, approval boundaries, retry
limits, and audit events easy to review and test. A framework can be adopted
later if measured complexity justifies it; the domain state model must remain
independent of that choice.

### Separate roles by responsibility and permission

**Decision:** Use distinct triage, investigation, remediation-planning, and
verification responsibilities. Do not create a single role with every tool.

**Why:** The separation supports least privilege, targeted evaluation, clearer
failure diagnosis, and an independent check after mutation. Role separation
does not require separate infrastructure services or a large collection of
agents.

### Keep execution deterministic

**Decision:** The AI can select allowed diagnostics and propose remediation,
but deterministic application code validates and dispatches tools.

**Why:** Model output is probabilistic and untrusted. Authorization and state
mutation must be governed by application policy, schemas, workflow state, and
approval rather than prompt compliance.

### Use a model-provider abstraction

**Decision:** Keep model SDK details behind a small structured-generation
interface.

**Why:** OpsPilot should be able to compare providers and models without
rewriting workflow or permission logic. This also keeps the deterministic test
surface available through fake providers.

### Version prompts outside application code

**Decision:** Store role prompts as versioned files and record their versions
on agent and evaluation runs.

**Why:** Prompt changes alter system behavior and must be reviewable,
reproducible, and attributable in benchmark results.

### Use retrieval for original runbooks

**Decision:** Add retrieval from a deliberately small collection of original
troubleshooting and safety runbooks in a later phase.

**Why:** Retrieval can ground procedures and provide traceable evidence.
Retrieved content remains untrusted and cannot override tool or approval
policy. The project will measure whether retrieval improves results rather
than assuming that it does.

### Do not expose unrestricted shell access

**Decision:** Provide only named tools with narrow schemas and policies.

**Why:** Arbitrary commands would undermine reproducibility, least privilege,
approval binding, useful audit records, and simulator-only scope.

### Escalate safely

**Decision:** On low confidence, contradictory evidence, exhausted call limits,
invalid output, unavailable tools, rejected approval, or failed verification,
prefer escalation over invented evidence or repeated mutation.

**Why:** A visible unresolved outcome is safer and more honest than a false
resolution.

### Evaluate before making claims

**Decision:** Publish accuracy, safety, latency, and cost numbers only from
versioned, reproducible evaluation runs.

**Why:** The project is intended to demonstrate evaluation discipline.
Unmeasured resume or README claims would contradict that goal.

## Changing a decision

Small implementation choices can be updated in this document. A change that
alters a safety invariant, component boundary, persistent-data strategy, or
long-lived dependency should add a new ADR. Accepted ADRs are historical
records: supersede them rather than editing their original decision into a
different one.
