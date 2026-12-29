// After the build: write into each page which scripts may run in it, by their hash.
// A script that somebody manages to put into a page later is then refused by the browser.
import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

const root = path.resolve(process.argv[2] ?? path.join(import.meta.dirname, "../out"));
let pages = 0;
for (const entry of await readdir(root, { recursive: true, withFileTypes: true })) {
  if (!entry.isFile() || !entry.name.endsWith(".html")) continue;
  const file = path.join(entry.parentPath, entry.name);
  const html = await readFile(file, "utf8");
  if (html.includes("http-equiv=\"Content-Security-Policy\"")) continue;
  const hashes = new Set([...html.matchAll(/<script(?![^>]*\ssrc=)[^>]*>([\s\S]*?)<\/script>/g)]
    .map((m) => `'sha256-${createHash("sha256").update(m[1]).digest("base64")}'`));
  const policy = `script-src 'self' ${[...hashes].join(" ")}; object-src 'none'; base-uri 'self'`;
  if (!html.includes("<head>")) throw new Error(`${entry.name} has no head`);
  await writeFile(file, html.replace("<head>", () => `<head><meta http-equiv="Content-Security-Policy" content="${policy}"/>`));
  pages += 1;
}
if (!pages) throw new Error("No page was changed. Build first.");
console.log(`Script policy written into ${pages} pages.`);
