// Confere o site gerado em dist/: todo link e recurso interno precisa existir,
// toda âncora #id de outra página do site também, e nenhuma página pode ter
// <script> ou <style> embutido (a CSP do .htaccess os bloquearia).
// Uso: node scripts/check-dist.ts [dist]
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const ATTR = /\b(?:href|src|srcset)="([^"]+)"/g;
const ID = /\bid="([^"]+)"/g;
const INLINE = /<script(?![^>]*\bsrc=)[^>]*>[^<]|<style[\s>]/;
/** Arquivos que o servidor e os buscadores esperam na raiz do site. */
export const REQUIRED = ["index.html", "404.html", ".htaccess", "robots.txt", "search-index.json", "sitemap-index.xml"];

function* walk(dir: string): Generator<string> {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* walk(full);
    else yield full;
  }
}

/** URLs de um valor de atributo; `srcset` traz várias, com o descritor de largura. */
export function attrUrls(value: string): string[] {
  const urls = value.includes(",") || / \d+w$/.test(value) ? value.split(",").map((s) => s.trim().split(/\s+/)[0]) : [value];
  return urls.map((url) => url.replaceAll("&amp;", "&"));
}

export interface DistReport {
  pages: number;
  errors: string[];
}

/** Confere `root` (a pasta dist/) e devolve as páginas lidas e os problemas. */
export function checkDist(root: string): DistReport {
  /** Arquivo servido para uma URL do site (pasta → index.html). */
  const target = (url: string): string => {
    const clean = decodeURIComponent(url.split(/[?#]/)[0]);
    const file = path.join(root, clean);
    return existsSync(file) && statSync(file).isDirectory() ? path.join(file, "index.html") : file;
  };
  const pages = [...walk(root)].filter((f) => f.endsWith(".html"));
  const ids = new Map<string, Set<string>>();
  for (const page of pages) ids.set(page, new Set([...readFileSync(page, "utf8").matchAll(ID)].map((m) => m[1])));

  const errors: string[] = [];
  for (const page of pages) {
    const html = readFileSync(page, "utf8");
    const where = path.relative(root, page);
    if (INLINE.test(html)) errors.push(`${where}: <script> ou <style> embutido`);
    for (const [, value] of html.matchAll(ATTR)) {
      for (const url of attrUrls(value)) {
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
  for (const required of REQUIRED) {
    if (!existsSync(path.join(root, required))) errors.push(`falta ${required}`);
  }
  return { pages: pages.length, errors };
}

/** Linha de comando: imprime o resultado e devolve o código de saída. */
export function main(argv: string[], log = console.log, error = console.error): number {
  const { pages, errors } = checkDist(path.resolve(argv[0] ?? "dist"));
  if (errors.length) {
    error(errors.join("\n"));
    error(`\n${errors.length} problema(s) em dist/`);
    return 1;
  }
  log(`dist/ ok: ${pages} páginas, links e âncoras internos conferidos`);
  return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exit(main(process.argv.slice(2)));
}
