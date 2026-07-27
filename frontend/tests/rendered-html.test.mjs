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

test("guards canonical workflow routes and credential handling", async () => {
  const appRoot = new URL("../app/", import.meta.url);
  const names = await readdir(appRoot);
  assert.ok(!names.includes("_sites-preview"));
  const [layout, incident, dashboard, audit, simulator, client] =
    await Promise.all([
      readFile(new URL("../app/layout.tsx", import.meta.url), "utf8"),
      readFile(new URL("../app/ui/IncidentDetail.tsx", import.meta.url), "utf8"),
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
  assert.doesNotMatch(source, /\/api\/workflows\/stale-dns/);
  assert.match(incident, /workflow\?\.status === "awaiting_approval"/);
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
