"use client";

import { useEffect, useState } from "react";
import { evidence, fixtureTicket, readJson, sendJson, type Ticket, type WorkflowRun } from "@/lib/opspilot";
import { DataSourceBadge, Notice } from "./Status";

function retrievalMetadata(
  record: WorkflowRun["evidence"][number],
): { citation?: string; digest?: string; excerpt?: string } {
  const matches = record.data.matches;
  if (!Array.isArray(matches) || matches.length === 0) return {};
  const first = matches[0];
  if (typeof first !== "object" || first === null) return {};
  const match = first as Record<string, unknown>;
  return {
    citation: typeof match.citation === "string" ? match.citation : undefined,
    digest:
      typeof match.content_digest === "string"
        ? match.content_digest
        : undefined,
    excerpt: typeof match.excerpt === "string" ? match.excerpt : undefined,
  };
}

export function IncidentDetail() {
  const [ticket, setTicket] = useState(fixtureTicket);
  const [apiConnected, setApiConnected] = useState(false);
  const [workflow, setWorkflow] = useState<WorkflowRun | null>(null);
  const [token, setToken] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const [action, setAction] = useState<"idle" | "preparing" | "approving" | "rejecting">("idle");
  const [message, setMessage] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    readJson<Ticket>(`/api/tickets/${fixtureTicket.id}`, fixtureTicket, controller.signal)
      .then(async (result) => {
        setTicket(result.data);
        if (result.source === "live") {
          setApiConnected(true);
          const response = await fetch(`/api/workflows/stale-dns/${fixtureTicket.id}`, { signal: controller.signal, cache: "no-store" });
          if (response.ok) setWorkflow(await response.json() as WorkflowRun);
        }
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  const source = workflow ? "live" : "fixture";
  const displayedEvidence = workflow
    ? workflow.evidence.map((record) => {
        const metadata = retrievalMetadata(record);
        return {
          id: record.id,
          time: new Date(record.observed_at).toLocaleTimeString([], {
            hour12: false,
          }),
          kind: record.source_tool === "search_runbooks" ? "retrieval" as const : "observation" as const,
          title: record.summary,
          detail: `Collected by ${record.source_tool} at simulator revision ${record.simulator_revision}.`,
          ...metadata,
        };
      })
    : evidence;
  const liveRunbook = workflow?.evidence
    .map(retrievalMetadata)
    .find((item) => item.citation);
  const awaitingApproval = workflow?.status === "awaiting_approval";
  const armed =
    apiConnected &&
    awaitingApproval &&
    Boolean(workflow?.approval_id) &&
    token.trim().length >= 16 &&
    acknowledged &&
    action === "idle";
  const approvalHeading =
    workflow?.status === "resolved"
      ? "Verification complete"
      : workflow?.status === "escalated"
        ? "Escalation required"
        : "Change DNS record";

  async function prepare() {
    setAction("preparing");
    setMessage(undefined);
    try {
      setWorkflow(await sendJson<WorkflowRun>(`/api/workflows/stale-dns/${ticket.id}/prepare`));
      setMessage("Diagnostics complete. The exact change is now waiting for approval.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Preparation failed.");
    } finally {
      setAction("idle");
    }
  }

  async function decide(decision: "approve" | "reject") {
    if (!workflow?.approval_id) return;
    setAction(decision === "approve" ? "approving" : "rejecting");
    setMessage(undefined);
    try {
      let decisionError: unknown;
      try {
        await sendJson(`/api/approvals/${workflow.approval_id}/${decision}`, {
          bearer: token,
        });
      } catch (error) {
        decisionError = error;
      }
      let completed: WorkflowRun;
      try {
        completed = await sendJson<WorkflowRun>(
          `/api/workflows/stale-dns/${ticket.id}/complete`,
        );
      } catch (completionError) {
        throw decisionError ?? completionError;
      }
      setWorkflow(completed);
      if (decision === "approve") {
        setMessage(completed.verification?.success ? "Approved change executed and verified with fresh evidence." : completed.escalation_reason ?? completed.verification?.recommendation ?? "Workflow completed without a verified resolution.");
      } else {
        setMessage(
          completed.escalation_reason
            ? `Change rejected. ${completed.escalation_reason}`
            : "Change rejected. No remediation was executed.",
        );
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Decision failed.");
    } finally {
      setToken("");
      setAcknowledged(false);
      setAction("idle");
    }
  }

  return (
    <div className="page incident-page">
      <section className="page-heading compact">
        <div><p className="eyebrow">TKT–0001 / active incident</p><h1>{ticket.title}</h1><p className="lede">{ticket.description}</p></div>
        <DataSourceBadge source={source} />
      </section>
      {apiConnected && !workflow && <Notice>The API is connected, but this workflow has not been prepared. The case narrative below is a read-only fixture preview.</Notice>}
      <div className="incident-layout">
        <div className="incident-column">
          <section className="panel diagnosis-block">
            <div className="panel-title"><div><p className="eyebrow">diagnosis / deterministic</p><h2>{workflow?.diagnosis?.root_cause ?? (workflow ? "No diagnosis produced" : "Stale DNS record")}</h2></div>{workflow?.diagnosis && <span className="confidence-chip">{Math.round(workflow.diagnosis.confidence * 100)}% confidence</span>}</div>
            <p>{workflow?.diagnosis ? "This conclusion is grounded in the live workflow evidence shown below." : workflow?.escalation_reason ?? "Fixture preview: asset inventory and name resolution disagree in the seeded stale-DNS case."}</p>
            <dl className="facts"><div><dt>Fault family</dt><dd>stale_dns_record</dd></div><div><dt>Affected name</dt><dd className="mono">sql.internal</dd></div><div><dt>Alternative considered</dt><dd>DNS service unreachable — disproved by successful query</dd></div></dl>
          </section>
          <section className="panel">
            <div className="panel-title"><div><p className="eyebrow">evidence chain</p><h2>Why OpsPilot concluded this</h2></div><span className="count">{displayedEvidence.length} records</span></div>
            <ol className="timeline">
              {displayedEvidence.map((item) => <li key={item.id}><div className={`event-mark ${item.kind}`} aria-hidden="true" /><div className="event-time mono">{item.time}<small>{item.id}</small></div><div className="event-body"><span className="event-kind">{item.kind}</span><h3>{item.title}</h3><p>{item.detail}</p>{item.citation && <a className="citation mono" href="#runbook-source">{item.citation}</a>}{item.digest && <small className="digest mono">{item.digest}</small>}</div></li>)}
            </ol>
          </section>
          {(!workflow || liveRunbook) && <section className="panel source-card" id="runbook-source">
            <p className="eyebrow">retrieved source / untrusted content</p>
            <h2>Stale DNS record response</h2>
            <p>{liveRunbook?.excerpt ?? "Confirm the expected address from an authoritative asset source, capture the current resolution, and require approval before changing the exact record payload."}</p>
            <div className="source-meta mono"><span>{liveRunbook?.citation ?? "runbook://RB-DNS-001/chk-b5e823b5be63023ae22d#L11-L16"}</span><span>digest · {liveRunbook?.digest ?? "91d206218f2348789f4c6aace213825d24d7e584744707d07d6b4aebee81b9c3"}</span></div>
          </section>}
        </div>
        <aside className="approval-card">
          <div className="approval-header"><span className="lock" aria-hidden="true">!</span><div><p className="eyebrow">{awaitingApproval || !workflow ? "human approval boundary" : "workflow outcome"}</p><h2>{approvalHeading}</h2></div></div>
          {awaitingApproval || !workflow ? <Notice tone="warning">No state change has occurred. Approval applies only to the exact tool, payload, and simulator revision below.</Notice> : <Notice tone={workflow.status === "resolved" ? "good" : "warning"}>{workflow.status === "resolved" ? "The approved change was verified using fresh evidence." : workflow.escalation_reason ?? "The workflow stopped without executing a change."}</Notice>}
          <dl className="approval-payload mono"><div><dt>tool</dt><dd>update_dns_record</dd></div><div><dt>hostname</dt><dd>sql.internal</dd></div><div><dt>new address</dt><dd>10.20.0.10</dd></div><div><dt>approval</dt><dd>{workflow?.approval_id ?? "fixture only"}</dd></div><div><dt>simulator revision</dt><dd>{source === "live" ? "bound server-side" : "2"}</dd></div><div><dt>risk</dt><dd>{workflow?.remediation_plan?.risk_level ?? "high"}</dd></div></dl>
          {apiConnected && !workflow && <button type="button" className="secondary-action" onClick={prepare} disabled={action !== "idle"}>{action === "preparing" ? "Running diagnostics…" : "Prepare read-only diagnostics"}</button>}
          {awaitingApproval && <>
            <label className="field-label" htmlFor="approver-token">Approver bearer token</label>
            <input id="approver-token" type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" spellCheck={false} placeholder="Enter deliberately to unlock controls" />
            <p className="field-help">Held in memory for this view only. Never stored or prefilled.</p>
            <label className="check-row"><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} /><span>I reviewed the evidence and exact request.</span></label>
            <div className="decision-buttons"><button type="button" className="reject" disabled={!armed} onClick={() => decide("reject")}>{action === "rejecting" ? "Rejecting…" : "Reject request"}</button><button type="button" className="approve" disabled={!armed} onClick={() => decide("approve")}>{action === "approving" ? "Executing…" : "Approve & complete"}</button></div>
          </>}
          {!armed && <p className="disabled-note" role="status">{!apiConnected ? "Fixture mode — mutations are never simulated." : !workflow?.approval_id ? "Run diagnostics to obtain a server-issued approval." : awaitingApproval ? "Controls locked — enter valid credentials and acknowledge the review." : `Workflow is ${workflow.status.replaceAll("_", " ")}; no approval control is active.`}</p>}
          {message && <p className="demo-note" role="status">{message}</p>}
        </aside>
      </div>
    </div>
  );
}
