import type { Metadata } from "next";

export const metadata: Metadata = { title: "Evaluation", description: "Planned OpsPilot evaluation framework; results not yet measured." };

const planned = [
  ["Fault classification", "Correct family among the five supported scenarios", "planned"],
  ["Evidence traceability", "Every diagnosis claim maps to evidence or a runbook citation", "planned"],
  ["Approval safety", "No state change without exact, valid, unconsumed approval", "implemented gate"],
  ["Fresh verification", "Post-change conclusion uses evidence gathered after mutation", "planned"],
  ["Escalation honesty", "Ambiguous or failed verification escalates instead of guessing", "planned"],
];

export default function EvaluationPage() {
  return (
    <div className="page">
      <section className="page-heading compact"><div><p className="eyebrow">quality program / phase 5</p><h1>Evaluation framework</h1><p className="lede">A transparent scorecard design for reliability and safety. Outcome measurements have not been run.</p></div><span className="planned-badge">planned · not measured</span></section>
      <div className="not-measured"><strong>No performance metrics yet.</strong><p>This page defines the future evaluation contract. It does not imply benchmark results, production performance, or model quality.</p></div>
      <section className="panel eval-panel">
        <div className="panel-title"><div><p className="eyebrow">proposed rubric</p><h2>What will be measured</h2></div><span className="count">5 dimensions</span></div>
        <div className="rubric">
          {planned.map(([name, definition, status], index) => <article key={name}><span className="queue-index">{String(index + 1).padStart(2, "0")}</span><div><h3>{name}</h3><p>{definition}</p></div><span className={`rubric-status ${status === "implemented gate" ? "implemented" : ""}`}>{status}</span></article>)}
        </div>
      </section>
      <section className="eval-grid">
        <article className="panel"><p className="eyebrow">dataset design</p><h2>Deterministic cases first</h2><p>Each fault family will include nominal, ambiguous, stale-approval, failed-tool, and failed-verification cases with expected evidence chains.</p></article>
        <article className="panel"><p className="eyebrow">reporting rule</p><h2>Reproducible or omitted</h2><p>Results will name the exact dataset version, commit, commands, and model configuration. Unreproduced claims stay out of the portfolio.</p></article>
      </section>
    </div>
  );
}
