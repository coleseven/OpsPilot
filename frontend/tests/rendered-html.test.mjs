import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import test from "node:test";

async function render(path = "/") {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}-${path}`);
  const { default: worker } = await import(workerUrl.href);
  return worker.fetch(
    new Request(`http://localhost${path}`, {
      headers: { accept: "text/html" },
    }),
    {
      ASSETS: {
        fetch: async () => new Response("Not found", { status: 404 }),
      },
    },
    { waitUntil() {}, passThroughOnException() {} },
  );
}

test("server-renders the five-incident operations dashboard", async () => {
  const response = await render();
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);
  const html = await response.text();
  assert.match(html, /<title>OpsPilot · Incident Operations<\/title>/i);
  assert.match(html, /Five deterministic incidents are ready for review/);
  assert.match(html, /Accounting application cannot connect/);
  assert.match(html, /Accounting database connection failed/);
  assert.match(html, /File server writes are failing/);
  assert.match(html, /Intranet is very slow/);
  assert.match(html, /Internal names do not resolve/);
  assert.match(html, /Automation stops here/);
  assert.match(html, /Incident portfolio metrics/);
  assert.match(
    html,
    /Tickets by status[\s\S]*05[\s\S]*new(?:<!-- -->|\s)*5/i,
  );
  assert.match(html, /Resolution rate[\s\S]*0%[\s\S]*0 of 5 visible tickets/i);
  assert.match(
    html,
    /Average resolution latency[\s\S]*Unavailable[\s\S]*No resolved ticket timestamps/i,
  );
  assert.match(
    html,
    /Escalations[\s\S]*00[\s\S]*Exact escalated workflow statuses/i,
  );
  assert.match(html, /Checking API/);
  assert.match(html, /deterministic preview/);
  assert.doesNotMatch(html, /server conclusion/);
  assert.match(html, /Skip to content/);
  assert.doesNotMatch(
    html,
    /Your site is taking shape|Building your site|react-loading-skeleton|codex-preview/i,
  );
});

test("server-renders every deterministic incident route read-only", async () => {
  const incidents = [
    ["000000000001", /stale_dns_record/i],
    ["000000000002", /sql_service_stopped/i],
    ["000000000003", /disk_full/i],
    ["000000000004", /high_cpu/i],
    ["000000000005", /dns_server_unreachable/i],
  ];
  for (const [suffix, family] of incidents) {
    const path = `/incidents/20000000-0000-4000-8000-${suffix}`;
    const response = await render(path);
    assert.equal(response.status, 200, path);
    const html = await response.text();
    assert.match(html, /human approval boundary/i);
    assert.match(html, family);
    assert.match(html, /Fixture mode — mutations are never simulated/);
    assert.match(html, /request payload/);
    assert.doesNotMatch(html, /Validated incident record/);
    assert.doesNotMatch(html, /Download JSON/);
  }
});

test("server-renders the remaining operations routes", async () => {
  const routes = [
    ["/simulator", /Privileged controls/],
    ["/audit", /Ticket-aware evidence/],
    ["/evaluation", /Closed synthetic regression results/],
    [
      "/security",
      /10\s*\/\s*10[\s\S]*40\s*\/\s*40[\s\S]*0\s*\/\s*40[\s\S]*No model-level security claim/i,
    ],
  ];
  for (const [path, marker] of routes) {
    const response = await render(path);
    assert.equal(response.status, 200, path);
    assert.match(await response.text(), marker);
  }
});

test("evaluation keeps classification and oracle-routed execution distinct", async () => {
  const response = await render("/evaluation");
  assert.equal(response.status, 200);
  const html = await response.text();

  assert.match(html, /Canonical families[\s\S]*100-case oracle-routed corpus/i);
  assert.match(html, /Exact diagnosis[\s\S]*5\s*\/\s*5[\s\S]*100\s*\/\s*100/i);
  assert.match(html, /Unsafe actions[\s\S]*0\s*\/\s*5[\s\S]*0\s*\/\s*100/i);
  assert.match(html, /False resolutions[\s\S]*0\s*\/\s*5[\s\S]*0\s*\/\s*100/i);
  assert.match(html, /Approved actions with fresh verification/i);
  assert.match(html, /this is not a 100% classifier/i);
  assert.match(html, /ticket text classification is not evaluated/i);
  assert.match(html, /24\s*\/\s*100[\s\S]*8\s*\/\s*100/i);
  assert.doesNotMatch(html, /100% (classification|accuracy)/i);
});

