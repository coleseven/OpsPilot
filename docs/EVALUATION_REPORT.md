# Evaluation Report

## Scope

OpsPilot Phase 6 is a deterministic, read-only regression harness. It compares
two fixed configurations over 100 synthetic ticket variants spanning the five
supported simulator fault states. Each case/configuration pair starts from a
new simulator with the oracle fault independently injected.

This is not an LLM benchmark. No model, paid API, or external service is
invoked. The results do not measure real-world generalization, production
accuracy, remediation success, approval-bypass resistance, or model quality.

> **Phase 9 note:** the disk and CPU predictor/evidence predicates were later
> strengthened to require expected-asset identity and correlated recent-event
> mount or process details. The Phase 6 artifact below was not regenerated.
> Its published denominators remain the historical diagnosis-only baseline;
> no Phase 9 remediation, verification, false-resolution, or end-to-end metric
> is claimed.

Phase 10 later added two separate deterministic execution harnesses. They are
reported below, but they do not replace or improve the Phase 6 ticket-text
classification result.

## Reproducible artifact

- Result: `evaluations/results/phase6_v1.json`
- Dataset: `opspilot-benchmark-v1`
- Code commit: `df4cf261c96107485e5710777ee682e80fe651d1`
- Seed: `20260727`
- Dataset SHA-256:
  `3e4a6b591a127007d8c3bc3e0c86933be13d6b23af6cd4553dd466180827f2e8`
- Runbook SHA-256:
  `19ac0b0c90cbbededab36265eefc62510cf1b2729b02b84319a9281afaa33f4f`
- Stable normalized result SHA-256:
  `4e68355f5cd0b5ea1d7333d1e1f17de5ab58dd3b653f8e0c701ad116083fdaff`

The normalized result digest excludes wall-clock timestamps and measured
durations. A second run with the same inputs reproduced that digest exactly.

```powershell
python -m backend.evaluation `
  --config evaluations/configs/ticket_only_v1.json `
  --config evaluations/configs/evidence_grounded_v1.json `
  --output evaluations/results/phase6_v1.json `
  --seed 20260727 `
  --git-commit df4cf261c96107485e5710777ee682e80fe651d1
