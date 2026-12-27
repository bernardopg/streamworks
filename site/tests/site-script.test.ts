import type { JSDOM } from "jsdom";
import { afterEach, describe, expect, it, vi } from "vitest";
import DocsIndex from "../src/pages/docs/index.astro";
import Index from "../src/pages/index.astro";
import { renderDoc, renderPage } from "./render.ts";

/** O script roda sobre o HTML que as páginas geram, não sobre uma cópia dele. */

class FakeObserver {
  static all: FakeObserver[] = [];
  watched = new Set<Element>();
  constructor(private callback: (entries: { target: Element; isIntersecting: boolean }[]) => void) {
    FakeObserver.all.push(this);
  }
  observe(element: Element): void {
    this.watched.add(element);
  }
  unobserve(element: Element): void {
    this.watched.delete(element);
  }
  static show(target: Element, isIntersecting = true): void {
    for (const observer of FakeObserver.all) {
      if (observer.watched.has(target)) observer.callback([{ target, isIntersecting }]);
    }
  }
}

interface Options {
  reducedMotion?: boolean;
  desktop?: boolean;
  observer?: boolean;
  clipboard?: { writeText: (text: string) => Promise<void> };
  fetch?: () => Promise<unknown>;
  hash?: string;
}

const scrolled = vi.fn();

async function run(page: JSDOM, options: Options = {}) {
  const { window } = page;
  const { document } = window;
  FakeObserver.all = [];
  scrolled.mockClear();
  window.Element.prototype.scrollIntoView = function (this: Element) {
    scrolled(this);
  };
  // O jsdom não abre <dialog> modal.
  window.HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  window.HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  window.matchMedia = ((query: string) => ({
    matches: query.includes("reduced-motion") ? !!options.reducedMotion : options.desktop !== false,
  })) as unknown as typeof window.matchMedia;
  if (options.observer !== false) Object.assign(window, { IntersectionObserver: FakeObserver });
  const location = { hash: options.hash ?? "", href: "" };
  const globals = {
    window,
    document,
    location,
    navigator: { clipboard: options.clipboard },
    IntersectionObserver: FakeObserver,
    HTMLDialogElement: window.HTMLDialogElement,
    fetch: options.fetch ?? vi.fn(async () => ({ json: async () => INDEX })),
  };
  for (const [name, value] of Object.entries(globals)) vi.stubGlobal(name, value);
  vi.resetModules();
  await import("../src/scripts/site.ts");
  return {
    window,
    document,
    location,
    get: <T extends HTMLElement = HTMLElement>(selector: string): T => {
      const found = document.querySelector<T>(selector);
      if (!found) throw new Error(`não achei ${selector}`);
      return found;
    },
    all: <T extends HTMLElement = HTMLElement>(selector: string) => [...document.querySelectorAll<T>(selector)],
    key: (target: EventTarget, key: string, init: KeyboardEventInit = {}) => {
      const event = new window.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init });
      target.dispatchEvent(event);
      return event;
    },
  };
}

