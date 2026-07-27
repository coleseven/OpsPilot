"use client";

import { useEffect, useMemo, useState } from "react";
import {
  ApiResponseError,
  fixtureEvidence,
  fixtureIncidents,
  getJson,
  type WorkflowAudit,
} from "@/lib/opspilot";
import { DataSourceBadge, Notice, type DataSource } from "./Status";

type DisplayEvent = {
  id: string;
  time: string;
  actor: string;
  title: string;
  detail: string;
  outcome: string;
};

function fixtureEvents(ticketId: string): DisplayEvent[] {
  const incident = fixtureIncidents.find(
    (candidate) => candidate.ticket.id === ticketId,
  );
  return incident
    ? fixtureEvidence(incident).map((item) => ({
        id: item.id,
        time: item.time,
        actor:
          item.kind === "decision"
            ? "workflow"
            : item.kind === "retrieval"
              ? "runbook-index"
              : "investigator",
        title: item.title,
        detail: item.detail,
        outcome: "preview",
      }))
    : [];
}

function fromAudit(audit: WorkflowAudit): DisplayEvent[] {
  const observations = audit.evidence.map((item) => ({
    id: item.id,
    time: new Date(item.observed_at).toLocaleTimeString([], {
      hour12: false,
    }),
    actor: item.source_tool,
    title: item.summary,
    detail: `Evidence captured at simulator revision ${item.simulator_revision}.`,
    outcome: "recorded",
  }));
  const calls = audit.tool_calls.map((item) => ({
    id: item.id,
    time: new Date(item.created_at).toLocaleTimeString([], {
      hour12: false,
    }),
    actor: item.actor_id,
    title: item.tool_name,
    detail: item.state_changing
      ? "State-changing tool request."
      : "Read-only diagnostic tool call.",
    outcome: item.outcome,
  }));
  const transitions = audit.transitions.map((item) => ({
    id: `transition-${item.revision}`,
    time: new Date(item.timestamp).toLocaleTimeString([], {
      hour12: false,
    }),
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
  const [ticketId, setTicketId] = useState(
    fixtureIncidents[0].ticket.id,
  );
  const fallbackEvents = useMemo(() => fixtureEvents(ticketId), [ticketId]);
  const [loaded, setLoaded] = useState<{
    ticketId: string;
    events: DisplayEvent[];
    source: DataSource;
    workflowRevision: number;
    message?: string;
  }>();
  const incident = fixtureIncidents.find(
    (candidate) => candidate.ticket.id === ticketId,
  );
  const current =
    loaded?.ticketId === ticketId
      ? loaded
      : {
          ticketId,
          events: fallbackEvents,
          source: "fixture" as const,
          workflowRevision: 0,
        };
  const { events, source, workflowRevision, message } = current;

  useEffect(() => {
    const controller = new AbortController();
    getJson<WorkflowAudit>(
      `/api/workflows/${ticketId}/audit`,
      controller.signal,
    )
      .then((audit) => {
        setLoaded({
          ticketId,
          events: fromAudit(audit),
          workflowRevision: audit.transitions.at(-1)?.revision ?? 0,
          source: "live",
        });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiResponseError) {
          setLoaded({
            ticketId,
            events: [],
            workflowRevision: 0,
            source: "connected",
            message:
              error.status === 404
                ? "The API is connected, but this workflow has no audit record yet."
                : `The API returned ${error.status}: ${error.message}`,
          });
        } else {
          setLoaded({
            ticketId,
            events: fallbackEvents,
            workflowRevision: 0,
            source: "fixture",
            message:
              "API unavailable. Preview records are display-only and contain no simulated mutation.",
          });
        }
      });
    return () => controller.abort();
  }, [fallbackEvents, ticketId]);

  return (
    <div className="page">
      <section className="page-heading compact">
        <div>
          <p className="eyebrow">accountability ledger</p>
          <h1>Audit trail</h1>
          <p className="lede">
            Ticket-aware evidence, transitions, and tool calls for all five
            deterministic workflows.
          </p>
        </div>
        <div>
          <span className="integrity-badge">✓ sequence ordered</span>{" "}
          <DataSourceBadge source={source} />
        </div>
      </section>
      <section className="panel audit-selector">
        <label className="field-label" htmlFor="audit-ticket">
          Deterministic incident
        </label>
        <select
          id="audit-ticket"
          value={ticketId}
          onChange={(event) => setTicketId(event.target.value)}
        >
          {fixtureIncidents.map((candidate) => (
            <option
              value={candidate.ticket.id}
              key={candidate.ticket.id}
            >
              {candidate.name} — {candidate.ticket.title}
            </option>
          ))}
        </select>
      </section>
      {message && <Notice>{message}</Notice>}
      <section className="audit-summary">
        <div>
          <span className="eyebrow">incident</span>
          <strong>{incident?.ticket.id.slice(-4) ?? "unknown"}</strong>
        </div>
        <div>
          <span className="eyebrow">fault family</span>
          <strong>
            {incident?.faultFamily.replaceAll("_", " ") ?? "unsupported"}
          </strong>
        </div>
        <div>
          <span className="eyebrow">records</span>
          <strong>{String(events.length).padStart(2, "0")}</strong>
        </div>
        <div>
          <span className="eyebrow">workflow revision</span>
          <strong>{String(workflowRevision).padStart(2, "0")}</strong>
        </div>
      </section>
      <section className="panel audit-panel">
        <div className="panel-title">
          <div>
            <p className="eyebrow">event stream</p>
            <h2>Immutable sequence</h2>
          </div>
          <span className="count">oldest first</span>
        </div>
        {events.length === 0 ? (
          <div className="empty-state">
            <p>No audit records exist for this workflow.</p>
          </div>
        ) : (
          <div
            className="audit-table"
            role="table"
            aria-label="Audit events"
          >
            <div className="audit-row audit-head" role="row">
              <span role="columnheader">Time / ID</span>
              <span role="columnheader">Actor</span>
              <span role="columnheader">Event</span>
              <span role="columnheader">Outcome</span>
            </div>
            {events.map((item) => (
              <div
                className="audit-row"
                role="row"
                key={`${item.id}-${item.title}`}
              >
                <span role="cell" className="mono">
                  {item.time}
                  <small>{item.id}</small>
                </span>
                <span role="cell">{item.actor}</span>
                <span role="cell">
                  <strong>{item.title}</strong>
                  <small>{item.detail}</small>
                </span>
                <span role="cell">
                  <span
                    className={`outcome ${
                      item.outcome.includes("block") ? "blocked" : "recorded"
                    }`}
                  >
                    {item.outcome}
                  </span>
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
      <p className="audit-footnote mono">
        {source === "live"
          ? "Live API records"
          : source === "connected"
            ? "Live API · no prepared audit"
            : "Display fixture · structurally faithful · no mutation claim"}
      </p>
    </div>
  );
}
