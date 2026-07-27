export type FaultFamily =
  | "stale_dns_record"
  | "sql_service_stopped"
  | "disk_full"
  | "high_cpu"
  | "dns_server_unreachable";

export type Ticket = {
  id: string;
  title: string;
  description: string;
  requester: string;
  affected_asset_id?: string | null;
  status: string;
  severity: string | null;
  category: string | null;
  created_at: string;
};

export type SimulatorState = {
  active_fault: FaultFamily | null;
  state_revision: number;
  asset_count: number;
  ticket_count: number;
  event_count: number;
};

export type Evidence = {
  id: string;
  time: string;
  kind: "observation" | "retrieval" | "decision" | "tool";
  title: string;
  detail: string;
  citation?: string;
  digest?: string;
};

export type WorkflowApprovalRequest = {
  tool_name: string;
  request_payload?: Record<string, unknown>;
  payload?: Record<string, unknown>;
  payload_digest?: string;
  state_revision?: number;
  risk_level?: string;
  required_level?: string;
};

export type WorkflowRun = {
  ticket_id: string;
  fault_family?: FaultFamily;
  status: string;
  revision: number;
  approval_id: string | null;
  approval_request?: WorkflowApprovalRequest | null;
  diagnosis: {
    root_cause: string;
    confidence: number;
    evidence_ids: string[];
    alternatives_considered?: string[];
  } | null;
  remediation_plan: {
    action: string;
    tool_name: string;
    risk_level: string;
    expected_result: string;
    rollback_plan: string;
  } | null;
  evidence: Array<{
    id: string;
    source_tool: string;
    summary: string;
    simulator_revision: number;
    observed_at: string;
    data: Record<string, unknown>;
  }>;
  verification: { success: boolean; recommendation: string } | null;
  escalation_reason: string | null;
};

export type IncidentReportStatus = "resolved" | "escalated" | "failed";
export type AgentRole =
  | "triage"
  | "investigator"
  | "remediation_planner"
  | "remediator"
  | "verifier";
export type RiskLevel = "none" | "low" | "medium" | "high" | "critical";
export type ApprovalLevel = "none" | "operator" | "admin";
export type ApprovalStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "consumed"
  | "expired";
export type ToolCallOutcome =
  | "succeeded"
  | "failed"
  | "indeterminate"
  | "denied"
  | "invalid";

export type IncidentEvidenceRecord = {
  id: string;
  ticket_id: string;
  tool_call_id: string;
  source_tool: string;
  collected_by: AgentRole;
  simulator_revision: number;
  observed_at: string;
  summary: string;
  data: Record<string, unknown>;
};

export type IncidentDiagnosis = {
  ticket_id: string;
  root_cause: string;
  confidence: number;
  evidence_ids: string[];
  alternatives_considered: string[];
  needs_escalation: boolean;
};

export type IncidentRemediationPlan = {
  action: string;
  target_asset_id: string;
  tool_name: string;
  risk_level: RiskLevel;
  expected_result: string;
  rollback_plan: string;
  requires_approval: boolean;
  evidence_ids: string[];
};

export type IncidentToolCall = {
  id: string;
  ticket_id: string;
  agent_role: AgentRole;
  actor_id: string;
  tool_name: string;
  request_payload: Record<string, unknown>;
  response_payload: Record<string, unknown>;
  duration_ms: number;
  state_changing: boolean;
  risk_level: RiskLevel;
  required_approval: ApprovalLevel;
  approval_id: string | null;
  approved_by: string | null;
  outcome: ToolCallOutcome;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
};

export type IncidentApproval = {
  id: string;
  ticket_id: string;
  tool_name: string;
  payload_digest: string;
  risk_level: RiskLevel;
  required_level: ApprovalLevel;
  state_revision: number | null;
  requested_by: string;
  reason: string;
  status: ApprovalStatus;
  approved_by: string | null;
  approver_level: ApprovalLevel | null;
  requested_at: string;
  decided_at: string | null;
  expires_at: string;
  consumed_at: string | null;
};

export type IncidentVerification = {
  success: boolean;
  checks_performed: string[];
  evidence_ids: string[];
  unresolved_conditions: string[];
  recommendation: string;
};

export type DurableRemediationOperation = {
  id: string;
  ticket_id: string;
  approval_id: string;
  tool_name: string;
  request_payload: Record<string, unknown>;
  payload_digest: string;
  runtime_epoch: string;
  state_revision_before: number;
  state_revision_after: number | null;
  outcome: "claimed" | "succeeded" | "failed" | "indeterminate";
  reconciliation_required: boolean;
  tool_call_id: string | null;
  started_at: string;
  completed_at: string | null;
};

