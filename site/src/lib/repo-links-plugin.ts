import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineHastPlugin } from "satteri";
import { rewriteLink } from "./links.ts";
import { REPO_ROOT, repoKind } from "./repo.ts";

const RAW_ATTR = /\b(href|src)=(["'])(.*?)\2/g;
const CENTERED_BLOCK = /^\s*<(div|p)\s+align=["']center["']/i;

function sourceOf(fileURL: URL | undefined): string | null {
  if (!fileURL) return null;
  const relative = path.relative(REPO_ROOT, fileURLToPath(fileURL)).split(path.sep).join("/");
  return relative.startsWith("..") ? null : relative;
}

function rewrite(url: string, source: string): string {
  return rewriteLink(url, source, repoKind).url;
}

/** Reescreve links relativos dentro de HTML cru escrito no Markdown. */
export function rewriteRawHtml(html: string, source: string): string {
  return html.replace(RAW_ATTR, (_, attr: string, quote: string, url: string) => {
    return `${attr}=${quote}${rewrite(url, source)}${quote}`;
  });
}

/**
 * Ajusta o HTML dos documentos do repositório para o site (plugin de hast do
 * Sätteri, o processador de Markdown do Astro):
 *
 * - o H1 vira o título da página, então sai do corpo; o cabeçalho centralizado
 *   do README (banner e badges) também, porque o site já tem os dois;
 * - links relativos apontam para a página do site ou para o GitHub, e as
 *   imagens do repositório são copiadas para `/repo/`;
 * - tabelas largas rolam dentro de um contêiner, não a página inteira.
 */
export const repoLinksPlugin = defineHastPlugin({
  name: "streamworks-repo-links",
  before(root, ctx) {
    if (!sourceOf(ctx.fileURL)) return;
    const start = root.children.findIndex(
      (n) => n.type === "element" || (n.type === "raw" && n.value.trim()),
    );
    const first = root.children[start];
    if (!first) return;
    if (first.type === "element" && first.tagName === "h1") {
      ctx.removeNode(first);
      return;
    }
    if (first.type !== "raw" || !CENTERED_BLOCK.test(first.value)) return;
    // O bloco centralizado chega em vários nós `raw` (um por parágrafo HTML):
    // remove todos até o que fecha o </div> ou </p>.
    const closing = /^\s*<div/i.test(first.value) ? "</div>" : "</p>";
    for (const node of root.children.slice(start)) {
      ctx.removeNode(node);
      if (node.type === "raw" && node.value.includes(closing)) break;
    }
  },
  element: {
    filter: ["a", "img", "table"],
    visit(node, ctx) {
      const source = sourceOf(ctx.fileURL);
      if (!source) return;
      if (node.tagName === "table") {
        ctx.wrapNode(node, { type: "element", tagName: "div", properties: { className: ["table-wrap"] }, children: [] });
        return;
      }
      const attr = node.tagName === "a" ? "href" : "src";
      const value = node.properties?.[attr];
      if (typeof value !== "string") return;
      const url = rewrite(value, source);
      if (url !== value) ctx.setProperty(node, attr, url);
      if (attr === "href" && /^https?:/.test(url)) ctx.setProperty(node, "rel", "noopener");
      if (node.tagName === "img") ctx.setProperty(node, "loading", "lazy");
    },
  },
  raw(node, ctx) {
    const source = sourceOf(ctx.fileURL);
    if (!source) return;
    const value = rewriteRawHtml(node.value, source);
    if (value !== node.value) ctx.setField(node, "value", value);
  },
});
