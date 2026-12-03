// Confere o site gerado em dist/: todo link e recurso interno precisa existir,
// toda âncora #id de outra página do site também, e nenhuma página pode ter
// <script> ou <style> embutido (a CSP do .htaccess os bloquearia).
// Uso: node scripts/check-dist.ts [dist]
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

const root = path.resolve(process.argv[2] ?? "dist");
const ATTR = /\b(?:href|src|srcset)="([^"]+)"/g;
const ID = /\bid="([^"]+)"/g;
const INLINE = /<script(?![^>]*\bsrc=)[^>]*>[^<]|<style[\s>]/;

function* walk(dir: string): Generator<string> {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* walk(full);
    else yield full;
  }
}

/** Arquivo servido para uma URL do site (pasta → index.html). */
function target(url: string): string {
  const clean = decodeURIComponent(url.split(/[?#]/)[0]);
  const file = path.join(root, clean);
  return existsSync(file) && statSync(file).isDirectory() ? path.join(file, "index.html") : file;
}

const pages = [...walk(root)].filter((f) => f.endsWith(".html"));
const ids = new Map<string, Set<string>>();
for (const page of pages) ids.set(page, new Set([...readFileSync(page, "utf8").matchAll(ID)].map((m) => m[1])));

const errors: string[] = [];
for (const page of pages) {
  const html = readFileSync(page, "utf8");
  const where = path.relative(root, page);
  if (INLINE.test(html)) errors.push(`${where}: <script> ou <style> embutido`);
  for (const [, value] of html.matchAll(ATTR)) {
    const urls = value.includes(",") || / \d+w$/.test(value) ? value.split(",").map((s) => s.trim().split(/\s+/)[0]) : [value];
    for (const raw of urls) {
      const url = raw.replaceAll("&amp;", "&");
      if (!url.startsWith("/") || url.startsWith("//")) continue;
      const file = target(url);
      if (!existsSync(file)) {
        errors.push(`${where}: ${url} não existe`);
        continue;
      }
      const hash = url.split("#")[1];
      if (hash && file.endsWith(".html") && !ids.get(file)?.has(decodeURIComponent(hash))) {
        errors.push(`${where}: âncora ${url} não existe`);
      }
    }
  }
}

for (const required of ["index.html", "404.html", ".htaccess", "robots.txt", "search-index.json", "sitemap-index.xml"]) {
  if (!existsSync(path.join(root, required))) errors.push(`falta ${required}`);
}

if (errors.length) {
  console.error(errors.join("\n"));
  console.error(`\n${errors.length} problema(s) em dist/`);
  process.exit(1);
}
console.log(`dist/ ok: ${pages.length} páginas, links e âncoras internos conferidos`);
