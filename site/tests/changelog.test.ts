import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { firstSentence, formatDate, isUserFacing, parseReleases, releaseAnchor } from "../src/lib/changelog.ts";

const SAMPLE = `# Changelog

## [Unreleased]

- Algo ainda sem versão.

## [1.2.0] - 2026-12-01

### Adicionado

- Identidade visual: media kit em \`assets/brand/\` (ícone, símbolo e banner) e o
  guia [marca](docs/reference/brand.md). Segunda frase que não entra.
  - Subitem que não vira destaque.
- **Hub**: página de playlists.
- Bancada do app Android: \`tools/android_bench.sh\` mede a abertura.
- Dependências na versão mais nova publicada.
- Cinema: ${"uma frase muito comprida ".repeat(10)}que não cabe no cartão.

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
    expect(releases[0].highlights).toEqual(["Hub: página de playlists"]);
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

  it("devolve null quando a frase não cabe, em vez de cortar no meio", () => {
    expect(firstSentence(`${"palavra ".repeat(40)}fim`, 50)).toBeNull();
    expect(firstSentence("Curta o bastante. Segunda frase longa demais para caber.", 20)).toBe("Curta o bastante");
  });

  it("tira os ids de tarefa entre parênteses", () => {
    expect(firstSentence("Motor de torrent no servidor (ADD-08), desligado. Depois.")).toBe("Motor de torrent no servidor, desligado");
  });

  it("remove crases sem par para não abrir código no meio do texto", () => {
    expect(firstSentence("usa `a e `b` no fim")).toBe("usa a e b no fim");
  });
});

describe("isUserFacing", () => {
  it("deixa de fora bancada, dependências, rotas e caminhos do repositório", () => {
    expect(isUserFacing("Bancada do app Android para o antes e depois")).toBe(false);
    expect(isUserFacing("Dependências e ferramentas na versão mais nova")).toBe(false);
    expect(isUserFacing("`/api/channel-groups/lookup` aceita `country`")).toBe(false);
    expect(isUserFacing("Pipeline: grava `data/raw/x.origin` ao lado")).toBe(false);
    expect(isUserFacing("Cinema no app Android: a capa mostra a inicial")).toBe(true);
    expect(isUserFacing("Busca do Hub: o título quebra em duas linhas")).toBe(true);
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
