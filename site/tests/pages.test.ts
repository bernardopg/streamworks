import type { JSDOM } from "jsdom";
import { describe, expect, it } from "vitest";
import { docs, docUrl, navigation } from "../src/lib/navigation.ts";
import NotFound from "../src/pages/404.astro";
import * as docPage from "../src/pages/docs/[slug].astro";
import DocsIndex from "../src/pages/docs/index.astro";
import Index from "../src/pages/index.astro";
import { GET } from "../src/pages/search-index.json.ts";
import { renderDoc, renderPage } from "./render.ts";

const all = (page: JSDOM, selector: string) => [...page.window.document.querySelectorAll(selector)];
const one = (page: JSDOM, selector: string) => {
  const found = all(page, selector);
  expect(found, selector).toHaveLength(1);
  return found[0];
};
const text = (element: Element) => element.textContent?.replace(/\s+/g, " ").trim();

describe("página inicial", () => {
  it("orienta a instalação Samsung nas plataformas e nos downloads", async () => {
    const page = await renderPage(Index);
    const href = 'a[href="/docs/samsung-tizen/"]';
    expect(text(one(page, "#plataformas " + href))).toContain("Preparar a TV");
    expect(text(one(page, "#baixar " + href))).toContain("instalação de teste");
    expect(docs.find((doc) => doc.slug === "samsung-tizen")?.source).toBe("docs/platforms/samsung-tizen.md");
  });

  it("mostra a versão atual e oferece os arquivos dela", async () => {
    const page = await renderPage(Index);
    const version = text(one(page, ".pill-release .mono"))!;
    expect(version).toMatch(/^v\d+\.\d+\.\d+$/);
    expect(one(page, ".pill-release").getAttribute("href")).toMatch(/^\/docs\/changelog\/#/);
    expect(text(one(page, ".footer-version"))).toContain(version);
    const files = all(page, `a[href*="/releases/download/${version}/"]`).map((a) => a.getAttribute("href"));
    expect(files.some((href) => href?.endsWith(".AppImage"))).toBe(true);
    expect(files.some((href) => href?.endsWith(".apk"))).toBe(true);
  });

  it("liga cada aba da galeria ao painel dela, com só o primeiro visível", async () => {
    const page = await renderPage(Index);
    const tabs = all(page, '[data-gallery] [role="tab"]');
    expect(tabs.length).toBeGreaterThan(1);
    const panels = tabs.map((tab) => one(page, `#${tab.getAttribute("aria-controls")}`));
    expect(panels.map((panel) => panel.hasAttribute("hidden"))).toEqual(tabs.map((_, i) => i > 0));
    panels.forEach((panel, i) => expect(panel.getAttribute("aria-labelledby")).toBe(tabs[i].id));
  });

  it("descreve toda imagem que abre em tela cheia", async () => {
    const page = await renderPage(Index);
    const images = all(page, "img[data-zoom]");
    expect(images.length).toBeGreaterThan(0);
    for (const image of images) expect(image.getAttribute("alt")?.length).toBeGreaterThan(20);
  });
});

describe("documentação", () => {
  it("gera uma página por documento da navegação", async () => {
    const paths = await docPage.getStaticPaths();
    expect(paths.map((item) => item.params.slug).sort()).toEqual(docs.map((doc) => doc.slug).sort());
  });

  it("monta trilha, sumário, vizinhos e link de edição", async () => {
    const page = await renderDoc("playback");
    expect(text(one(page, "article h1"))).toBe("Playback e fallbacks");
    expect(text(one(page, ".crumbs"))).toContain("Comece aqui");
    expect(one(page, ".doc-nav [aria-current]").getAttribute("href")).toBe("/docs/playback/");
    expect(one(page, ".pager .prev").getAttribute("href")).toBe("/docs/arquitetura/");
    expect(one(page, ".pager .next").getAttribute("href")).toBe("/docs/hub/");
    expect(one(page, ".edit").getAttribute("href")).toMatch(/\/edit\/main\/docs\/architecture\/playback\.md$/);
    const targets = all(page, ".doc-toc a").map((a) => decodeURIComponent(a.getAttribute("href")!.slice(1)));
    expect(targets.length).toBeGreaterThan(2);
    for (const id of targets) expect(page.window.document.getElementById(id), id).not.toBeNull();
  });

  it("a primeira página não tem anterior e a última não tem próxima", async () => {
    const [first, last] = [await renderDoc(docs[0].slug), await renderDoc(docs[docs.length - 1].slug)];
    expect([all(first, ".pager .prev").length, all(first, ".pager .next").length]).toEqual([0, 1]);
    expect([all(last, ".pager .prev").length, all(last, ".pager .next").length]).toEqual([1, 0]);
  });

  it("marca Novidades no changelog e Documentação no resto", async () => {
    const current = async (slug: string) => text(one(await renderDoc(slug), ".mainnav [aria-current]"));
    expect(await current("changelog")).toBe("Novidades");
    expect(await current("hub")).toBe("Documentação");
  });

  it("o índice lista todas as seções e documentos", async () => {
    const page = await renderPage(DocsIndex, "/docs/");
    expect(all(page, ".doc-card h2").map(text)).toEqual(navigation.map((group) => group.section));
    expect(all(page, ".doc-card a").map((a) => a.getAttribute("href"))).toEqual(docs.map((doc) => docUrl(doc.slug)));
  });
});

describe("moldura das páginas", () => {
  it("o endereço canônico usa a origem do site e o caminho da página", async () => {
    const page = await renderPage(DocsIndex, "/docs/?utm_source=x");
    expect(one(page, 'link[rel="canonical"]').getAttribute("href")).toBe("https://site.example/docs/");
    expect(one(page, 'meta[property="og:image"]').getAttribute("content")).toMatch(/^https:\/\/site\.example\//);
  });

  it("a página de erro leva de volta ao início e à documentação", async () => {
    const page = await renderPage(NotFound, "/nao-existe/");
    expect(all(page, ".notfound a").map((a) => a.getAttribute("href"))).toEqual(["/", "/docs/"]);
  });
});

describe("índice da busca", () => {
  it("traz título, seção, endereço, títulos internos e texto de cada documento", async () => {
    const response = await (GET as () => Promise<Response>)();
    expect(response.headers.get("Content-Type")).toBe("application/json");
    const index = (await response.json()) as { url: string; section: string; headings: string[]; text: string }[];
    expect(index.map((doc) => doc.url).sort()).toEqual(docs.map((doc) => docUrl(doc.slug)).sort());
    const playback = index.find((doc) => doc.url === "/docs/playback/")!;
    expect(playback.section).toBe("Comece aqui");
    expect(playback.headings.length).toBeGreaterThan(2);
    expect(playback.text.length).toBeGreaterThan(500);
    for (const doc of index) expect(doc.text.length).toBeLessThanOrEqual(20_000);
  });
});
