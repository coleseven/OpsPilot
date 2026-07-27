"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiResponseError,
  fixtureEvidence,
  fixtureIncidentForTicket,
  getIncidentReport,
  getJson,
  isTerminalWorkflowStatus,
  sendJson,
  type Evidence,
  type IncidentReport,
  type Ticket,
  type WorkflowApprovalRequest,
  type WorkflowRun,
} from "@/lib/opspilot";
import { DataSourceBadge, Notice, type DataSource } from "./Status";
import { IncidentReportPanel } from "./IncidentReportPanel";

type Action =
  | "idle"
  | "preparing"
  | "approving"
  | "rejecting";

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

function displayEvidence(workflow: WorkflowRun | null, fallback: Evidence[]) {
  if (!workflow) return fallback;
  return workflow.evidence.map((record) => {
    const metadata = retrievalMetadata(record);
    return {
      id: record.id,
      time: new Date(record.observed_at).toLocaleTimeString([], {
        hour12: false,
      }),
      kind:
        record.source_tool === "search_runbooks"
          ? ("retrieval" as const)
          : ("observation" as const),
      title: record.summary,
      detail: `Collected by ${record.source_tool} at simulator revision ${record.simulator_revision}.`,
      ...metadata,
    };
  });
}

function approvalPayload(
  request: WorkflowApprovalRequest | null | undefined,
): Record<string, unknown> | null {
  const payload = request?.request_payload ?? request?.payload;
  return payload && Object.keys(payload).length > 0 ? payload : null;
}

function formatPayloadValue(value: unknown): string {
  if (typeof value === "string" || typeof value === "number") {
    return String(value);
  }
  if (typeof value === "boolean" || value === null) {
    return JSON.stringify(value);
  }
  return JSON.stringify(value, null, 2);
}

function unknownTicket(ticketId: string): Ticket {
  return {
    id: ticketId,
    title: "Incident not found",
    description:
      "No deterministic fixture is registered for this ticket identifier.",
    requester: "Unknown",
    status: "unknown",
    severity: null,
    category: null,
    created_at: "2026-07-26T12:00:00Z",
  };
}

