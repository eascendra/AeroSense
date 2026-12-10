import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const out = path.join(root, "frontend-dist");

await mkdir(path.join(out, "static"), { recursive: true });
await cp(path.join(root, "static", "styles.css"), path.join(out, "static", "styles.css"));
await cp(path.join(root, "static", "app.js"), path.join(out, "static", "app.js"));

let html = await readFile(path.join(root, "static", "index.html"), "utf8");
const apiBase = (process.env.AEROSENSE_API_BASE || "").trim().replace(/\/$/, "");
const placeholder = 'window.AEROSENSE_API_BASE = window.AEROSENSE_API_BASE || "";';
if (!html.includes(placeholder)) {
  throw new Error("No encontré el marcador de AEROSENSE_API_BASE en static/index.html");
}
html = html.replace(placeholder, `window.AEROSENSE_API_BASE = ${JSON.stringify(apiBase)};`);
await writeFile(path.join(out, "index.html"), html);
console.log(`Frontend listo en frontend-dist. API: ${apiBase || "mismo origen"}`);
