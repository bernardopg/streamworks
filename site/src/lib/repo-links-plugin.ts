import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineHastPlugin } from "satteri";
import { rewriteLink } from "./links.ts";
import { REPO_ROOT, repoKind } from "./repo.ts";

const RAW_ATTR = /\b(href|src)=(["'])(.*?)\2/g;
const EXTERNAL_BADGE = /^https:\/\/img\.shields\.io\//;
/** "1.25.1 - 2026-12-15": o colchete some quando a versão é link de referência. */
const RELEASE_HEADING = /^\[?\d+\.\d+\.\d+\]?\s+-\s+\d{4}-\d{2}-\d{2}/;
/** Releases do changelog abertas na página; as anteriores ficam recolhidas. */
export const CHANGELOG_OPEN_RELEASES = 3;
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

type Root = Parameters<NonNullable<Parameters<typeof defineHastPlugin>[0]["before"]>>[0];
type Ctx = Parameters<NonNullable<Parameters<typeof defineHastPlugin>[0]["before"]>>[1];
type Child = Root["children"][number];

/** Parágrafo feito só de badges do shields.io (links com uma imagem cada). */
function isBadgeRow(node: Child): boolean {
  if (node.type !== "element" || node.tagName !== "p") return false;
  let badges = 0;
  for (const child of node.children) {
    if (child.type === "text" && !child.value.trim()) continue;
    if (child.type !== "element" || child.tagName !== "a") return false;
    const imgs = child.children.filter((c) => c.type === "element");
    const img = imgs[0];
    if (imgs.length !== 1 || img.type !== "element" || img.tagName !== "img") return false;
    if (!EXTERNAL_BADGE.test(String(img.properties?.src ?? ""))) return false;
    badges += 1;
  }
  return badges > 0;
}

/**
 * A CSP do site só aceita imagens do próprio domínio, e um badge externo
 * também contaria a visita a terceiros: a linha de badges sai do site. Os
 * números continuam no texto do documento (a tabela do COVERAGE.md).
 */
function dropExternalBadges(root: Root, ctx: Ctx): void {
  for (const node of root.children) if (isBadgeRow(node)) ctx.removeNode(node);
}

/**
 * O changelog inteiro passava de 170 mil pixels no celular. As últimas
 * releases ficam abertas e o resto entra num único `<details>`; o script do
 * site o abre quando o endereço aponta para uma release lá dentro.
 */
function collapseOldReleases(root: Root, ctx: Ctx): void {
  const releases = root.children.filter(
    (n) => n.type === "element" && n.tagName === "h2" && RELEASE_HEADING.test(ctx.textContent(n).trim()),
  );
  const firstOld = releases[CHANGELOG_OPEN_RELEASES];
  if (!firstOld) return;
  const older = releases.length - CHANGELOG_OPEN_RELEASES;
  ctx.insertBefore(firstOld, {
    type: "raw",
    value: `<details class="changelog-older"><summary>Versões anteriores (${older})</summary>`,
  });
  ctx.appendChild(root, { type: "raw", value: "</details>" });
}

/**
 * Ajusta o HTML dos documentos do repositório para o site (plugin de hast do
 * Sätteri, o processador de Markdown do Astro):
 *
 * - o H1 vira o título da página, então sai do corpo; o cabeçalho centralizado
 *   do README (banner e badges) também, porque o site já tem os dois;
 * - links relativos apontam para a página do site ou para o GitHub, e as
 *   imagens do repositório são copiadas para `/repo/`;
 * - tabelas largas rolam dentro de um contêiner, não a página inteira;
 * - badges do shields.io saem, e o changelog recolhe as releases antigas.
 */
export const repoLinksPlugin = defineHastPlugin({
  name: "streamworks-repo-links",
  before(root, ctx) {
    const source = sourceOf(ctx.fileURL);
    if (!source) return;
    dropExternalBadges(root, ctx);
    if (source === "CHANGELOG.md") collapseOldReleases(root, ctx);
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
