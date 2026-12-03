import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { firstSentence, formatDate, parseReleases, releaseAnchor } from "../src/lib/changelog.ts";

const SAMPLE = `# Changelog

## [Unreleased]

- Algo ainda sem versão.

## [1.2.0] - 2026-12-01

### Adicionado

- Identidade visual: media kit em \`assets/brand/\` (ícone, símbolo e banner) e o
  guia [marca](docs/reference/brand.md). Segunda frase que não entra.
  - Subitem que não vira destaque.
- **Hub**: página de playlists.

## [1.1.0] - 2026-11-02

- Só um item.
`;

describe("parseReleases", () => {
  it("lê as releases datadas, ignorando Unreleased e subitens", () => {
    const releases = parseReleases(SAMPLE);
    expect(releases.map((r) => [r.version, r.date])).toEqual([
      ["1.2.0", "2026-12-01"],
      ["1.1.0", "2026-11-02"],
    ]);
    expect(releases[0].highlights).toEqual([
      "Identidade visual: media kit em `assets/brand/` (ícone, símbolo e banner) e o guia marca",
      "Hub: página de playlists",
    ]);
  });

  it("respeita os limites de releases e de destaques", () => {
    const [only] = parseReleases(SAMPLE, 1, 1);
    expect(only.highlights).toHaveLength(1);
  });

  it("falha quando não há release datada", () => {
    expect(() => parseReleases("# Changelog\n\n## [Unreleased]\n")).toThrow(/sem release/);
  });

  it("entende o CHANGELOG.md real do repositório", () => {
    const [latest] = parseReleases(readFileSync("../CHANGELOG.md", "utf8"), 1);
    expect(latest.version).toMatch(/^\d+\.\d+\.\d+$/);
    expect(latest.highlights.length).toBeGreaterThan(0);
    for (const h of latest.highlights) expect(h.length).toBeGreaterThan(20);
  });
});

describe("firstSentence", () => {
  it("dois-pontos não encerram a frase", () => {
    expect(firstSentence("Hub, Configurações: listas de itens. Depois.")).toBe("Hub, Configurações: listas de itens");
  });

  it("corta textos longos numa palavra inteira", () => {
    const out = firstSentence(`${"palavra ".repeat(40)}fim`, 50);
    expect(out.endsWith("…")).toBe(true);
    expect(out.length).toBeLessThanOrEqual(51);
  });

  it("remove crases sem par para não abrir código no meio do texto", () => {
    expect(firstSentence("usa `a e `b` no fim")).toBe("usa a e b no fim");
  });
});

describe("formatação", () => {
  it("data por extenso em pt-BR", () => {
    expect(formatDate("2026-12-01")).toBe("1 dez 2026");
  });

  it("âncora igual à gerada para o título da release", () => {
    expect(releaseAnchor({ version: "1.20.0", date: "2026-12-01", highlights: [] })).toBe("1200---2026-12-01");
  });
});
