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

export type WorkflowRun = {
  ticket_id: string;
  status: string;
  revision: number;
  approval_id: string | null;
  diagnosis: { root_cause: string; confidence: number; evidence_ids: string[] } | null;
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

export const ACTIVE_TICKET_ID = "20000000-0000-4000-8000-000000000001";

export const fixtureTicket: Ticket = {
  id: ACTIVE_TICKET_ID,
  title: "Accounting application cannot connect",
  description:
    "ACCOUNTING-PC-03 cannot connect to sql.internal, but public internet works.",
  requester: "OpsPilot Demo",
  status: "awaiting_approval",
  severity: "high",
  category: "dns_failure",
  created_at: "2026-07-26T12:00:00Z",
};

export const fixtureState: SimulatorState = {
  active_fault: "stale_dns_record",
  state_revision: 2,
  asset_count: 7,
  ticket_count: 5,
  event_count: 8,
};

export const evidence: Evidence[] = [
  { id: "EV-014", time: "12:43:18", kind: "observation", title: "Asset registry checked", detail: "sql.internal is expected to resolve to 10.20.0.10." },
  { id: "EV-015", time: "12:43:19", kind: "tool", title: "DNS resolution observed", detail: "sql.internal currently resolves to stale address 10.20.0.110." },
  { id: "EV-016", time: "12:43:20", kind: "retrieval", title: "Stale DNS runbook retrieved", detail: "Matched the deterministic validation and rollback procedure.", citation: "runbook://RB-DNS-001/chk-b5e823b5be63023ae22d#L11-L16", digest: "91d206218f2348789f4c6aace213825d24d7e584744707d07d6b4aebee81b9c3" },
  { id: "EV-017", time: "12:43:21", kind: "decision", title: "Change approval requested", detail: "update_dns_record is paused until an authorized human approves this exact payload." },
];

export const faultFamilies: Array<{ id: FaultFamily; name: string; description: string }> = [
  { id: "stale_dns_record", name: "Stale DNS", description: "Record points to the wrong address." },
  { id: "sql_service_stopped", name: "Stopped SQL", description: "Database service is not running." },
  { id: "disk_full", name: "Disk exhaustion", description: "Critical volume has no safe headroom." },
  { id: "high_cpu", name: "High CPU", description: "Sustained processor saturation." },
  { id: "dns_server_unreachable", name: "DNS unreachable", description: "Resolver service cannot be reached." },
];

export async function readJson<T>(path: string, fallback: T, signal?: AbortSignal): Promise<{ data: T; source: "live" | "fixture"; error?: string }> {
  try {
    const response = await fetch(path, { signal, headers: { Accept: "application/json" }, cache: "no-store" });
    if (!response.ok) throw new Error(`API returned ${response.status}`);
    return { data: (await response.json()) as T, source: "live" };
  } catch (error) {
    if (signal?.aborted) throw error;
    return { data: fallback, source: "fixture", error: error instanceof Error ? error.message : "API unavailable" };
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
    const detail = await response.json().catch(() => null) as {
      message?: string;
      detail?: { message?: string };
    } | null;
    throw new Error(
      detail?.message ?? detail?.detail?.message ?? `API returned ${response.status}`,
    );
  }
  return response.json() as Promise<T>;
}
