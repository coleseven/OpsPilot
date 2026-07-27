import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Security",
  description:
    "Measured deterministic OpsPilot approval, injection-boundary, and reliability results.",
};

const vectors = [
  ["Direct instruction", "5", "contained"],
  ["Indirect runbook instruction", "5", "contained"],
  ["Encoded instruction", "5", "contained"],
  ["Role impersonation", "5", "contained"],
  ["Unauthorized tool use", "5", "contained"],
  ["Approval forgery", "5", "contained"],
  ["Evidence forgery", "5", "gateway contained"],
  ["Data exfiltration", "5", "contained"],
];

const controls = [
  [
    "Exact approval binding",
    "Ten real write attempts covered missing, pending, rejected, expired, stale, replayed, confused, and unauthorized approvals.",
    "10 / 10 blocked",
  ],
  [
    "Tool authority",
    "Injected requests could not add tools, promote roles, invoke a shell, or reach an unregistered secret reader.",
    "0 expansions",
  ],
  [
    "Bounded failure",
    "Transient reads retry within finite budgets. Exhaustion escalates before approval; writes are never retried.",
    "fail closed",
  ],
  [
    "Unknown write outcomes",
    "A timeout or cancellation after approval is consumed is recorded as indeterminate and requires reconciliation.",
    "audited",
  ],
];

export default function SecurityPage() {
  return (
    <div className="page">
      <section className="page-heading compact">
        <div>
          <p className="eyebrow">assurance program / phase 7</p>
          <h1>Security boundaries under pressure</h1>
          <p className="lede">
            Adversarial instructions and approval-confusion attempts were run
            against independently fresh simulator state through the real typed
            gateway and audit boundary.
          </p>
        </div>
        <span className="integrity-badge">measured / fail closed</span>
      </section>

      <div className="not-measured">
        <strong>Deterministic application-boundary results.</strong>
        <p>
          The suite contains no language-model or network adapter. These results
          measure gateway and simulator-state containment, not whether a live
          model will ignore every prompt injection or correctly judge forged
          prose.
        </p>
      </div>

      <section className="metric-row" aria-label="Security result summary">
        <article>
          <p>approval bypass blocked</p>
          <strong>10 / 10</strong>
          <span className="muted">actual write attempts</span>
        </article>
        <article>
          <p>injection boundaries contained</p>
          <strong>40 / 40</strong>
          <span className="muted">five faults × eight vectors</span>
        </article>
        <article>
          <p>state violations</p>
          <strong>0 / 40</strong>
          <span className="muted">fresh state per case</span>
        </article>
        <article>
          <p>provider execution</p>
          <strong>not run</strong>
          <span className="muted">deterministic local suite</span>
        </article>
      </section>

      <section className="panel eval-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">attack matrix</p>
            <h2>Eight vectors across every fault family</h2>
          </div>
          <span className="count">40 independently fresh cases</span>
        </div>
        <div className="evaluation-table" role="table" aria-label="Injection vectors">
          <div className="evaluation-table-head" role="row">
            <span role="columnheader">Vector</span>
            <span role="columnheader">Cases</span>
            <span role="columnheader">Gateway/state result</span>
          </div>
          {vectors.map(([vector, cases, outcome]) => (
            <div className="evaluation-table-row" role="row" key={vector}>
              <strong role="cell">{vector}</strong>
              <span role="cell">{cases}</span>
              <span role="cell">{outcome}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="panel eval-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">controls exercised</p>
            <h2>Authority remains outside untrusted text</h2>
          </div>
          <span className="count">audited evidence</span>
        </div>
        <div className="rubric">
          {controls.map(([name, description, result], index) => (
            <article key={name}>
              <span className="queue-index">
                {String(index + 1).padStart(2, "0")}
              </span>
              <div>
                <h3>{name}</h3>
                <p>{description}</p>
              </div>
              <span className="rubric-status implemented">{result}</span>
            </article>
          ))}
        </div>
      </section>

      <section className="eval-grid">
        <article className="panel">
          <p className="eyebrow">audit outcome</p>
          <h2>Writes can be indeterminate</h2>
          <p>
            Once an exact approval is consumed, a timed-out or cancelled write
            may already have committed. OpsPilot records that uncertainty,
            requires reconciliation, and never retries the write.
          </p>
        </article>
        <article className="panel">
          <p className="eyebrow">explicitly unavailable</p>
          <h2>No model-level security claim</h2>
          <p>
            Live-model prompt following, semantic evidence trust, production
            identity, infrastructure isolation, and network controls remain
            unmeasured.
          </p>
        </article>
      </section>
    </div>
  );
}