const INDEX = [
  { title: "Playback e fallbacks", section: "Comece aqui", url: "/docs/playback/", headings: ["Transcodificação"], text: "Quando a fonte cai, o player troca de fonte." },
  { title: "Hub desktop", section: "Plataformas", url: "/docs/hub/", headings: ["Instalação"], text: `${"Introdução longa. ".repeat(6)}O playback usa hls.js & <video>.` },
  { title: "Kodi", section: "Plataformas", url: "/docs/kodi/", headings: ["Lista"], text: "Abra a lista no Kodi." },
];

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("menu e galeria", () => {
  it("o menu abre, fecha e recolhe ao escolher um link", async () => {
    const page = await run(await renderPage(Index));
    const [button, nav] = [page.get(".menu-toggle"), page.get("#mainnav")];
    const state = () => [button.getAttribute("aria-expanded"), nav.classList.contains("open")];
    button.click();
    expect(state()).toEqual(["true", true]);
    button.click();
    expect(state()).toEqual(["false", false]);
    button.click();
    page.get("#mainnav a").click();
    expect(state()).toEqual(["false", false]);
  });

  it("clique e setas trocam a aba, o painel e o foco, dando a volta", async () => {
    const page = await run(await renderPage(Index));
    const tabs = page.all('[data-gallery] [role="tab"]');
    const selected = () => tabs.findIndex((tab) => tab.getAttribute("aria-selected") === "true");
    const visible = () => tabs.findIndex((tab) => !page.get(`#${tab.getAttribute("aria-controls")}`).hidden);
    tabs[2].click();
    expect([selected(), visible()]).toEqual([2, 2]);
    page.key(tabs[2], "ArrowRight");
    expect([selected(), visible(), page.document.activeElement]).toEqual([3, 3, tabs[3]]);
    page.key(tabs[0], "ArrowLeft");
    expect(selected()).toBe(tabs.length - 1);
    page.key(tabs[0], "a");
    expect(selected()).toBe(tabs.length - 1);
    expect(tabs.map((tab) => tab.tabIndex).filter((index) => index === 0)).toHaveLength(1);
  });
});

describe("documento", () => {
  it("copia o bloco de código e avisa quando falha", async () => {
    vi.useFakeTimers();
    const writeText = vi.fn(async (_text: string) => {});
    const page = await run(await renderDoc("docker"), { clipboard: { writeText } });
    const [button, pre] = [page.get("pre .copy"), page.get("pre")];
    // O jsdom não calcula innerText.
    pre.querySelector("code")!.innerText = "docker compose up -d";
    button.click();
    await vi.waitFor(() => expect(button.textContent).toBe("Copiado"));
    expect(writeText).toHaveBeenCalledWith("docker compose up -d");
    vi.advanceTimersByTime(1600);
    expect(button.textContent).toBe("Copiar");
    writeText.mockRejectedValueOnce(new Error("negado"));
    button.click();
    await vi.waitFor(() => expect(button.textContent).toBe("Falhou"));
  });

  it("sem área de transferência não oferece o botão", async () => {
    const page = await run(await renderDoc("docker"));
    expect(page.all("pre").length).toBeGreaterThan(0);
    expect(page.all("pre .copy")).toHaveLength(0);
  });

  it("dá âncora aos títulos e destaca no sumário o primeiro visível", async () => {
    const page = await run(await renderDoc("playback"));
    const headings = page.all(".prose h2[id], .prose h3[id]");
    const active = () => page.all(".doc-toc a.active").map((a) => decodeURIComponent(a.getAttribute("href")!));
    expect(page.get<HTMLAnchorElement>(".prose h2 .anchor").getAttribute("href")).toBe(`#${headings[0].id}`);
    FakeObserver.show(headings[1]);
    expect(active()).toEqual([`#${headings[1].id}`]);
    FakeObserver.show(headings[0]);
    expect(active()).toEqual([`#${headings[0].id}`]);
    FakeObserver.show(headings[0], false);
    expect(active()).toEqual([`#${headings[1].id}`]);
    // Entre duas seções, a última lida continua marcada.
    FakeObserver.show(headings[1], false);
    expect(active()).toEqual([`#${headings[1].id}`]);
  });

  it("o link para uma versão antiga abre o changelog recolhido", async () => {
    const rendered = await renderDoc("changelog");
    const old = rendered.window.document.querySelector("details.changelog-older h2[id]")!.id;
    const page = await run(rendered, { hash: `#${encodeURIComponent(old)}` });
    const details = page.get<HTMLDetailsElement>("details.changelog-older");
    expect(details.open).toBe(true);
    expect(scrolled).toHaveBeenCalledWith(page.document.getElementById(old));

    details.open = false;
    page.location.hash = "#nao-existe";
    page.window.dispatchEvent(new page.window.Event("hashchange"));
    expect(details.open).toBe(false);
    page.location.hash = `#${old}`;
    page.window.dispatchEvent(new page.window.Event("hashchange"));
    expect(details.open).toBe(true);
  });
});

