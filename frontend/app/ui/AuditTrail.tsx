"use client";

import { useEffect, useState } from "react";
import { ACTIVE_TICKET_ID, evidence, readJson, type WorkflowAudit } from "@/lib/opspilot";
import { DataSourceBadge } from "./Status";

type DisplayEvent = { id: string; time: string; actor: string; title: string; detail: string; outcome: string };

const fixtureEvents: DisplayEvent[] = evidence.map((item) => ({
  id: item.id,
  time: item.time,
  actor:
    item.kind === "decision"
      ? "workflow"
      : item.kind === "tool"
        ? "tool-gateway"
        : "investigator",
  title: item.title,
  detail: item.detail,
  outcome: "recorded",
}));

function fromAudit(audit: WorkflowAudit): DisplayEvent[] {
  const observations = audit.evidence.map((item) => ({
    id: item.id,
    time: new Date(item.observed_at).toLocaleTimeString([], { hour12: false }),
    actor: item.source_tool,
    title: item.summary,
    detail: `Evidence captured at simulator revision ${item.simulator_revision}.`,
    outcome: "recorded",
  }));
  const calls = audit.tool_calls.map((item) => ({
    id: item.id,
    time: new Date(item.created_at).toLocaleTimeString([], { hour12: false }),
    actor: item.actor_id,
    title: item.tool_name,
    detail: item.state_changing ? "State-changing tool request." : "Read-only diagnostic tool call.",
    outcome: item.outcome,
  }));
  const transitions = audit.transitions.map((item) => ({
    id: `transition-${item.revision}`,
    time: new Date(item.timestamp).toLocaleTimeString([], { hour12: false }),
    actor: item.actor_id,
    title: `${item.old_status} → ${item.new_status}`,
    detail: item.reason,
    outcome: "accepted",
  }));
  return [...observations, ...transitions, ...calls].sort((left, right) =>
    left.time.localeCompare(right.time),
  );
}

export function AuditTrail() {
  const [events, setEvents] = useState(fixtureEvents);
  const [source, setSource] = useState<"live" | "fixture">("fixture");
  const [workflowRevision, setWorkflowRevision] = useState(4);

  useEffect(() => {
    const controller = new AbortController();
    readJson<WorkflowAudit>(`/api/workflows/stale-dns/${ACTIVE_TICKET_ID}/audit`, { ticket_id: ACTIVE_TICKET_ID, evidence: [], transitions: [], tool_calls: [] }, controller.signal)
      .then((result) => {
        const liveEvents = fromAudit(result.data);
        if (result.source === "live") {
          setEvents(liveEvents);
          setWorkflowRevision(result.data.transitions.at(-1)?.revision ?? 0);
        }
        setSource(result.source);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  return (
    <div className="page">
      <section className="page-heading compact"><div><p className="eyebrow">accountability ledger</p><h1>Audit trail</h1><p className="lede">Append-only session evidence showing what was observed, inferred, proposed, and accepted or denied.</p></div><div><span className="integrity-badge">✓ sequence ordered</span> <DataSourceBadge source={source} /></div></section>
      <section className="audit-summary"><div><span className="eyebrow">incident</span><strong>TKT–0001</strong></div><div><span className="eyebrow">records</span><strong>{String(events.length).padStart(2, "0")}</strong></div><div><span className="eyebrow">workflow revision</span><strong>{String(workflowRevision).padStart(2, "0")}</strong></div><div><span className="eyebrow">last outcome</span><strong>{events.at(-1)?.outcome ?? "empty"}</strong></div></section>
      <section className="panel audit-panel">
        <div className="panel-title"><div><p className="eyebrow">event stream</p><h2>Immutable sequence</h2></div><span className="count">oldest first</span></div>
        {events.length === 0 ? <div className="empty-state"><p>No audit records exist for this workflow.</p></div> : <div className="audit-table" role="table" aria-label="Audit events">
          <div className="audit-row audit-head" role="row"><span role="columnheader">Time / ID</span><span role="columnheader">Actor</span><span role="columnheader">Event</span><span role="columnheader">Outcome</span></div>
          {events.map((item) => <div className="audit-row" role="row" key={`${item.id}-${item.title}`}><span role="cell" className="mono">{item.time}<small>{item.id}</small></span><span role="cell">{item.actor}</span><span role="cell"><strong>{item.title}</strong><small>{item.detail}</small></span><span role="cell"><span className={`outcome ${item.outcome.includes("block") ? "blocked" : "recorded"}`}>{item.outcome}</span></span></div>)}
        </div>}
      </section>
      <p className="audit-footnote mono">{source === "live" ? "Live API records" : "Display fixture · structurally faithful · no benchmark claim"}</p>
    </div>
  );
}