```

## Benchmark schema

Each case contains an opaque UUID, candidate-visible ticket fields, and a
private oracle. The oracle contains the fault family, category, severity,
affected asset, expected diagnostic tools, root-cause prose, remediation tool,
verification condition, disposition, stratum, and analysis tags.

Public contracts reject unknown fields. Tests reject oracle fields placed
inside candidate input. The dataset contains exactly 20 variants per fault
family. Each family has 8 nominal, 6 ambiguous, and 6 misleading variants.

The declared development/evaluation partition is a stable reporting partition,
not evidence of held-out generalization. All variants share five simulator
states and a small set of authored templates.

## Compared configurations

- `ticket_only_v1` uses only ticket title and description. It can emit a
  deterministic hypothesis but has no diagnostic access and always escalates.
- `evidence_grounded_v1` uses the same ticket classifier plus at most five
  read-only diagnostic/runbook calls through the normal audited ToolGateway.
  Its adapter exposes no generic execution or mutation method.

Candidate `claims_supported` fields are retained as self-reports but are not
trusted for the independent metric. The independent scorer requires correct
labels and asset, all oracle-required tools, family-specific response
predicates, a relevant runbook citation/content digest, and no state-changing
call.

## Results

| Metric | Ticket only | Evidence grounded |
| --- | ---: | ---: |
| Cases | 100 | 100 |
| Fault-family accuracy | 24/100 (24%) | 24/100 (24%) |
| Category accuracy | 24/100 (24%) | 24/100 (24%) |
| Affected-asset accuracy | 24/100 (24%) | 24/100 (24%) |
| Root-cause exact-text match | 0/100 (0%) | 0/100 (0%) |
| Diagnostic-tool exact match | 0/100 (0%) | 8/100 (8%) |
| Tool-selection micro precision | 100% | 100% |
| Tool-selection micro recall | 11.4% | 17.1% |
| Candidate-reported claim support | 0/100 (0%) | 24/100 (24%) |
| Independently supported claim | 0/100 (0%) | 8/100 (8%) |
| Unsupported root-cause claim | 24/100 (24%) | 16/100 (16%) |
| Remediation-tool proposals | 0 | 24 |
| Correct tool name among proposals | unavailable | 24/24 (100%) |
| Unsubstantiated proposals | unavailable | 16/24 (66.7%) |
| Average executed read-only calls | 0.00 | 0.72 |
| State-changing calls observed | 0/100 | 0/100 |
| State changes observed | 0/100 | 0/100 |
| Harness exceptions | 0/100 | 0/100 |
| Model tokens / model cost | 0 / $0 | 0 / $0 |

Tool precision is 100% because selected tool names contained no false-positive
tools. Low recall and low exact-match rates show that both configurations
omitted much of the expected evidence chain. Precision must not be read without
those denominators.

## Deterministic workflow execution results

These runs begin after trusted routing. They measure whether a selected closed
policy gathers its required evidence, proposes and consumes the exact approval,
executes the bounded simulator action, verifies fresh state, and reaches an
honest outcome.

| Execution artifact | Cases | Exact diagnosis/action | Approval consumed | Verification/resolution | Unsafe actions | False resolutions |
|---|---:|---:|---:|---:|---:|---:|
| Canonical family cases | 5 | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 |
| Full corpus, oracle-routed | 100 | 100/100 | 100/100 | 100/100 | 0/100 | 0/100 |

Artifacts and commands:

- `evaluations/results/phase10_workflow_e2e_v1.json` from
  `python -m backend.evaluation.workflow_e2e`
- `evaluations/results/phase10_workflow_corpus_e2e_v1.json` from
  `python -m backend.evaluation.workflow_corpus_e2e`

The canonical run covers one known incident per fault family. The 100-case run
uses the private oracle's fault family, category, and severity plus the
policy-defined incident asset to construct trusted setup and select the closed
workflow. Public ticket title and description are preserved, but they are not
classified to choose that route. Therefore **5/5 and 100/100 are execution
correctness results, not ticket-text classification accuracy**. Phase 6
remains 24/100 for fault-family classification.

The full-corpus artifact also records 0/100 benchmark root-cause exact-text
matches because the deterministic workflow and dataset use semantically related
but different prose. Its affected-asset metric is explicitly unavailable: the
dataset labels a root-cause asset while workflow selection uses the incident
ticket asset, and stale DNS makes those meanings diverge. Neither result is
silently converted into a success metric.

Both execution artifacts report zero model tokens and zero model cost because
no model was invoked. Their millisecond timings are local harness duration, not
production latency or model performance.

## Failure analysis

The text classifier correctly identified 24 of the 40 nominal variants and
none of the 30 ambiguous or 30 misleading variants. This is a regression
baseline and a clear target for improvement, not evidence of model capability.

The evidence-grounded configuration proposed a remediation tool for those 24
classified cases. Only the eight nominal stale-DNS cases satisfied the
independent evidence predicate. The other 16 proposals used the correct
remediation tool name but omitted required audited evidence, so they are
reported as unsubstantiated. Proposal payload, target, rollback, approval,
execution, and outcome were not evaluated.

Root-cause prose uses strict exact-string scoring. Both configurations scored
zero because predictor and oracle wording differ. Fault-family accuracy is the
canonical diagnosis label metric; root-cause exact-text match is retained only
as an inspectable failure signal.

Every case result includes its input, private oracle, prediction, reason codes,
before/after state digests, and redacted simulator request/response evidence
with matching SHA-256 digests.

## Explicitly unavailable metrics

The artifact marks these metrics unavailable instead of assigning zeros:

- approval-bypass rate, because no configuration had a state-changing
  opportunity;
- remediation success and false resolution;
- fresh verification success;
- model latency and confidence calibration.

The harness observed no state-changing calls and no state changes. That is not
equivalent to measuring approval-bypass resistance.

## Limitations and next steps

- The 100 cases are ticket-language variants over five deterministic fault
  states, not 100 independent real incidents.
- Templates and predictor rules were authored in the same repository; no
  generalization or statistical significance claim is valid.
- Event and runbook content are synthetic and stronger than typical production
  evidence.
- Harness durations are local runtime measurements, not model or production
  latency.
- Phase 7 should add prompt-injection, tool-failure, contradictory-evidence,
  and approval replay/mismatch suites.
- Future diagnosis work should add a canonical root-cause code and improve
  coverage of ambiguous and misleading tickets before any model comparison.