export type IncidentReport = {
  schema_version: 1;
  ticket: Omit<Ticket, "status">;
  fault_family: FaultFamily;
  workflow_status: IncidentReportStatus;
  diagnosis: IncidentDiagnosis | null;
  evidence: IncidentEvidenceRecord[];
  remediation: {
    plan: IncidentRemediationPlan;
    approved_payload: Record<string, unknown>;
    tool_call: IncidentToolCall | null;
  } | null;
  approval: IncidentApproval | null;
  verification: IncidentVerification | null;
  operation_claim: {
    availability: "durable" | "not_applicable" | "unavailable";
    reason: string;
    operation: DurableRemediationOperation | null;
  };
  outcome: {
    disposition: IncidentReportStatus;
    summary: string;
    requires_human_follow_up: boolean;
    escalation_reason: string | null;
  };
  audit_references: {
    workflow_revision: number;
    transition_revisions: number[];
    evidence_ids: string[];
    diagnostic_tool_call_ids: string[];
    remediation_tool_call_id: string | null;
    remediation_operation_id: string | null;
  };
  completed_at: string;
  generated_at: string;
};

export type WorkflowAudit = {
  ticket_id: string;
  evidence: WorkflowRun["evidence"];
  transitions: Array<{
    timestamp: string;
    actor_id: string;
    reason: string;
    old_status: string;
    new_status: string;
    revision: number;
  }>;
  tool_calls: Array<{
    id: string;
    created_at: string;
    actor_id: string;
    tool_name: string;
    outcome: string;
    state_changing: boolean;
  }>;
};

export type FixtureIncident = {
  faultFamily: FaultFamily;
  name: string;
  ticket: Ticket;
  diagnosis: string;
  narrative: string;
  alternative: string;
  runbookTitle: string;
  runbookCitation: string;
};

const TICKET_PREFIX = "20000000-0000-4000-8000-";

export const fixtureIncidents: FixtureIncident[] = [
  {
    faultFamily: "stale_dns_record",
    name: "Stale DNS",
    ticket: {
      id: `${TICKET_PREFIX}000000000001`,
      title: "Accounting application cannot connect",
      description:
        "ACCOUNTING-PC-03 cannot connect to sql.internal, but public internet works.",
      requester: "OpsPilot Demo",
      affected_asset_id: "10000000-0000-4000-8000-000000000003",
      status: "new",
      severity: "high",
      category: "dns_failure",
      created_at: "2026-07-26T12:00:00Z",
    },
    diagnosis: "Stale DNS record",
    narrative:
      "Fixture preview: authoritative inventory and current name resolution disagree.",
    alternative: "DNS service outage",
    runbookTitle: "Repair a stale internal DNS record",
    runbookCitation: "runbook://RB-DNS-001/builtin-summary#L1-L1",
  },
  {
    faultFamily: "sql_service_stopped",
    name: "Stopped SQL",
    ticket: {
      id: `${TICKET_PREFIX}000000000002`,
      title: "Accounting database connection failed",
      description:
        "The SQL hostname resolves correctly, but application connections time out.",
      requester: "OpsPilot Demo",
      affected_asset_id: "10000000-0000-4000-8000-000000000005",
      status: "new",
      severity: "high",
      category: "database_connection_failure",
      created_at: "2026-07-26T12:00:00Z",
    },
    diagnosis: "Stopped SQL service",
    narrative:
      "Fixture preview: DNS remains healthy while the database service and port are unavailable.",
    alternative: "Stale DNS record",
    runbookTitle: "Restore a stopped SQL service",
    runbookCitation: "runbook://RB-SQL-001/builtin-summary#L1-L1",
  },
  {
    faultFamily: "disk_full",
    name: "Disk exhaustion",
    ticket: {
      id: `${TICKET_PREFIX}000000000003`,
      title: "File server writes are failing",
      description: "Users report failures saving files to FILE-SERVER-01.",
      requester: "OpsPilot Demo",
      affected_asset_id: "10000000-0000-4000-8000-000000000004",
      status: "new",
      severity: "high",
      category: "disk_space_exhaustion",
      created_at: "2026-07-26T12:00:00Z",
    },
    diagnosis: "Disk capacity exhausted",
    narrative:
      "Fixture preview: the affected volume has no safe headroom for application writes.",
    alternative: "Storage service outage",
    runbookTitle: "Reclaim approved temporary disk space",
    runbookCitation: "runbook://RB-DISK-001/builtin-summary#L1-L1",
  },
  {
    faultFamily: "high_cpu",
    name: "High CPU",
    ticket: {
      id: `${TICKET_PREFIX}000000000004`,
      title: "Intranet is very slow",
      description: "INTRANET-WEB-01 has sustained slow response times.",
      requester: "OpsPilot Demo",
      affected_asset_id: "10000000-0000-4000-8000-000000000007",
      status: "new",
      severity: "high",
      category: "high_cpu_or_memory_usage",
      created_at: "2026-07-26T12:00:00Z",
    },
    diagnosis: "Sustained processor saturation",
    narrative:
      "Fixture preview: current metrics and recent events identify a bounded process-level fault.",
    alternative: "Memory pressure",
    runbookTitle: "Recover from a runaway application process",
    runbookCitation: "runbook://RB-CPU-001/builtin-summary#L1-L1",
  },
  {
    faultFamily: "dns_server_unreachable",
    name: "DNS unreachable",
    ticket: {
      id: `${TICKET_PREFIX}000000000005`,
      title: "Internal names do not resolve",
      description:
        "Multiple users cannot resolve internal services while internet access remains.",
      requester: "OpsPilot Demo",
      affected_asset_id: "10000000-0000-4000-8000-000000000006",
      status: "new",
      severity: "high",
      category: "dns_failure",
      created_at: "2026-07-26T12:00:00Z",
    },
    diagnosis: "Internal DNS service unreachable",
    narrative:
      "Fixture preview: name resolution, service state, and port reachability all indicate resolver failure.",
    alternative: "Single stale DNS record",
    runbookTitle: "Restore the internal DNS service",
    runbookCitation: "runbook://RB-DNS-002/builtin-summary#L1-L1",
  },
];

