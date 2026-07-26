"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ACTIVE_TICKET_ID,
  fixtureState,
  fixtureTicket,
  readJson,
  type SimulatorState,
  type Ticket,
  type WorkflowRun,
} from "@/lib/opspilot";
import { DataSourceBadge, LoadingLine, Notice } from "./Status";

export function Dashboard() {
  const [ticket, setTicket] = useState(fixtureTicket);
  const [state, setState] = useState(fixtureState);
  const [workflow, setWorkflow] = useState<WorkflowRun | null>(null);
  const [apiConnected, setApiConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      readJson<Ticket[]>("/api/tickets", [fixtureTicket], controller.signal),
      readJson<SimulatorState>(
        "/api/simulator/state",
        fixtureState,
        controller.signal,
      ),
    ])
      .then(async ([tickets, simulator]) => {
        setTicket(tickets.data[0] ?? fixtureTicket);
        setState(simulator.data);
        const connected =
          tickets.source === "live" && simulator.source === "live";
        setApiConnected(connected);
        setError(tickets.error ?? simulator.error);
        if (connected) {
          const response = await fetch(
            `/api/workflows/stale-dns/${ACTIVE_TICKET_ID}`,
            { signal: controller.signal, cache: "no-store" },
          );
          if (response.ok) {
            setWorkflow((await response.json()) as WorkflowRun);
          }
        }
        setLoading(false);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  const source = workflow ? "live" : "fixture";
  const workflowStatus = workflow?.status;
  const caseTitle =
    workflow?.diagnosis?.root_cause ??
    workflow?.escalation_reason ??
    (workflow ? "Investigation in progress" : "Stale DNS record");
  const heading =
    workflowStatus === "resolved"
      ? "The incident is independently verified."
      : workflowStatus === "escalated"
        ? "The incident requires human escalation."
        : workflow
          ? "The deterministic workflow is in progress."
          : "One incident needs a human decision.";
  const lede = workflow
    ? `Current server workflow status: ${workflow.status.replaceAll("_", " ")}.`
    : "Fixture preview: evidence is assembled and the proposed DNS change is paused at the approval boundary.";
  const approvalWaiting = workflowStatus === "awaiting_approval";
  const resolved = workflowStatus === "resolved";

  return (
    <div className="page dashboard">
      <section className="page-heading">
        <div>
          <p className="eyebrow">Operations / active shift</p>
          <h1>{heading}</h1>
          <p className="lede">{lede}</p>
        </div>
        <div className="heading-status">
          {loading ? (
            <LoadingLine />
          ) : (
            <DataSourceBadge source={source} />
          )}
        </div>
      </section>
      {error && (
        <Notice>
          API unavailable — using a deterministic local scenario.{" "}
          <span className="mono">{error}</span>
        </Notice>
      )}
      {apiConnected && !workflow && (
        <Notice>
          The API is connected, but no workflow has been prepared. Operational
          conclusions below remain a read-only fixture preview.
        </Notice>
      )}

      <section className="incident-hero" aria-labelledby="active-incident-title">
        <div className="incident-main">
          <div className="incident-kicker">
            <span className="severity">HIGH</span>
            <span>TKT–0001</span>
            <span>{workflow ? "server workflow" : "deterministic fixture"}</span>
          </div>
          <h2 id="active-incident-title">{ticket.title}</h2>
          <p>{ticket.description}</p>
          <div className="route-strip" aria-label="Investigation progress">
            <span className="done">Triage</span>
            <span className="done">Investigate</span>
            <span className="done">Diagnose</span>
            <span
              className={
                approvalWaiting || !workflow ? "current" : resolved ? "done" : ""
              }
            >
              Approval
            </span>
            <span
              className={
                resolved
                  ? "done"
                  : workflowStatus === "verifying"
                    ? "current"
                    : ""
              }
            >
              Verify
            </span>
          </div>
          <Link className="primary-action" href={`/incidents/${ticket.id}`}>
            Review incident record <span aria-hidden="true">→</span>
          </Link>
        </div>
        <aside className="diagnosis-card">
          <p className="eyebrow">
            {workflow ? "server conclusion" : "fixture diagnosis"}
          </p>
          <h3>{caseTitle}</h3>
          <div className="confidence">
            <strong>
              {workflow?.diagnosis
                ? `${Math.round(workflow.diagnosis.confidence * 100)}%`
                : "CASE"}
            </strong>
            <span>
              {workflow?.diagnosis
                ? "deterministic confidence"
                : "read-only preview"}
            </span>
          </div>
          {workflow ? (
            <dl>
              <div>
                <dt>Status</dt>
                <dd>{workflow.status.replaceAll("_", " ")}</dd>
              </div>
              <div>
                <dt>Evidence</dt>
                <dd>{workflow.evidence.length} records</dd>
              </div>
              <div>
                <dt>Next action</dt>
                <dd>
                  {approvalWaiting
                    ? "human decision"
                    : resolved
                      ? "none"
                      : "operator review"}
                </dd>
              </div>
            </dl>
          ) : (
            <dl>
              <div>
                <dt>Observed</dt>
                <dd>10.20.0.110</dd>
              </div>
              <div>
                <dt>Expected</dt>
                <dd>10.20.0.10</dd>
              </div>
              <div>
                <dt>Target</dt>
                <dd>sql.internal</dd>
              </div>
            </dl>
          )}
        </aside>
      </section>

      <section className="metric-row" aria-label="Simulator overview">
        <article>
          <span className="eyebrow">Active faults</span>
          <strong>{state.active_fault ? "01" : "00"}</strong>
          <p>{state.active_fault?.replaceAll("_", " ") ?? "Healthy baseline"}</p>
        </article>
        <article>
          <span className="eyebrow">State revision</span>
          <strong>{String(state.state_revision).padStart(2, "0")}</strong>
          <p>Approval binds to rev {state.state_revision}</p>
        </article>
        <article>
          <span className="eyebrow">Simulator events</span>
          <strong>{String(state.event_count).padStart(2, "0")}</strong>
          <p>Observed in current state</p>
        </article>
        <article>
          <span className="eyebrow">Tool boundary</span>
          <strong>{approvalWaiting || !workflow ? "1" : "0"}</strong>
          <p>
            {approvalWaiting
              ? "Change call waiting"
              : workflow
                ? "No pending call"
                : "Fixture approval shown"}
          </p>
        </article>
      </section>

      <section className="lower-grid">
        <article className="panel">
          <div className="panel-title">
            <div>
              <p className="eyebrow">queue</p>
              <h2>Incident focus</h2>
            </div>
            <span className="count">{state.ticket_count} seeded</span>
          </div>
          <Link className="queue-item" href={`/incidents/${ticket.id}`}>
            <span className="queue-index">01</span>
            <span>
              <strong>{ticket.title}</strong>
              <small>
                sql.internal ·{" "}
                {(workflowStatus ?? ticket.status).replaceAll("_", " ")}
              </small>
            </span>
            <span className="arrow" aria-hidden="true">↗</span>
          </Link>
          <div className="empty-state">
            <span aria-hidden="true">✓</span>
            <p>
              This is the only case in the active decision view;{" "}
              {Math.max(0, state.ticket_count - 1)} remain in the scenario
              library.
            </p>
          </div>
        </article>
        <article className="panel safety-panel">
          <p className="eyebrow">change control</p>
          <h2>Automation stops here.</h2>
          <p>
            The copilot can collect evidence and prepare a bounded plan. It
            cannot alter state without an authenticated human decision tied to
            the exact request.
          </p>
          <div className="payload-mini mono">
            update_dns_record
            <br />
            payload · exact request bound
            <br />
            state ·{" "}
            {workflow
              ? `workflow revision ${workflow.revision}`
              : "fixture revision 2"}
          </div>
        </article>
      </section>
    </div>
  );
}