export function IncidentDetail({ ticketId }: { ticketId: string }) {
  const fixture = useMemo(
    () => fixtureIncidentForTicket(ticketId),
    [ticketId],
  );
  const fallbackEvidence = useMemo(
    () => (fixture ? fixtureEvidence(fixture) : []),
    [fixture],
  );
  const [ticket, setTicket] = useState<Ticket>(
    fixture?.ticket ?? unknownTicket(ticketId),
  );
  const [apiConnected, setApiConnected] = useState(false);
  const [liveTicket, setLiveTicket] = useState(false);
  const [workflow, setWorkflow] = useState<WorkflowRun | null>(null);
  const [report, setReport] = useState<IncidentReport | null>(null);
  const [reportState, setReportState] = useState<
    "idle" | "loading" | "ready" | "unavailable"
  >("idle");
  const [reportMessage, setReportMessage] = useState<string>();
  const [token, setToken] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const [action, setAction] = useState<Action>("idle");
  const [message, setMessage] = useState<string>();

  const loadReport = useCallback(
    async (run: WorkflowRun, signal?: AbortSignal) => {
      setReport(null);
      setReportMessage(undefined);
      if (!isTerminalWorkflowStatus(run.status)) {
        setReportState("idle");
        return;
      }
      setReportState("loading");
      try {
        const finalReport = await getIncidentReport(run.ticket_id, signal);
        setReport(finalReport);
        setReportState("ready");
      } catch (error) {
        if (signal?.aborted) return;
        setReportState("unavailable");
        setReportMessage(
          error instanceof ApiResponseError
            ? `Final report unavailable (${error.status}): ${error.message}`
            : "The terminal workflow is available, but its validated final report could not be loaded.",
        );
      }
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    getJson<Ticket>(`/api/tickets/${ticketId}`, controller.signal)
      .then(async (result) => {
        setTicket(result);
        setApiConnected(true);
        setLiveTicket(true);
        try {
          const run = await getJson<WorkflowRun>(
            `/api/workflows/${ticketId}`,
            controller.signal,
          );
          setWorkflow(run);
          await loadReport(run, controller.signal);
        } catch (error) {
          if (error instanceof ApiResponseError && error.status === 404) {
            return;
          }
          throw error;
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiResponseError) {
          setApiConnected(true);
          setMessage(
            `API connected, but the incident could not be loaded: ${error.message}`,
          );
        } else {
          setMessage(
            "API unavailable. This is a read-only deterministic fixture; no workflow action is enabled.",
          );
        }
      });
    return () => controller.abort();
  }, [loadReport, ticketId]);

  const source: DataSource = workflow
    ? "live"
    : apiConnected
      ? "connected"
      : "fixture";
  const displayedEvidence = displayEvidence(workflow, fallbackEvidence);
  const liveRunbook = workflow?.evidence
    .map(retrievalMetadata)
    .find((item) => item.citation);
  const awaitingApproval = workflow?.status === "awaiting_approval";
  const request = workflow?.approval_request;
  const exactPayload = approvalPayload(request);
  const exactProposalAvailable =
    Boolean(request?.tool_name) && exactPayload !== null;
  const armed =
    apiConnected &&
    awaitingApproval &&
    Boolean(workflow?.approval_id) &&
    exactProposalAvailable &&
    token.trim().length >= 16 &&
    acknowledged &&
    action === "idle";
  const approvalHeading =
    workflow?.status === "resolved"
      ? "Verification complete"
      : workflow?.status === "escalated"
        ? "Escalation required"
        : workflow?.remediation_plan?.action ?? "Bounded remediation";
  const faultFamily =
    workflow?.fault_family ?? fixture?.faultFamily ?? "unsupported";
  const diagnosis =
    workflow?.diagnosis?.root_cause ??
    (workflow ? "No diagnosis produced" : fixture?.diagnosis ?? "Unknown");
  const narrative = workflow?.diagnosis
    ? "This conclusion is grounded in the live workflow evidence shown below."
    : workflow?.escalation_reason ??
      fixture?.narrative ??
      "No deterministic fixture exists for this identifier.";

  async function prepare() {
    if (!liveTicket) return;
    setAction("preparing");
    setMessage(undefined);
    try {
      const prepared = await sendJson<WorkflowRun>(
        `/api/workflows/${ticket.id}/prepare`,
      );
      setWorkflow(prepared);
      await loadReport(prepared);
      setMessage(
        prepared.status === "awaiting_approval"
          ? "Diagnostics complete. Review the exact server-issued request before deciding."
          : prepared.escalation_reason ??
              `Workflow stopped in ${prepared.status.replaceAll("_", " ")}.`,
      );
    } catch (error) {
      setMessage(
        error instanceof ApiResponseError
          ? `API rejected preparation (${error.status}): ${error.message}`
          : error instanceof Error
            ? error.message
            : "Preparation failed.",
      );
    } finally {
      setAction("idle");
    }
  }

  async function decide(decision: "approve" | "reject") {
    if (!workflow?.approval_id || !exactProposalAvailable) return;
    setAction(decision === "approve" ? "approving" : "rejecting");
    setMessage(undefined);
    try {
      try {
        await sendJson(
          `/api/approvals/${workflow.approval_id}/${decision}`,
          { bearer: token },
        );
      } catch (error) {
        setMessage(
          error instanceof Error
            ? `${decision === "approve" ? "Approval" : "Rejection"} failed: ${error.message}. Completion was not attempted after a failed decision.`
            : "Decision failed. Completion was not attempted.",
        );
        return;
      }

      try {
        const completed = await sendJson<WorkflowRun>(
          `/api/workflows/${ticket.id}/complete`,
        );
        setWorkflow(completed);
        await loadReport(completed);
        setMessage(
          completed.verification?.success
            ? "The approved change executed and fresh evidence verified the outcome."
            : completed.escalation_reason ??
                completed.verification?.recommendation ??
                `Workflow completed in ${completed.status.replaceAll("_", " ")}.`,
        );
      } catch (error) {
        setMessage(
          error instanceof Error
            ? `The human decision was recorded, but workflow completion failed: ${error.message}`
            : "The human decision was recorded, but workflow completion failed.",
        );
      }
    } finally {
      setToken("");
      setAcknowledged(false);
      setAction("idle");
    }
  }

  return (
    <div className="page incident-page">
      <section className="page-heading compact">
        <div>
          <p className="eyebrow">
            {ticket.id.slice(-4)} / deterministic incident
          </p>
          <h1>{ticket.title}</h1>
          <p className="lede">{ticket.description}</p>
        </div>
        <DataSourceBadge source={source} />
      </section>
      {apiConnected && !workflow && (
        <Notice>
          The API is connected, but this workflow has not been prepared. Any
          narrative shown below remains a read-only preview.
        </Notice>
      )}
      {message && !workflow && <Notice>{message}</Notice>}
      <div className="incident-layout">
        <div className="incident-column">
          <section className="panel diagnosis-block">
            <div className="panel-title">
              <div>
                <p className="eyebrow">diagnosis / deterministic</p>
                <h2>{diagnosis}</h2>
              </div>
              {workflow?.diagnosis && (
                <span className="confidence-chip">
                  {Math.round(workflow.diagnosis.confidence * 100)}% confidence
                </span>
              )}
            </div>
            <p>{narrative}</p>
            <dl className="facts">
              <div>
                <dt>Fault family</dt>
                <dd>{faultFamily}</dd>
              </div>
              <div>
                <dt>Ticket category</dt>
                <dd>{ticket.category ?? "not classified"}</dd>
              </div>
              <div>
                <dt>Alternative considered</dt>
                <dd>
                  {workflow?.diagnosis?.alternatives_considered?.join(", ") ??
                    fixture?.alternative ??
                    "No fixture alternative"}
                </dd>
              </div>
            </dl>
          </section>
          <section className="panel">
            <div className="panel-title">
              <div>
                <p className="eyebrow">evidence chain</p>
                <h2>Why OpsPilot concluded this</h2>
              </div>
              <span className="count">{displayedEvidence.length} records</span>
            </div>
            {displayedEvidence.length === 0 ? (
              <div className="empty-state">
                No evidence exists for this incident.
              </div>
            ) : (
              <ol className="timeline">
                {displayedEvidence.map((item) => (
                  <li key={item.id}>
                    <div
                      className={`event-mark ${item.kind}`}
                      aria-hidden="true"
                    />
                    <div className="event-time mono">
                      {item.time}
                      <small>{item.id}</small>
                    </div>
                    <div className="event-body">
                      <span className="event-kind">{item.kind}</span>
                      <h3>{item.title}</h3>
                      <p>{item.detail}</p>
                      {item.citation && (
                        <a className="citation mono" href="#runbook-source">
                          {item.citation}
                        </a>
                      )}
                      {item.digest && (
                        <small className="digest mono">{item.digest}</small>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
          {(liveRunbook || fixture) && (
            <section className="panel source-card" id="runbook-source">
              <p className="eyebrow">
                retrieved source / untrusted content
              </p>
              <h2>{fixture?.runbookTitle ?? "Retrieved runbook"}</h2>
              <p>
                {liveRunbook?.excerpt ??
                  "Fixture citation only. The live workflow must independently confirm every operational conclusion with authoritative diagnostics."}
              </p>
              <div className="source-meta mono">
                <span>
                  {liveRunbook?.citation ?? fixture?.runbookCitation}
                </span>
                {liveRunbook?.digest && (
                  <span>digest · {liveRunbook.digest}</span>
                )}
              </div>
            </section>
          )}
        </div>
        <aside className="approval-card">
          <div className="approval-header">
            <span className="lock" aria-hidden="true">!</span>
            <div>
              <p className="eyebrow">
                {awaitingApproval || !workflow
                  ? "human approval boundary"
                  : "workflow outcome"}
              </p>
              <h2>{approvalHeading}</h2>
            </div>
          </div>
          {awaitingApproval || !workflow ? (
            <Notice tone="warning">
              No state change has occurred. Approval is enabled only when the
              server exposes the exact tool and request payload.
            </Notice>
          ) : (
            <Notice
              tone={workflow.status === "resolved" ? "good" : "warning"}
            >
              {workflow.status === "resolved"
                ? "The approved change was verified using fresh evidence."
                : workflow.escalation_reason ??
                  "The workflow stopped without executing a change."}
            </Notice>
          )}
          <dl className="approval-payload mono">
            <div>
              <dt>tool</dt>
              <dd>
                {request?.tool_name ??
                  workflow?.remediation_plan?.tool_name ??
                  "not issued"}
              </dd>
            </div>
            {exactPayload ? (
              Object.entries(exactPayload).map(([key, value]) => (
                <div key={key}>
                  <dt>{key.replaceAll("_", " ")}</dt>
                  <dd>{formatPayloadValue(value)}</dd>
                </div>
              ))
            ) : (
              <div>
                <dt>request payload</dt>
                <dd>not exposed by server</dd>
              </div>
            )}
            <div>
              <dt>approval</dt>
              <dd>{workflow?.approval_id ?? "none"}</dd>
            </div>
            <div>
              <dt>simulator revision</dt>
              <dd>{request?.state_revision ?? "not exposed"}</dd>
            </div>
            <div>
              <dt>risk</dt>
              <dd>
                {request?.risk_level ??
                  workflow?.remediation_plan?.risk_level ??
                  "not assessed"}
              </dd>
            </div>
            {request?.required_level && (
              <div>
                <dt>required level</dt>
                <dd>{request.required_level}</dd>
              </div>
            )}
          </dl>
          {workflow?.remediation_plan && !exactPayload && (
            <p className="field-help">
              Plan preview: {workflow.remediation_plan.action}. Controls remain
              locked because a prose plan is not the exact approval payload.
            </p>
          )}
          {liveTicket && !workflow && (
            <button
              type="button"
              className="secondary-action"
              onClick={prepare}
              disabled={action !== "idle"}
            >
              {action === "preparing"
                ? "Running diagnostics…"
                : "Prepare read-only diagnostics"}
            </button>
          )}
          {awaitingApproval && exactProposalAvailable && (
            <>
              <label className="field-label" htmlFor="approver-token">
                Approver bearer token
              </label>
              <input
                id="approver-token"
                type="password"
                value={token}
                onChange={(event) => setToken(event.target.value)}
                autoComplete="off"
                spellCheck={false}
                placeholder="Enter deliberately to unlock controls"
              />
              <p className="field-help">
                Held in memory for this view only. Never stored or prefilled.
              </p>
              <label className="check-row">
                <input
                  type="checkbox"
                  checked={acknowledged}
                  onChange={(event) =>
                    setAcknowledged(event.target.checked)
                  }
                />
                <span>I reviewed the exact server-issued request.</span>
              </label>
              <div className="decision-buttons">
                <button
                  type="button"
                  className="reject"
                  disabled={!armed}
                  onClick={() => decide("reject")}
                >
                  {action === "rejecting" ? "Rejecting…" : "Reject request"}
                </button>
                <button
                  type="button"
                  className="approve"
                  disabled={!armed}
                  onClick={() => decide("approve")}
                >
                  {action === "approving"
                    ? "Executing…"
                    : "Approve & complete"}
                </button>
              </div>
            </>
          )}
          {!armed && (
            <p className="disabled-note" role="status">
              {!apiConnected
                ? "Fixture mode — mutations are never simulated."
                : !workflow
                  ? liveTicket
                    ? "Run diagnostics to obtain a server-issued approval."
                    : "The API has no matching live ticket."
                  : awaitingApproval && !exactProposalAvailable
                    ? "Approval controls locked — the server did not expose the exact request payload."
                    : awaitingApproval
                      ? "Controls locked — enter valid credentials and acknowledge the review."
                      : `Workflow is ${workflow.status.replaceAll("_", " ")}; no approval control is active.`}
            </p>
          )}
          {message && workflow && (
            <p className="demo-note" role="status">{message}</p>
          )}
        </aside>
      </div>
      {reportState === "loading" && (
        <Notice>Validating final incident artifacts…</Notice>
      )}
      {reportState === "unavailable" && reportMessage && (
        <Notice tone="warning">{reportMessage}</Notice>
      )}
      {report && <IncidentReportPanel report={report} />}
    </div>
  );
}
