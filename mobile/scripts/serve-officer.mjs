// The officer app's web build and the API on one address, for testing on this machine only.
//   node scripts/serve-officer.mjs      PORT=3200  VIGILVOICE_API=http://127.0.0.1:8000
// Live updates need the backend's DASHBOARD_ORIGIN to be this address. Otherwise the
// backend refuses them, as it should, and the app checks every 15 seconds.
import { readFile } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import path from "node:path";

const port = Number(process.env.PORT ?? 3200);
const api = new URL(process.env.VIGILVOICE_API ?? "http://127.0.0.1:8000");
const root = path.resolve(import.meta.dirname, "../dist/officer-web");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".ttf": "font/ttf", ".ico": "image/x-icon", ".png": "image/png" };
if (!["127.0.0.1", "localhost"].includes(api.hostname)) throw new Error("VIGILVOICE_API must be on this machine.");
const to = { host: api.hostname, port: Number(api.port || 80) };

const server = http.createServer(async (req, res) => {
  if (req.url.startsWith("/v1/")) {
    const out = http.request({ ...to, method: req.method, path: req.url, headers: req.headers }, (r) => { res.writeHead(r.statusCode, r.headers); r.pipe(res); });
    out.on("error", () => { if (res.headersSent) return res.destroy(); res.writeHead(502, { "content-type": "application/json" }).end('{"detail":"The VIGILVOICE service is not running.","code":"unreachable"}'); });
    return req.pipe(out);
  }
  const name = path.join(root, path.normalize(decodeURIComponent(new URL(req.url, "http://x").pathname)));
  const file = name.startsWith(root + path.sep) && path.extname(name) ? name : path.join(root, "index.html");
  try {
    const body = await readFile(file);
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] ?? "application/octet-stream", "x-content-type-options": "nosniff", "x-frame-options": "DENY", "cache-control": "no-cache" }).end(body);
  } catch { res.writeHead(404).end(); }
});
server.on("upgrade", (req, socket, head) => {
  if (!req.url.startsWith("/v1/")) return socket.destroy();
  const back = net.connect(to, () => {
    const lines = [`${req.method} ${req.url} HTTP/1.1`];
    for (let i = 0; i < req.rawHeaders.length; i += 2) lines.push(`${req.rawHeaders[i]}: ${req.rawHeaders[i + 1]}`);
    back.write(`${lines.join("\r\n")}\r\n\r\n`); back.write(head); back.pipe(socket).pipe(back);
  });
  const stop = () => { back.destroy(); socket.destroy(); };
  back.on("error", stop).on("close", stop); socket.on("error", stop).on("close", stop);
});
server.listen(port, "127.0.0.1", () => console.log(`VIGILVOICE officer app: http://localhost:${port}`));