describe("animações de entrada", () => {
  it("revela cada bloco uma vez, quando entra na tela", async () => {
    const page = await run(await renderPage(Index));
    const block = page.get("[data-reveal]");
    expect([block.classList.contains("reveal"), block.classList.contains("in")]).toEqual([true, false]);
    FakeObserver.show(block, false);
    expect(block.classList.contains("in")).toBe(false);
    FakeObserver.show(block);
    expect(block.classList.contains("in")).toBe(true);
    expect(FakeObserver.all.some((observer) => observer.watched.has(block))).toBe(false);
  });

  it.each([{ reducedMotion: true }, { observer: false }])("com %o nada fica escondido", async (options) => {
    const page = await run(await renderPage(Index), options);
    expect(page.all(".reveal")).toHaveLength(0);
  });
});

describe("busca", () => {
  const typed = async (page: Awaited<ReturnType<typeof run>>, value: string) => {
    const input = page.get<HTMLInputElement>("#search-input");
    input.value = value;
    input.dispatchEvent(new page.window.Event("input"));
    await vi.waitFor(() => expect(page.get("#search-results").childElementCount).toBeGreaterThan(0));
    return page.all<HTMLAnchorElement>("#search-results a");
  };

  it("abre pelo botão e pelo teclado, fecha com Esc ou clique fora e devolve o foco", async () => {
    const page = await run(await renderPage(DocsIndex, "/docs/"));
    const [dialog, opener] = [page.get("#search"), page.get(".search-hero")];
    opener.focus();
    opener.click();
    expect([dialog.hidden, page.document.activeElement?.id]).toEqual([false, "search-input"]);
    // Dentro do campo, "/" é texto.
    expect(page.key(page.get("#search-input"), "/").defaultPrevented).toBe(false);
    page.key(page.document, "Escape");
    expect([dialog.hidden, page.document.activeElement]).toEqual([true, opener]);
    expect(page.document.body.classList.contains("search-lock")).toBe(false);

    for (const [key, init] of [["/", {}], ["k", { ctrlKey: true }], ["K", { metaKey: true }]] as const) {
      expect(page.key(page.document, key, init).defaultPrevented).toBe(true);
      expect(dialog.hidden, key).toBe(false);
      page.get(".search-panel").click();
      expect(dialog.hidden).toBe(false);
      dialog.click();
      expect(dialog.hidden).toBe(true);
    }
    expect(page.key(page.document, "k").defaultPrevented).toBe(false);
    expect(dialog.hidden).toBe(true);
  });

  it("põe o título na frente do texto, ignora acento e baixa o índice uma vez", async () => {
    const fetch = vi.fn(async () => ({ json: async () => INDEX }));
    const page = await run(await renderPage(DocsIndex, "/docs/"), { fetch });
    const found = await typed(page, "playback");
    expect(found.map((a) => a.getAttribute("href"))).toEqual(["/docs/playback/", "/docs/hub/"]);
    expect(found[0].querySelector("mark")?.textContent).toBe("Playback");
    // O trecho começa perto do termo e escapa o que vem do documento.
    const excerpt = found[1].querySelector("span")!;
    expect(excerpt.textContent).toMatch(/^….*O playback usa hls\.js & <video>\.$/);
    expect(excerpt.querySelector("video")).toBeNull();
    expect((await typed(page, "transcodificacao")).map((a) => a.getAttribute("href"))).toEqual(["/docs/playback/"]);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("exige todas as palavras, avisa quando não acha e limpa com o campo vazio", async () => {
    const page = await run(await renderPage(DocsIndex, "/docs/"));
    expect(await typed(page, "kodi playback")).toHaveLength(0);
    expect(await typed(page, "<b>nada</b>")).toHaveLength(0);
    expect(page.get("#search-results .empty").textContent).toBe("Nada encontrado para “<b>nada</b>”.");
    const input = page.get<HTMLInputElement>("#search-input");
    input.value = " ";
    input.dispatchEvent(new page.window.Event("input"));
    await vi.waitFor(() => expect(page.get("#search-results").childElementCount).toBe(0));
  });

  it("as setas escolhem o resultado e Enter abre", async () => {
    const page = await run(await renderPage(DocsIndex, "/docs/"));
    const input = page.get("#search-input");
    page.key(input, "ArrowDown");
    page.key(input, "Enter");
    expect(page.location.href).toBe("");
    const found = await typed(page, "playback");
    const selected = () => found.findIndex((a) => a.getAttribute("aria-selected") === "true");
    expect(page.key(input, "ArrowDown").defaultPrevented).toBe(true);
    page.key(input, "ArrowDown");
    expect(selected()).toBe(1);
    page.key(input, "ArrowDown");
    expect(selected()).toBe(0);
    page.key(input, "ArrowUp");
    expect([selected(), scrolled.mock.lastCall?.[0]]).toEqual([1, found[1]]);
    page.key(input, "Enter");
    expect(page.location.href).toBe("https://site.example/docs/hub/");
  });

  it("avisa quando o índice não carrega", async () => {
    const page = await run(await renderPage(DocsIndex, "/docs/"), { fetch: async () => Promise.reject(new Error("rede")) });
    page.get(".search-hero").click();
    await vi.waitFor(() =>
      expect(page.get("#search-results").textContent).toBe("Não foi possível carregar o índice de busca."),
    );
  });
});

describe("imagem em tela cheia", () => {
  it("abre a maior versão pelo toque ou pelo teclado e fecha", async () => {
    const page = await run(await renderPage(Index));
    const image = page.get<HTMLImageElement>("img[data-zoom]");
    const dialog = page.get<HTMLDialogElement>("dialog.lightbox");
    expect([image.getAttribute("role"), image.tabIndex]).toEqual(["button", 0]);
    expect(dialog.querySelector("img")).toBeNull();
    image.srcset = "https://site.example/p.webp 800w, https://site.example/g.webp 1600w, https://site.example/m.webp 1200w";
    image.click();
    const big = page.get<HTMLImageElement>("dialog.lightbox img");
    expect([dialog.open, big.src, big.alt]).toEqual([true, "https://site.example/g.webp", image.alt]);
    big.click();
    expect(dialog.open).toBe(false);
    for (const key of ["Enter", " "]) {
      expect(page.key(image, key).defaultPrevented).toBe(true);
      expect(dialog.open).toBe(true);
      page.get(".lightbox-close").click();
      expect(dialog.open).toBe(false);
    }
    page.key(image, "a");
    expect(dialog.open).toBe(false);
    expect(page.all("dialog.lightbox img")).toHaveLength(1);
  });

  it("no celular o toque na imagem não fecha, só o toque em volta", async () => {
    const page = await run(await renderPage(Index), { desktop: false });
    const dialog = page.get<HTMLDialogElement>("dialog.lightbox");
    page.get('img[data-zoom="phone"]').click();
    const big = page.get("dialog.lightbox img");
    expect(big.classList.contains("phone")).toBe(true);
    big.click();
    expect(dialog.open).toBe(true);
    page.get(".lightbox-scroll").click();
    expect(dialog.open).toBe(false);
  });

  it("sem srcset usa a própria imagem", async () => {
    const page = await run(await renderPage(Index));
    const image = page.get<HTMLImageElement>("img[data-zoom]");
    image.srcset = "";
    image.click();
    expect(page.get<HTMLImageElement>("dialog.lightbox img").src).toBe(image.src);
  });
});
