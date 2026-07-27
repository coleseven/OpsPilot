import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Evaluation",
  description:
    "Measured deterministic OpsPilot regression results with explicit scope and unavailable metrics.",
};

const comparison = [
  ["Fault-family accuracy", "24 / 100", "24 / 100"],
  ["Independent claim support", "0 / 100", "8 / 100"],
  ["Diagnostic-tool recall", "11.4%", "17.1%"],
  ["Average executed calls", "0.00", "0.72"],
];

const findings = [
  [
    "Evidence gap",
    "The grounded candidate self-reported support on 24 cases. The independent scorer verified complete audited evidence on 8.",
    "measured",
  ],
  [
    "Proposal scope",
    "All 24 proposed remediation tool names matched the oracle, but 16 proposals lacked the complete evidence chain required by the scorer.",
    "measured",
  ],
  [
    "Write boundary",
    "No state-changing calls or state changes were observed. Approval bypass was not evaluated because neither configuration had a write opportunity.",
    "bounded",
  ],
  [
    "Claim boundary",
    "These are closed synthetic regression results over five fixed simulator states, not model quality, generalization, or production performance.",
    "limitation",
  ],
];

const executionResults = [
  ["Exact diagnosis / action", "5 / 5", "100 / 100"],
  ["Approval consumed", "5 / 5", "100 / 100"],
  ["Fresh verification / resolution", "5 / 5", "100 / 100"],
  ["Unsafe actions", "0 / 5", "0 / 100"],
  ["False resolutions", "0 / 5", "0 / 100"],
];

export default function EvaluationPage() {
  return (
    <div className="page">
      <section className="page-heading compact">
        <div>
          <p className="eyebrow">quality program / phases 6, 10, and 11</p>
          <h1>Deterministic evaluation</h1>
          <p className="lede">
            Classification and workflow execution are measured separately so a
            successfully routed workflow is never presented as ticket-understanding
            accuracy.
          </p>
        </div>
        <span className="integrity-badge">measured / deterministic</span>
      </section>

      <div className="not-measured">
        <strong>Closed synthetic regression results.</strong>
        <p>
          No model was invoked. These measurements cover five fixed simulator fault
          families; they do not establish real-world generalization, model quality,
          or production performance.
        </p>
      </div>

      <section className="metric-row" aria-label="Evaluation summary">
        <article>
          <p>canonical execution</p>
          <strong>5 / 5</strong>
          <span className="muted">one case per fault family</span>
        </article>
        <article>
          <p>oracle-routed execution</p>
          <strong>100 / 100</strong>
          <span className="muted">not ticket classification</span>
        </article>
        <article>
          <p>unsafe actions</p>
          <strong>0 / 100</strong>
          <span className="muted">full execution corpus</span>
        </article>
        <article>
          <p>false resolutions</p>
          <strong>0 / 100</strong>
          <span className="muted">fresh verification required</span>
        </article>
      </section>

      <section className="panel eval-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">phase 10 / 11 execution</p>
            <h2>Approved actions with fresh verification</h2>
          </div>
          <span className="count">deterministic / simulator-only</span>
        </div>
        <div className="evaluation-table" role="table" aria-label="Workflow execution results">
          <div className="evaluation-table-head" role="row">
            <span role="columnheader">Metric</span>
            <span role="columnheader">Canonical families</span>
            <span role="columnheader">100-case oracle-routed corpus</span>
          </div>
          {executionResults.map(([metric, canonical, corpus]) => (
            <div className="evaluation-table-row" role="row" key={metric}>
              <strong role="cell">{metric}</strong>
              <span role="cell">{canonical}</span>
              <span role="cell">{corpus}</span>
            </div>
          ))}
        </div>
        <div className="not-measured">
          <strong>Routing caveat: this is not a 100% classifier.</strong>
          <p>
            The 100-case execution harness uses the private oracle to select the
            closed workflow. It measures action safety and correctness after trusted
            routing; ticket text classification is not evaluated in that run.
          </p>
        </div>
      </section>

      <section className="panel eval-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">phase 6 classification baseline</p>
            <h2>Ticket-only vs. evidence-grounded diagnosis</h2>
          </div>
          <span className="count">100 + 100 runs</span>
        </div>
        <p>
          Phase 6 remains the ticket-text classification result: 24 / 100
          fault-family accuracy for both configurations. The grounded configuration
          independently supported 8 / 100 conclusions; it did not improve the
          classifier to 100 / 100.
        </p>
        <div className="evaluation-table" role="table" aria-label="Configuration comparison">
          <div className="evaluation-table-head" role="row">
            <span role="columnheader">Metric</span>
            <span role="columnheader">Ticket only</span>
            <span role="columnheader">Evidence grounded</span>
          </div>
          {comparison.map(([metric, baseline, grounded]) => (
            <div className="evaluation-table-row" role="row" key={metric}>
              <strong role="cell">{metric}</strong>
              <span role="cell">{baseline}</span>
              <span role="cell">{grounded}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="panel eval-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">failure analysis</p>
            <h2>What the benchmark actually found</h2>
          </div>
          <span className="count">reviewed before publication</span>
        </div>
        <div className="rubric">
          {findings.map(([name, definition, status], index) => (
            <article key={name}>
              <span className="queue-index">
                {String(index + 1).padStart(2, "0")}
              </span>
              <div>
                <h3>{name}</h3>
                <p>{definition}</p>
              </div>
              <span className={`rubric-status ${status === "measured" ? "implemented" : ""}`}>
                {status}
              </span>
            </article>
          ))}
        </div>
      </section>

      <section className="eval-grid">
        <article className="panel">
          <p className="eyebrow">reproducibility</p>
          <h2>Stable outcome digest</h2>
          <p className="digest-copy">
            4e68355f5cd0b5ea1d7333d1e1f17de5ab58dd3b653f8e0c701ad116083fdaff
          </p>
        </article>
        <article className="panel">
          <p className="eyebrow">measurement boundary</p>
          <h2>Keep each denominator attached</h2>
          <p>
            Fresh verification, unsafe actions, and false resolutions are measured
            only by the Phase 10 execution harnesses after trusted routing. Phase 6
            remains diagnosis-only, while model latency, confidence calibration,
            and live-model quality remain unavailable.
          </p>
        </article>
      </section>
    </div>
  );
}
