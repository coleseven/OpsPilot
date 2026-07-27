import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import test from "node:test";

async function render(path = "/") {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}-${path}`);
  const { default: worker } = await import(workerUrl.href);
  return worker.fetch(new Request(`http://localhost${path}`, { headers: { accept: "text/html" } }), {
    ASSETS: { fetch: async () => new Response("Not found", { status: 404 }) },
  }, { waitUntil() {}, passThroughOnException() {} });
}

test("server-renders the OpsPilot operations dashboard", async () => {
  const response = await render();
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);
  const html = await response.text();
  assert.match(html, /<title>OpsPilot · Incident Operations<\/title>/i);
  assert.match(html, /One incident needs a human decision/);
  assert.match(html, /Accounting application cannot connect/);
  assert.match(html, /Automation stops here/);
  assert.match(html, /Checking API/);
  assert.match(html, /deterministic fixture/);
  assert.match(html, /fixture diagnosis/);
  assert.doesNotMatch(html, /server conclusion/);
  assert.match(html, /Skip to content/);
  assert.doesNotMatch(html, /Your site is taking shape|Building your site|react-loading-skeleton|codex-preview/i);
});

test("server-renders all operations routes with honest safety language", async () => {
  const routes = [
    ["/incidents/20000000-0000-4000-8000-000000000001", /human approval boundary/i],
    ["/simulator", /Privileged controls/],
    ["/audit", /Immutable sequence/],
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

test("removes disposable starter implementation and guards credential handling", async () => {
  const appRoot = new URL("../app/", import.meta.url);
  const names = await readdir(appRoot);
  assert.ok(!names.includes("_sites-preview"));
  const [layout, incident, simulator, client] = await Promise.all([
    readFile(new URL("../app/layout.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/ui/IncidentDetail.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/ui/SimulatorConsole.tsx", import.meta.url), "utf8"),
    readFile(new URL("../lib/opspilot.ts", import.meta.url), "utf8"),
  ]);
  const source = [layout, incident, simulator, client].join("\n");
  assert.match(layout, /OpsPilot · Incident Operations/);
  assert.match(source, /\/api\/tickets/);
  assert.match(source, /\/api\/simulator\/state/);
  assert.match(incident, /type="password"/);
  assert.match(simulator, /type="password"/);
  assert.match(incident, /disabled=\{!armed\}/);
  assert.match(simulator, /disabled=\{!unlocked\}/);
  assert.match(source, /20000000-0000-4000-8000-000000000001/);
  assert.match(source, /stale_dns_record/);
  assert.match(source, /sql_service_stopped/);
  assert.match(source, /disk_full/);
  assert.match(source, /dns_server_unreachable/);
  assert.match(source, /10\.20\.0\.110/);
  assert.match(source, /10\.20\.0\.10/);
  assert.match(source, /runbook:\/\/RB-DNS-001\/chk-b5e823b5be63023ae22d#L11-L16/);
  assert.match(incident, /\/api\/approvals\/\$\{workflow\.approval_id\}\/\$\{decision\}/);
  assert.match(incident, /\/api\/workflows\/stale-dns\/\$\{ticket\.id\}\/complete/);
  assert.match(incident, /workflow\?\.status === "awaiting_approval"/);
  assert.match(incident, /throw decisionError \?\? completionError/);
  assert.match(simulator, /\/api\/simulator\/faults\/\$\{selected\}/);
  assert.match(simulator, /\/api\/simulator\/reset/);
  assert.match(client, /X-Admin-Token/);
  assert.match(client, /Authorization/);
  assert.doesNotMatch(source, /localStorage|sessionStorage|document\.cookie/);
  assert.doesNotMatch(source, /96%|10\.24\.8\.(19|31)|payroll\.internal/);
  assert.doesNotMatch(source, /_sites-preview|SkeletonPreview|Starter Project/);
});
