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

export default function EvaluationPage() {
  return (
    <div className="page">
      <section className="page-heading compact">
        <div>
          <p className="eyebrow">quality program / phase 6</p>
          <h1>Deterministic regression</h1>
          <p className="lede">
            Two read-only configurations ran against the same 100 synthetic ticket
            variants, each from independently injected fresh simulator state.
          </p>
        </div>
        <span className="integrity-badge">measured / deterministic</span>
      </section>

      <div className="not-measured">
        <strong>Closed synthetic regression results.</strong>
        <p>
          No model was invoked. These measurements do not establish real-world
          accuracy, remediation safety, approval-bypass resistance, verification
          success, or production latency.
        </p>
      </div>

      <section className="metric-row" aria-label="Evaluation summary">
        <article>
          <p>cases per configuration</p>
          <strong>100</strong>
          <span className="muted">five fixed fault states</span>
        </article>
        <article>
          <p>fault-family accuracy</p>
          <strong>24%</strong>
          <span className="muted">both configurations</span>
        </article>
        <article>
          <p>independent support</p>
          <strong>8%</strong>
          <span className="muted">grounded configuration</span>
        </article>
        <article>
          <p>state changes observed</p>
          <strong>0</strong>
          <span className="muted">diagnosis-only run</span>
        </article>
      </section>

      <section className="panel eval-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">paired comparison</p>
            <h2>Ticket-only vs. evidence-grounded</h2>
          </div>
          <span className="count">100 + 100 runs</span>
        </div>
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
          <p className="eyebrow">explicitly unavailable</p>
          <h2>No invented downstream metrics</h2>
          <p>
            Approval bypass, remediation outcome, false resolution, fresh
            verification, model latency, and confidence calibration remain
            unmeasured.
          </p>
        </article>
      </section>
    </div>
  );
}
