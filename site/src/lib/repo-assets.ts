import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { AstroIntegration } from "astro";
import { REPO_ROOT } from "./repo.ts";

const TYPES: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".avif": "image/avif",
  ".svg": "image/svg+xml",
};

const REPO_REF = /\b(?:src|href)="\/repo\/([^"#?]+)/g;

/** Caminhos `/repo/...` citados no HTML gerado. */
export function repoRefs(html: string): string[] {
  return [...html.matchAll(REPO_REF)].map((m) => decodeURIComponent(m[1]));
}

function* htmlFiles(dir: string): Generator<string> {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* htmlFiles(full);
    else if (entry.name.endsWith(".html")) yield full;
  }
}

/**
 * Serve em `/repo/<caminho>` as imagens do repositório citadas pelos
 * documentos: no `astro dev` por middleware e no build copiando para `dist/`.
 * O build lê as referências do HTML final, e não do plugin de Markdown, porque
 * o cache do content layer pula o plugin quando o documento não mudou.
 */
export function repoAssets(): AstroIntegration {
  return {
    name: "streamworks-repo-assets",
    hooks: {
      "astro:server:setup": ({ server }) => {
        server.middlewares.use((req, res, next) => {
          const url = decodeURIComponent((req.url ?? "").split("?")[0]);
          if (!url.startsWith("/repo/")) return next();
          const relative = path.posix.normalize(url.slice("/repo/".length));
          const type = TYPES[path.extname(relative).toLowerCase()];
          if (relative.startsWith("..") || !type) return next();
          try {
            const body = readFileSync(path.join(REPO_ROOT, relative));
            res.setHeader("Content-Type", type);
            res.end(body);
          } catch {
            next();
          }
        });
      },
      "astro:build:done": ({ dir, logger }) => {
        const out = fileURLToPath(dir);
        const refs = new Set<string>();
        for (const file of htmlFiles(out)) repoRefs(readFileSync(file, "utf8")).forEach((r) => refs.add(r));
        for (const relative of refs) {
          const source = path.join(REPO_ROOT, path.posix.normalize(relative));
          if (relative.includes("..") || !TYPES[path.extname(relative).toLowerCase()] || !existsSync(source)) {
            throw new Error(`imagem do repositório inexistente ou fora dele: /repo/${relative}`);
          }
          const dest = path.join(out, "repo", relative);
          mkdirSync(path.dirname(dest), { recursive: true });
          copyFileSync(source, dest);
        }
        logger.info(`${refs.size} imagens do repositório copiadas para /repo/`);
      },
    },
  };
}