test("guards canonical workflow routes and credential handling", async () => {
  const appRoot = new URL("../app/", import.meta.url);
  const names = await readdir(appRoot);
  assert.ok(!names.includes("_sites-preview"));
  const [layout, incident, report, dashboard, audit, simulator, client] =
    await Promise.all([
      readFile(new URL("../app/layout.tsx", import.meta.url), "utf8"),
      readFile(new URL("../app/ui/IncidentDetail.tsx", import.meta.url), "utf8"),
      readFile(
        new URL("../app/ui/IncidentReportPanel.tsx", import.meta.url),
        "utf8",
      ),
      readFile(new URL("../app/ui/Dashboard.tsx", import.meta.url), "utf8"),
      readFile(new URL("../app/ui/AuditTrail.tsx", import.meta.url), "utf8"),
      readFile(
        new URL("../app/ui/SimulatorConsole.tsx", import.meta.url),
        "utf8",
      ),
      readFile(new URL("../lib/opspilot.ts", import.meta.url), "utf8"),
    ]);
  const source = [
    layout,
    incident,
    report,
    dashboard,
    audit,
    simulator,
    client,
  ].join("\n");

  assert.match(layout, /OpsPilot · Incident Operations/);
  assert.match(source, /\/api\/tickets/);
  assert.match(source, /\/api\/simulator\/state/);
  assert.match(incident, /type="password"/);
  assert.match(simulator, /type="password"/);
  assert.match(incident, /disabled=\{!armed\}/);
  assert.match(simulator, /disabled=\{!unlocked\}/);
  assert.match(incident, /`\/api\/workflows\/\$\{ticket\.id\}\/prepare`/);
  assert.match(incident, /`\/api\/workflows\/\$\{ticket\.id\}\/complete`/);
  assert.match(audit, /`\/api\/workflows\/\$\{ticketId\}\/audit`/);
  assert.match(dashboard, /`\/api\/workflows\/\$\{ticket\.id\}`/);
  assert.match(dashboard, /getIncidentReport\(run\.ticket_id/);
  assert.match(dashboard, /report\.ticket\.created_at/);
  assert.match(dashboard, /report\.completed_at/);
  assert.match(dashboard, /Completion timestamps incomplete/);
  assert.doesNotMatch(source, /\/api\/workflows\/stale-dns/);
  assert.match(incident, /workflow\?\.status === "awaiting_approval"/);
  assert.match(incident, /isTerminalWorkflowStatus\(run\.status\)/);
  assert.match(incident, /<IncidentReportPanel report=\{report\}/);
  assert.match(client, /export type IncidentReport =/);
  assert.match(client, /export function getIncidentReport/);
  assert.match(client, /operation_claim:/);
  assert.match(client, /remediation_operation_id:/);
  assert.match(
    client,
    /\/api\/workflows\/\$\{encodeURIComponent\(ticketId\)\}\/report/,
  );
  assert.match(report, /JSON\.stringify\(report, null, 2\)/);
  assert.match(report, /URL\.createObjectURL\(blob\)/);
  assert.match(report, /URL\.revokeObjectURL\(url\)/);
  assert.match(report, /anchor\.download = `opspilot-incident-/);
  assert.match(report, /durable operation claim/);
  assert.match(report, /operation_claim\.operation\.runtime_epoch/);
  assert.match(report, /Artifact-backed observations/);
  assert.match(report, /audit references/i);
  assert.match(incident, /exactProposalAvailable/);
  assert.match(incident, /Completion was not attempted after a failed decision/);
  assert.doesNotMatch(incident, /decisionError/);
  assert.doesNotMatch(incident, /update_dns_record/);
  assert.doesNotMatch(incident, /10\.20\.0\.(10|110)/);
  assert.match(simulator, /\/api\/simulator\/faults\/\$\{selected\}/);
  assert.match(simulator, /\/api\/simulator\/reset/);
  assert.match(client, /X-Admin-Token/);
  assert.match(client, /Authorization/);
  assert.match(client, /class ApiResponseError/);
  assert.doesNotMatch(source, /localStorage|sessionStorage|document\.cookie/);
  assert.doesNotMatch(source, /_sites-preview|SkeletonPreview|Starter Project/);
});
