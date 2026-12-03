import { existsSync, statSync } from "node:fs";
import path from "node:path";

/** Raiz do repositório: o site roda a partir de `site/`. */
export const REPO_ROOT = path.resolve(process.cwd(), "..");

if (!existsSync(path.join(REPO_ROOT, "CHANGELOG.md"))) {
  throw new Error(`rode o site a partir de site/ (raiz esperada: ${REPO_ROOT})`);
}

export function repoKind(relative: string): "blob" | "tree" | null {
  const full = path.join(REPO_ROOT, relative);
  if (!existsSync(full)) return null;
  return statSync(full).isDirectory() ? "tree" : "blob";
}
