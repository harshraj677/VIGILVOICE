// One local address for the dashboard and the API, as Nginx gives in production.
//
//   node scripts/serve.mjs         the built files in out/
//   node scripts/serve.mjs --dev   the Next.js development server behind it
//
// The browser then needs no CORS, the sign-in cookie works, and the WebSocket keeps
// its Origin. It listens on this machine only and adds no forwarding headers; any that
// arrive are passed on, so the backend still refuses a request that came by a proxy.
import { spawn } from "node:child_process";
import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import path from "node:path";

const HOST = "127.0.0.1";
const dev = process.argv.includes("--dev");
const port = Number(process.env.PORT ?? 3000);
const nextPort = Number(process.env.NEXT_PORT ?? port + 1);
const api = new URL(process.env.VIGILVOICE_API ?? "http://127.0.0.1:8000");
const root = path.resolve(import.meta.dirname, "../out");
const TYPES = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml",
  ".ico": "image/x-icon", ".png": "image/png", ".woff2": "font/woff2",
};

if (!["127.0.0.1", "localhost", "[::1]"].includes(api.hostname)) {
  console.error("VIGILVOICE_API must be on this machine. Use Nginx for anything else.");
  process.exit(1);
}

const isApi = (url) => url === "/v1" || url.startsWith("/v1/");
const target = (url) => (isApi(url)
  ? { host: api.hostname.replace(/[[\]]/g, ""), port: Number(api.port || 80) }
  : { host: HOST, port: nextPort });

function forward(req, res) {
  const to = target(req.url);
  const out = http.request({ ...to, method: req.method, path: req.url, headers: req.headers },
    (answer) => {
      res.writeHead(answer.statusCode, answer.headers);
      answer.pipe(res);
    });
  out.on("error", () => {
    if (res.headersSent) return res.destroy();
    res.writeHead(502, { "content-type": "application/json" });
    res.end(JSON.stringify({ detail: "The VIGILVOICE service is not running.", code: "unreachable" }));
  });
  res.on("close", () => out.destroy());
  req.pipe(out);
}

async function file(req, res) {
  let name;
  try {
    name = decodeURIComponent(new URL(req.url, "http://x").pathname);
  } catch {
    return res.writeHead(400).end();
  }
  const base = path.join(root, name);
  if (base !== root && !base.startsWith(root + path.sep)) return res.writeHead(404).end();
  let code = 200;
  let found = null;
  for (const option of [base, `${base}.html`, path.join(base, "index.html")]) {
    if ((await stat(option).catch(() => null))?.isFile()) { found = option; break; }
  }
  if (!found) {
    code = 404;
    found = path.join(root, "404.html");
    if (!(await stat(found).catch(() => null))) {
      return res.writeHead(404).end("Run npm run build first.");
    }
  }
  res.writeHead(code, {
    "content-type": TYPES[path.extname(found)] ?? "application/octet-stream",
    "cache-control": name.startsWith("/_next/static/") ? "public, max-age=31536000, immutable" : "no-cache",
    "x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": "same-origin",
  });
  createReadStream(found).pipe(res);
}

const server = http.createServer((req, res) => (dev || isApi(req.url) ? forward(req, res) : file(req, res)));

server.on("upgrade", (req, socket, head) => {
  if (!dev && !isApi(req.url)) return socket.destroy();
  const to = net.connect(target(req.url), () => {
    const lines = [`${req.method} ${req.url} HTTP/1.1`];
    for (let i = 0; i < req.rawHeaders.length; i += 2) lines.push(`${req.rawHeaders[i]}: ${req.rawHeaders[i + 1]}`);
    to.write(`${lines.join("\r\n")}\r\n\r\n`);
    to.write(head);
    to.pipe(socket).pipe(to);
  });
  const stop = () => { to.destroy(); socket.destroy(); };
  to.on("error", stop).on("close", stop);
  socket.on("error", stop).on("close", stop);
});

if (dev) {
  const next = spawn(process.execPath,
    [path.resolve(import.meta.dirname, "../node_modules/next/dist/bin/next"), "dev", "-H", HOST, "-p", String(nextPort)],
    {
      stdio: "inherit",
      env: { ...process.env, VIGILVOICE_DEV_ADDRESS: `http://localhost:${port}`, VIGILVOICE_DEV_INTERNAL_PORT: String(nextPort) },
    });
  next.on("exit", (code) => process.exit(code ?? 1));
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => { next.kill(signal); process.exit(0); });
}
server.on("error", (e) => { console.error(e.message); process.exit(1); });
server.listen(port, HOST, () => console.log(`VIGILVOICE dashboard: http://localhost:${port}  (API ${api.origin})`));
