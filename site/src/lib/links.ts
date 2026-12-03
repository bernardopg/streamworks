import path from "node:path";
import { bySource, docUrl } from "./navigation.ts";
import { REPO_BRANCH, REPO_URL } from "./site.ts";

export type Kind = "blob" | "tree" | null;

const EXTERNAL = /^(?:[a-z][a-z0-9+.-]*:|\/\/|#)/i;
const IMAGE = /\.(?:png|jpe?g|gif|webp|avif|svg)$/i;

/**
 * Reescreve um link relativo de um documento do repositório.
 *
 * - documento publicado no site: `/docs/<slug>/#ancora`;
 * - imagem do repositório: `/repo/<caminho>` (copiada no build);
 * - outro arquivo ou pasta que existe: link para o GitHub;
 * - qualquer outra coisa fica como está.
 */
export function rewriteLink(
  url: string,
  fromSource: string,
  kindOf: (relative: string) => Kind,
): { url: string } {
  if (!url || EXTERNAL.test(url)) return { url };
  const [pathPart, ...rest] = url.split("#");
  const anchor = rest.length ? `#${rest.join("#")}` : "";
  const decoded = decodeURIComponent(pathPart.split("?")[0]);
  const target = path.posix.normalize(
    decoded.startsWith("/") ? decoded.slice(1) : path.posix.join(path.posix.dirname(fromSource), decoded),
  );
  if (target.startsWith("..")) return { url };
  const doc = bySource.get(target);
  if (doc) return { url: docUrl(doc.slug) + anchor };
  const kind = kindOf(target);
  if (!kind) return { url };
  if (kind === "blob" && IMAGE.test(target)) return { url: `/repo/${target}` };
  return { url: `${REPO_URL}/${kind}/${REPO_BRANCH}/${encodeURI(target)}${anchor}` };
}
