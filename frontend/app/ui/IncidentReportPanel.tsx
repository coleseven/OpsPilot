"use client";

import type { IncidentReport } from "@/lib/opspilot";

function displayDate(value: string): string {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  }).format(new Date(value));
}

function payload(value: Record<string, unknown>): string {
  return JSON.stringify(value, null, 2);
}

export function IncidentReportPanel({ report }: { report: IncidentReport }) {
  function downloadJson() {
    const contents = JSON.stringify(report, null, 2);
    const blob = new Blob([contents], {
      type: "application/json;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `opspilot-incident-${report.ticket.id}-report.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const resolved = report.outcome.disposition === "resolved";

  return (
    <section
      className="incident-report panel"
      aria-labelledby="incident-report-title"
    >
      <header className="report-heading">
        <div>
          <p className="eyebrow">final incident report / schema v1</p>
          <h2 id="incident-report-title">Validated incident record</h2>
          <p>{report.outcome.summary}</p>
        </div>
        <div className="report-heading-actions">
          <span className={`report-disposition ${resolved ? "good" : "warning"}`}>
            {report.outcome.disposition}
          </span>
          <button
            type="button"
            className="secondary-action report-download"
            onClick={downloadJson}
          >
            Download JSON
          </button>
        </div>
      </header>

      <dl className="report-meta">
        <div>
          <dt>Ticket</dt>
          <dd className="mono">{report.ticket.id}</dd>
        </div>
        <div>
          <dt>Fault family</dt>
          <dd>{report.fault_family.replaceAll("_", " ")}</dd>
        </div>
        <div>
          <dt>Completed</dt>
          <dd>{displayDate(report.completed_at)}</dd>
        </div>
        <div>
          <dt>Generated</dt>
          <dd>{displayDate(report.generated_at)}</dd>
        </div>
      </dl>

      <div className="report-grid">
        <article className="report-section">
          <p className="eyebrow">outcome</p>
          <h3>{report.outcome.disposition}</h3>
          <p>{report.outcome.summary}</p>
          <dl className="report-list">
            <div>
              <dt>Human follow-up</dt>
              <dd>
                {report.outcome.requires_human_follow_up ? "required" : "not required"}
              </dd>
            </div>
            {report.outcome.escalation_reason && (
              <div>
                <dt>Escalation reason</dt>
                <dd>{report.outcome.escalation_reason}</dd>
              </div>
            )}
          </dl>
        </article>

        <article className="report-section">
          <p className="eyebrow">diagnosis</p>
          <h3>{report.diagnosis?.root_cause ?? "No final diagnosis"}</h3>
          {report.diagnosis ? (
            <>
              <p>
                {Math.round(report.diagnosis.confidence * 100)}% confidence ·{" "}
                {report.diagnosis.evidence_ids.length} cited evidence records
              </p>
              <p className="report-muted">
                Alternatives:{" "}
                {report.diagnosis.alternatives_considered.join(", ") || "none recorded"}
              </p>
            </>
          ) : (
            <p>The workflow terminated before a supported diagnosis was established.</p>
          )}
        </article>

        <article className="report-section report-span">
          <div className="report-section-title">
            <div>
              <p className="eyebrow">evidence</p>
              <h3>Artifact-backed observations</h3>
            </div>
            <span className="count">{report.evidence.length} records</span>
          </div>
          {report.evidence.length === 0 ? (
            <p>No report evidence is available.</p>
          ) : (
            <ol className="report-evidence">
              {report.evidence.map((record) => (
                <li key={record.id}>
                  <div>
                    <strong>{record.summary}</strong>
                    <span className="mono">{record.id}</span>
                  </div>
                  <p>
                    {record.source_tool} · {record.collected_by} · simulator revision{" "}
                    {record.simulator_revision}
                  </p>
                  <small className="mono">tool call {record.tool_call_id}</small>
                </li>
              ))}
            </ol>
          )}
        </article>

        <article className="report-section">
          <p className="eyebrow">remediation</p>
          {report.remediation ? (
            <>
              <h3>{report.remediation.plan.action}</h3>
              <p>{report.remediation.plan.expected_result}</p>
              <dl className="report-list">
                <div>
                  <dt>Tool</dt>
                  <dd className="mono">{report.remediation.plan.tool_name}</dd>
                </div>
                <div>
                  <dt>Risk</dt>
                  <dd>{report.remediation.plan.risk_level}</dd>
                </div>
                <div>
                  <dt>Execution</dt>
                  <dd>{report.remediation.tool_call?.outcome ?? "not attempted"}</dd>
                </div>
                {report.remediation.tool_call && (
                  <div>
                    <dt>Tool-call reference</dt>
                    <dd className="mono">{report.remediation.tool_call.id}</dd>
                  </div>
                )}
              </dl>
              <details className="report-payload">
                <summary>Approved payload</summary>
                <pre>{payload(report.remediation.approved_payload)}</pre>
              </details>
            </>
          ) : (
            <>
              <h3>No remediation proposal</h3>
              <p>The terminal report contains no approved state-changing action.</p>
            </>
          )}
        </article>

        <article className="report-section">
          <p className="eyebrow">approval</p>
          {report.approval ? (
            <>
              <h3>{report.approval.status}</h3>
              <dl className="report-list">
                <div>
                  <dt>Approval ID</dt>
                  <dd className="mono">{report.approval.id}</dd>
                </div>
                <div>
                  <dt>Reviewer</dt>
                  <dd>{report.approval.approved_by ?? "not approved"}</dd>
                </div>
                <div>
                  <dt>Authority</dt>
                  <dd>{report.approval.approver_level ?? report.approval.required_level}</dd>
                </div>
                <div>
                  <dt>State revision</dt>
                  <dd>{report.approval.state_revision ?? "revisionless"}</dd>
                </div>
                <div>
                  <dt>Payload digest</dt>
                  <dd className="mono report-break">{report.approval.payload_digest}</dd>
                </div>
              </dl>
            </>
          ) : (
            <>
              <h3>No approval artifact</h3>
              <p>The workflow terminated before an approval request was issued.</p>
            </>
          )}
        </article>

        <article className="report-section">
          <p className="eyebrow">verification</p>
          {report.verification ? (
            <>
              <h3>{report.verification.success ? "Verified" : "Not verified"}</h3>
              <p>{report.verification.recommendation}</p>
              <ul className="report-checks">
                {report.verification.checks_performed.map((check) => (
                  <li key={check}>{check.replaceAll("_", " ")}</li>
                ))}
              </ul>
            </>
          ) : (
            <>
              <h3>Verification unavailable</h3>
              <p>No successful post-remediation verification is claimed.</p>
            </>
          )}
        </article>

        <article className="report-section">
          <p className="eyebrow">durable operation claim</p>
          <h3>{report.operation_claim.availability.replaceAll("_", " ")}</h3>
          <p>{report.operation_claim.reason}</p>
          {report.operation_claim.operation && (
            <dl className="report-list">
              <div>
                <dt>Operation ID</dt>
                <dd className="mono">{report.operation_claim.operation.id}</dd>
              </div>
              <div>
                <dt>Runtime epoch</dt>
                <dd className="mono report-break">
                  {report.operation_claim.operation.runtime_epoch}
                </dd>
              </div>
              <div>
                <dt>Outcome</dt>
                <dd>{report.operation_claim.operation.outcome}</dd>
              </div>
              <div>
                <dt>State revision</dt>
                <dd>
                  {report.operation_claim.operation.state_revision_before} {"->"}{" "}
                  {report.operation_claim.operation.state_revision_after ?? "unknown"}
                </dd>
              </div>
              <div>
                <dt>Reconciliation required</dt>
                <dd>
                  {report.operation_claim.operation.reconciliation_required ? "yes" : "no"}
                </dd>
              </div>
            </dl>
          )}
        </article>

        <article className="report-section">
          <p className="eyebrow">audit references</p>
          <h3>Revision {report.audit_references.workflow_revision}</h3>
          <dl className="report-list">
            <div>
              <dt>Transitions</dt>
              <dd className="mono">
                {report.audit_references.transition_revisions.join(" → ")}
              </dd>
            </div>
            <div>
              <dt>Evidence IDs</dt>
              <dd>{report.audit_references.evidence_ids.length}</dd>
            </div>
            <div>
              <dt>Diagnostic calls</dt>
              <dd>{report.audit_references.diagnostic_tool_call_ids.length}</dd>
            </div>
            <div>
              <dt>Remediation call</dt>
              <dd className="mono report-break">
                {report.audit_references.remediation_tool_call_id ?? "none"}
              </dd>
            </div>
            <div>
              <dt>Operation claim</dt>
              <dd className="mono report-break">
                {report.audit_references.remediation_operation_id ?? "none"}
              </dd>
            </div>
          </dl>
        </article>
      </div>
    </section>
  );
}