export const fixtureTickets = fixtureIncidents.map((incident) => incident.ticket);
export const fixtureTicket = fixtureTickets[0];
export const ACTIVE_TICKET_ID = fixtureTicket.id;

export const faultTicketIds = Object.fromEntries(
  fixtureIncidents.map((incident) => [
    incident.faultFamily,
    incident.ticket.id,
  ]),
) as Record<FaultFamily, string>;

export function fixtureIncidentForTicket(
  ticketId: string,
): FixtureIncident | undefined {
  return fixtureIncidents.find((incident) => incident.ticket.id === ticketId);
}

export function fixtureEvidence(incident: FixtureIncident): Evidence[] {
  return [
    {
      id: `${incident.ticket.id.slice(-4)}-OBS-01`,
      time: "12:43:18",
      kind: "observation",
      title: "Bounded diagnostics planned",
      detail: incident.narrative,
    },
    {
      id: `${incident.ticket.id.slice(-4)}-RB-01`,
      time: "12:43:19",
      kind: "retrieval",
      title: incident.runbookTitle,
      detail:
        "Read-only fixture citation. Live evidence is shown only after the API runs the workflow.",
      citation: incident.runbookCitation,
    },
    {
      id: `${incident.ticket.id.slice(-4)}-SAFE-01`,
      time: "12:43:20",
      kind: "decision",
      title: "Human boundary retained",
      detail:
        "Fixture mode cannot request, approve, reject, or execute a remediation.",
    },
  ];
}

export const fixtureState: SimulatorState = {
  active_fault: "stale_dns_record",
  state_revision: 2,
  asset_count: 7,
  ticket_count: 5,
  event_count: 8,
};

export const faultFamilies: Array<{
  id: FaultFamily;
  name: string;
  description: string;
}> = [
  {
    id: "stale_dns_record",
    name: "Stale DNS",
    description: "Record points to the wrong address.",
  },
  {
    id: "sql_service_stopped",
    name: "Stopped SQL",
    description: "Database service is not running.",
  },
  {
    id: "disk_full",
    name: "Disk exhaustion",
    description: "Critical volume has no safe headroom.",
  },
  {
    id: "high_cpu",
    name: "High CPU",
    description: "Sustained processor saturation.",
  },
  {
    id: "dns_server_unreachable",
    name: "DNS unreachable",
    description: "Resolver service cannot be reached.",
  },
];

export class ApiResponseError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiResponseError";
  }
}

async function errorMessage(response: Response): Promise<string> {
  const detail = (await response.json().catch(() => null)) as {
    message?: string;
    detail?: { message?: string };
  } | null;
  return (
    detail?.message ??
    detail?.detail?.message ??
    `API returned ${response.status}`
  );
}

export async function getJson<T>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(path, {
    signal,
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new ApiResponseError(await errorMessage(response), response.status);
  }
  return response.json() as Promise<T>;
}

export function isTerminalWorkflowStatus(
  status: string | null | undefined,
): status is IncidentReportStatus {
  return status === "resolved" || status === "escalated" || status === "failed";
}

export function getIncidentReport(
  ticketId: string,
  signal?: AbortSignal,
): Promise<IncidentReport> {
  return getJson<IncidentReport>(
    `/api/workflows/${encodeURIComponent(ticketId)}/report`,
    signal,
  );
}

export async function readJson<T>(
  path: string,
  fallback: T,
  signal?: AbortSignal,
): Promise<{ data: T; source: "live" | "fixture"; error?: string }> {
  try {
    return { data: await getJson<T>(path, signal), source: "live" };
  } catch (error) {
    if (signal?.aborted) throw error;
    return {
      data: fallback,
      source: "fixture",
      error: error instanceof Error ? error.message : "API unavailable",
    };
  }
}

export async function sendJson<T>(
  path: string,
  options: { bearer?: string; adminToken?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
  if (options.bearer) headers.Authorization = `Bearer ${options.bearer}`;
  if (options.adminToken) headers["X-Admin-Token"] = options.adminToken;
  const response = await fetch(path, {
    method: "POST",
    headers,
    body: "{}",
  });
  if (!response.ok) {
    throw new ApiResponseError(await errorMessage(response), response.status);
  }
  return response.json() as Promise<T>;
}
