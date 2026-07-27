import http from "node:http";
import https from "node:https";
import path from "node:path";
import { startProdServer } from "vinext/server/prod-server";

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);

function parsePort(name, fallback) {
  const raw = process.env[name] ?? String(fallback);
  const port = Number.parseInt(raw, 10);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`${name} must be an integer from 1 through 65535`);
  }
  return port;
}

function parseUpstream(raw) {
  const upstream = new URL(raw);
  if (upstream.protocol !== "http:" && upstream.protocol !== "https:") {
    throw new Error("OPSPILOT_API_UPSTREAM must use http or https");
  }
  if (upstream.username || upstream.password) {
    throw new Error("OPSPILOT_API_UPSTREAM must not contain credentials");
  }
  return upstream;
}

function isApiPath(rawUrl) {
  const pathname = new URL(rawUrl ?? "/", "http://frontend.invalid").pathname;
  return pathname === "/api" || pathname.startsWith("/api/");
}

function forwardedHeaders(request, target) {
  const headers = {};
  for (const [name, value] of Object.entries(request.headers)) {
    if (!HOP_BY_HOP_HEADERS.has(name.toLowerCase()) && value !== undefined) {
      headers[name] = value;
    }
  }

  const clientAddress = request.socket.remoteAddress;
  const existingForwardedFor = request.headers["x-forwarded-for"];
  if (clientAddress) {
    headers["x-forwarded-for"] = existingForwardedFor
      ? `${existingForwardedFor}, ${clientAddress}`
      : clientAddress;
  }
  headers["x-forwarded-host"] = request.headers.host ?? "";
  headers["x-forwarded-proto"] = request.socket.encrypted ? "https" : "http";
  headers.host = target.host;
  return headers;
}

function responseHeaders(upstreamResponse) {
  const headers = {};
  for (const [name, value] of Object.entries(upstreamResponse.headers)) {
    if (!HOP_BY_HOP_HEADERS.has(name.toLowerCase()) && value !== undefined) {
      headers[name] = value;
    }
  }
  return headers;
}

function proxyRequest(request, response, upstream) {
  const target = new URL(request.url ?? "/", upstream);
  const transport = target.protocol === "https:" ? https : http;
  const proxy = transport.request(
    target,
    {
      method: request.method,
      headers: forwardedHeaders(request, target),
    },
    (upstreamResponse) => {
      response.writeHead(
        upstreamResponse.statusCode ?? 502,
        upstreamResponse.statusMessage,
        responseHeaders(upstreamResponse),
      );
      upstreamResponse.pipe(response);
    },
  );

  proxy.on("error", () => {
    if (!response.headersSent) {
      response.writeHead(502, { "content-type": "application/json" });
      response.end(
        JSON.stringify({
          code: "upstream_unavailable",
          message: "The requested service is unavailable",
        }),
      );
    } else {
      response.destroy();
    }
  });
  request.on("aborted", () => proxy.destroy());
  request.pipe(proxy);
}

const publicPort = parsePort("PORT", 3000);
const vinextPort = parsePort("VINEXT_PORT", 3001);
if (publicPort === vinextPort) {
  throw new Error("PORT and VINEXT_PORT must be different");
}

const apiUpstream = parseUpstream(
  process.env.OPSPILOT_API_UPSTREAM ?? "http://api:8000",
);
const vinextUpstream = new URL(`http://127.0.0.1:${vinextPort}`);
const vinext = await startProdServer({
  port: vinextPort,
  host: "127.0.0.1",
  outDir: path.resolve("dist"),
});

const gateway = http.createServer((request, response) => {
  if (request.url === "/healthz") {
    response.writeHead(200, {
      "cache-control": "no-store",
      "content-type": "application/json",
    });
    response.end('{"status":"ready"}');
    return;
  }

  let apiRequest;
  try {
    apiRequest = isApiPath(request.url);
  } catch {
    response.writeHead(400, { "content-type": "text/plain; charset=utf-8" });
    response.end("Bad Request");
    return;
  }
  proxyRequest(request, response, apiRequest ? apiUpstream : vinextUpstream);
});

gateway.on("clientError", (_error, socket) => {
  socket.end("HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n");
});

await new Promise((resolve, reject) => {
  gateway.once("error", reject);
  gateway.listen(publicPort, "0.0.0.0", () => {
    gateway.off("error", reject);
    resolve();
  });
});
console.log(`[frontend] Gateway listening on http://0.0.0.0:${publicPort}`);

let shuttingDown = false;
async function shutdown(signal) {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log(`[frontend] Received ${signal}; shutting down`);

  const forceExit = setTimeout(() => process.exit(1), 10_000);
  forceExit.unref();
  const closeServer = (server) =>
    new Promise((resolve) => {
      server.close(() => resolve());
    });

  await Promise.all([closeServer(gateway), closeServer(vinext.server)]);
  clearTimeout(forceExit);
}

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    shutdown(signal)
      .then(() => process.exit(0))
      .catch(() => process.exit(1));
  });
}
