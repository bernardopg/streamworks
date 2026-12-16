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

  it("tira a linha de badges do shields.io e mantém o resto", async () => {
    const md = "[![A](https://img.shields.io/endpoint?url=x)](https://example.org/)\n[![B](https://img.shields.io/endpoint?url=y)](https://example.org/)\n\nTexto [com link](https://example.org/).\n";
    const html = await render(md, "COVERAGE.md");
    expect(html).not.toContain("img.shields.io");
    expect(html).toContain("Texto");
  });

  it("recolhe as releases antigas do changelog num details", async () => {
    const versions = ["1.5.0", "1.4.0", "1.3.0", "1.2.0", "1.1.0"];
    const md = `# Changelog\n\n## [Não lançado]\n\n- x\n\n${versions.map((v) => `## [${v}] - 2026-12-01\n\n- item ${v}\n`).join("\n")}`;
    const html = await render(md, "CHANGELOG.md");
    const open = html.indexOf('<details class="changelog-older"><summary>Versões anteriores (2)</summary>');
    expect(open).toBeGreaterThan(html.indexOf("[1.3.0]"));
    expect(open).toBeLessThan(html.indexOf("[1.2.0]"));
    expect(html.trimEnd().endsWith("</details>")).toBe(true);
  });

  it("reconhece a versão escrita como link de referência", async () => {
    const versions = ["1.4.0", "1.3.0", "1.2.0", "1.1.0"];
    const refs = versions.map((v) => `[${v}]: https://example.org/v${v}`).join("\n");
    const md = `# C\n\n${versions.map((v) => `## [${v}] - 2026-12-01\n\n- item\n`).join("\n")}\n${refs}\n`;
    const html = await render(md, "CHANGELOG.md");
    expect(html).toContain("Versões anteriores (1)");
  });

  it("changelog curto fica todo aberto", async () => {
    const html = await render("# C\n\n## [1.0.0] - 2026-12-01\n\n- a\n", "CHANGELOG.md");
    expect(html).not.toContain("<details");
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
