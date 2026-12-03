import path from "node:path";
import { pathToFileURL } from "node:url";
import { markdownToHtml } from "satteri";
import { describe, expect, it } from "vitest";
import { repoLinksPlugin, rewriteRawHtml } from "../src/lib/repo-links-plugin.ts";
import { REPO_ROOT } from "../src/lib/repo.ts";

async function render(markdown: string, source = "docs/architecture/overview.md"): Promise<string> {
  const { html } = await markdownToHtml(markdown, {
    hastPlugins: [repoLinksPlugin],
    fileURL: pathToFileURL(path.join(REPO_ROOT, source)),
    features: { gfm: true },
  });
  return html;
}

describe("repoLinksPlugin", () => {
  it("tira o H1, que vira o título da página", async () => {
    const html = await render("# Título\n\nTexto.\n\n## Seção\n");
    expect(html).not.toContain("<h1");
    expect(html).toContain("<h2");
  });

  it("tira o cabeçalho centralizado do README inteiro", async () => {
    const md = '<div align="center">\n\n<img src="assets/brand/png/readme-banner.png" alt="b" />\n\n<p>badges</p>\n\n</div>\n\nTexto que fica.\n';
    const html = await render(md, "README.md");
    expect(html).not.toMatch(/readme-banner|badges|<\/div>/);
    expect(html).toContain("Texto que fica.");
  });

  it("reescreve links de documentos e envolve tabelas", async () => {
    const html = await render("Veja [o Hub](../platforms/hub.md#player).\n\n| a | b |\n| - | - |\n| 1 | 2 |\n");
    expect(html).toContain('href="/docs/hub/#player"');
    expect(html).toMatch(/<div class="table-wrap"><table>/);
  });

  it("não mexe em Markdown de fora do repositório", async () => {
    const { html } = await markdownToHtml("# T\n\n[a](x.md)\n", {
      hastPlugins: [repoLinksPlugin],
      fileURL: pathToFileURL("/tmp/fora.md"),
    });
    expect(html).toContain("<h1");
    expect(html).toContain('href="x.md"');
  });
});

describe("rewriteRawHtml", () => {
  it("reescreve src e href dentro de HTML cru", () => {
    const out = rewriteRawHtml('<a href="CHANGELOG.md"><img src="docs/assets/screenshots/control-room-visao.png"></a>', "README.md");
    expect(out).toBe('<a href="/docs/changelog/"><img src="/repo/docs/assets/screenshots/control-room-visao.png"></a>');
  });
});
