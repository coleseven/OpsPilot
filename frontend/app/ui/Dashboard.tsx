"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import {
  ApiResponseError,
  faultTicketIds,
  fixtureIncidents,
  fixtureState,
  fixtureTickets,
  getIncidentReport,
  getJson,
  type IncidentReport,
  type SimulatorState,
  type Ticket,
  type WorkflowRun,
} from "@/lib/opspilot";
import {
  DataSourceBadge,
  LoadingLine,
  Notice,
  type DataSource,
} from "./Status";

export function Dashboard() {
  const [tickets, setTickets] = useState<Ticket[]>(fixtureTickets);
  const [state, setState] = useState(fixtureState);
  const [workflows, setWorkflows] = useState<Record<string, WorkflowRun>>({});
  const [reports, setReports] = useState<Record<string, IncidentReport>>({});
  const [apiConnected, setApiConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    Promise.allSettled([
      getJson<Ticket[]>("/api/tickets", controller.signal),
      getJson<SimulatorState>("/api/simulator/state", controller.signal),
    ])
      .then(async ([ticketResult, simulatorResult]) => {
        if (controller.signal.aborted) return;
        const connected =
          ticketResult.status === "fulfilled" ||
          simulatorResult.status === "fulfilled";
        setApiConnected(connected);

        const returnedTickets =
          ticketResult.status === "fulfilled" ? ticketResult.value : [];
        const visibleTickets =
          returnedTickets.length > 0 ? returnedTickets : fixtureTickets;
        setTickets(visibleTickets);
        if (simulatorResult.status === "fulfilled") {
          setState(simulatorResult.value);
        }

        const failures = [ticketResult, simulatorResult]
          .filter(
            (
              result,
            ): result is PromiseRejectedResult =>
              result.status === "rejected",
          )
          .map((result) =>
            result.reason instanceof Error
              ? result.reason.message
              : "API request failed",
          );
        if (failures.length > 0) setError(failures.join("; "));

        if (connected && returnedTickets.length > 0) {
          const workflowResults: Array<WorkflowRun | null> = await Promise.all(
            returnedTickets.map(async (ticket) => {
              try {
                return await getJson<WorkflowRun>(
                  `/api/workflows/${ticket.id}`,
                  controller.signal,
                );
              } catch (workflowError) {
                if (
                  workflowError instanceof ApiResponseError &&
                  workflowError.status === 404
                ) {
                  return null;
                }
                throw workflowError;
              }
            }),
          ).catch((workflowError: unknown) => {
            setError(
              workflowError instanceof Error
                ? workflowError.message
                : "Workflow summary failed",
            );
            return [] as Array<WorkflowRun | null>;
          });
          setWorkflows(
            Object.fromEntries(
              workflowResults
                .filter((run): run is WorkflowRun => run !== null)
                .map((run) => [run.ticket_id, run]),
            ),
          );

          const terminalRuns = workflowResults.filter(
            (run): run is WorkflowRun =>
              run !== null &&
              (run.status === "resolved" ||
                run.status === "escalated" ||
                run.status === "failed"),
          );
          const reportResults = await Promise.allSettled(
            terminalRuns.map((run) =>
              getIncidentReport(run.ticket_id, controller.signal),
            ),
          );
          if (!controller.signal.aborted) {
            setReports(
              Object.fromEntries(
                reportResults
                  .filter(
                    (
                      result,
                    ): result is PromiseFulfilledResult<IncidentReport> =>
                      result.status === "fulfilled",
                  )
                  .map((result) => [result.value.ticket.id, result.value]),
              ),
            );
          }
        }
        setLoading(false);
      })
      .catch(() => setLoading(false));
    return () => controller.abort();
  }, []);

  const activeTicket = useMemo(() => {
    const activeId = state.active_fault
      ? faultTicketIds[state.active_fault]
      : undefined;
    return (
      tickets.find((ticket) => ticket.id === activeId) ??
      tickets[0] ??
      fixtureTickets[0]
    );
  }, [state.active_fault, tickets]);
  const workflow = workflows[activeTicket.id];
  const workflowStatus = workflow?.status;
  const fixture = fixtureIncidents.find(
    (incident) => incident.ticket.id === activeTicket.id,
  );
  const source: DataSource = workflow
    ? "live"
    : apiConnected
      ? "connected"
      : "fixture";
  const caseTitle =
    workflow?.diagnosis?.root_cause ??
    workflow?.escalation_reason ??
    fixture?.diagnosis ??
    "Investigation not prepared";
  const heading =
    workflowStatus === "resolved"
      ? "The active incident is independently verified."
      : workflowStatus === "escalated"
        ? "The active incident requires human escalation."
        : workflow
          ? "The deterministic workflow is in progress."
          : "Five deterministic incidents are ready for review.";
  const lede = workflow
    ? `Current server workflow status: ${workflow.status.replaceAll("_", " ")}.`
    : "Select any supported case to review its read-only preview or prepare live diagnostics.";
  const approvalWaiting = workflowStatus === "awaiting_approval";
  const resolved = workflowStatus === "resolved";
  const statusCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const ticket of tickets) {
      const status = workflows[ticket.id]?.status ?? ticket.status;
      counts.set(status, (counts.get(status) ?? 0) + 1);
    }
    return [...counts.entries()].sort(([left], [right]) =>
      left.localeCompare(right),
    );
  }, [tickets, workflows]);
  const resolvedCount =
    statusCounts.find(([status]) => status === "resolved")?.[1] ?? 0;
  const escalationCount =
    statusCounts.find(([status]) => status === "escalated")?.[1] ?? 0;
  const resolutionRate =
    tickets.length > 0
      ? `${Math.round((resolvedCount / tickets.length) * 100)}%`
      : "Unavailable";
  const resolutionDurations = tickets
    .filter((ticket) => workflows[ticket.id]?.status === "resolved")
    .map((ticket) => {
      const report = reports[ticket.id];
      if (!report || report.workflow_status !== "resolved") return null;
      const startedAt = Date.parse(report.ticket.created_at);
      const completedAt = Date.parse(report.completed_at);
      if (
        !Number.isFinite(startedAt) ||
        !Number.isFinite(completedAt) ||
        completedAt < startedAt
      ) {
        return null;
      }
      return completedAt - startedAt;
    });
  const averageResolutionLatency =
    resolvedCount > 0 &&
    resolutionDurations.length === resolvedCount &&
    resolutionDurations.every((duration) => duration !== null)
      ? formatDuration(
          resolutionDurations.reduce(
            (total, duration) => total + duration,
            0,
          ) / resolvedCount,
        )
      : "Unavailable";
  const latencyDetail =
    resolvedCount === 0
      ? "No resolved ticket timestamps"
      : averageResolutionLatency === "Unavailable"
        ? "Completion timestamps incomplete"
        : `${resolvedCount} resolved ${resolvedCount === 1 ? "ticket" : "tickets"}`;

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
          Some API data could not be loaded. Server errors remain server errors;
          read-only fixtures fill only unavailable display data.{" "}
          <span className="mono">{error}</span>
        </Notice>
      )}
      {apiConnected && !workflow && (
        <Notice>
          The API is connected, but the selected workflow has not been
          prepared. Operational conclusions remain a read-only preview.
        </Notice>
      )}

      <section className="incident-hero" aria-labelledby="active-incident-title">
        <div className="incident-main">
          <div className="incident-kicker">
            <span className="severity">
              {(activeTicket.severity ?? "unknown").toUpperCase()}
            </span>
            <span>{activeTicket.id.slice(-4)}</span>
            <span>
              {workflow ? "server workflow" : "deterministic preview"}
            </span>
          </div>
          <h2 id="active-incident-title">{activeTicket.title}</h2>
          <p>{activeTicket.description}</p>
          <div className="route-strip" aria-label="Investigation progress">
            <span className="done">Triage</span>
            <span className="done">Investigate</span>
            <span className="done">Diagnose</span>
            <span
              className={
                approvalWaiting || !workflow
                  ? "current"
                  : resolved
                    ? "done"
                    : ""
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
          <Link
            className="primary-action"
            href={`/incidents/${activeTicket.id}`}
          >
            Review incident record <span aria-hidden="true">→</span>
          </Link>
        </div>
        <aside className="diagnosis-card">
          <p className="eyebrow">
            {workflow ? "server conclusion" : "preview diagnosis"}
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
                : fixture?.faultFamily.replaceAll("_", " ") ??
                  "read-only preview"}
            </span>
          </div>
          <dl>
            <div>
              <dt>Status</dt>
              <dd>
                {(workflowStatus ?? activeTicket.status).replaceAll("_", " ")}
              </dd>
            </div>
            <div>
              <dt>Evidence</dt>
              <dd>{workflow?.evidence.length ?? "not collected"}</dd>
            </div>
            <div>
              <dt>Next action</dt>
              <dd>
                {approvalWaiting
                  ? "human decision"
                  : resolved
                    ? "none"
                    : "review incident"}
              </dd>
            </div>
          </dl>
        </aside>
      </section>

      <section className="metric-row" aria-label="Incident portfolio metrics">
        <article>
          <span className="eyebrow">Tickets by status</span>
          <strong>{String(tickets.length).padStart(2, "0")}</strong>
          <p className="metric-breakdown">
            {statusCounts.map(([status, count]) => (
              <span key={status}>
                {status.replaceAll("_", " ")} {count}
              </span>
            ))}
          </p>
        </article>
        <article>
          <span className="eyebrow">Resolution rate</span>
          <strong>{resolutionRate}</strong>
          <p>
            {tickets.length > 0
              ? `${resolvedCount} of ${tickets.length} visible tickets`
              : "No visible tickets"}
          </p>
        </article>
        <article>
          <span className="eyebrow">Average resolution latency</span>
          <strong>{averageResolutionLatency}</strong>
          <p>{latencyDetail}</p>
        </article>
        <article>
          <span className="eyebrow">Escalations</span>
          <strong>{String(escalationCount).padStart(2, "0")}</strong>
          <p>Exact escalated workflow statuses</p>
        </article>
      </section>

      <section className="lower-grid">
        <article className="panel">
          <div className="panel-title">
            <div>
              <p className="eyebrow">queue</p>
              <h2>Five supported incidents</h2>
            </div>
            <span className="count">{tickets.length} visible</span>
          </div>
          <div className="queue-list">
            {tickets.map((ticket, index) => {
              const run = workflows[ticket.id];
              const incident = fixtureIncidents.find(
                (candidate) => candidate.ticket.id === ticket.id,
              );
              return (
                <Link
                  className="queue-item"
                  href={`/incidents/${ticket.id}`}
                  key={ticket.id}
                >
                  <span className="queue-index">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span>
                    <strong>{ticket.title}</strong>
                    <small>
                      {incident?.faultFamily.replaceAll("_", " ") ??
                        ticket.category ??
                        "unsupported"}{" "}
                      · {(run?.status ?? ticket.status).replaceAll("_", " ")}
                    </small>
                  </span>
                  <span className="arrow" aria-hidden="true">↗</span>
                </Link>
              );
            })}
          </div>
        </article>
        <article className="panel safety-panel">
          <p className="eyebrow">change control</p>
          <h2>Automation stops here.</h2>
          <p>
            Every case can collect evidence and prepare a bounded plan. No
            fixture can simulate a write, and live approval controls require
            the exact server-issued tool and payload.
          </p>
          <div className="payload-mini mono">
            five fault families
            <br />
            payload · exact request bound
            <br />
            verification · fresh evidence required
          </div>
        </article>
      </section>
    </div>
  );
}

function formatDuration(durationMs: number): string {
  const totalMinutes = Math.round(durationMs / 60_000);
  if (totalMinutes < 60) return `${totalMinutes}m`;
  const totalHours = Math.round((totalMinutes / 60) * 10) / 10;
  if (totalHours < 24) return `${totalHours}h`;
  return `${Math.round((totalHours / 24) * 10) / 10}d`;
}
