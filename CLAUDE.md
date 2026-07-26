# Claude Code Project Context

Read and follow `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md`, and the
workstream brief supplied with each task.

Work only inside the files named in the brief. Do not broaden scope, install
dependencies, change Git history, commit, or access external services unless the
lead engineer explicitly requests it.

Use only the currently authenticated Claude subscription allowance. Never use an
Anthropic API key, Console billing, pay-as-you-go credits, or overages. If the
subscription allowance is exhausted, stop and report that condition.

Before returning work:

1. Inspect existing interfaces instead of inventing parallel abstractions.
2. Add or update tests for changed behavior.
3. Run the narrowest relevant quality checks.
4. Summarize changed files, assumptions, and remaining risks.

Safety boundaries are product behavior, not optional documentation: state
changes must fail closed without approval, tool inputs must validate strictly,
and verification must use fresh evidence.
