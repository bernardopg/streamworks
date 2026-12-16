// StreamWorks — site público. Sem dependências: menu, busca, abas, cópia de
// código, sumário ativo e animações de entrada. A página funciona sem JS.

// Módulo: nada aqui vaza para o escopo global (o DOM já tem `escape`).
export {};

interface SearchDoc {
  title: string;
  section: string;
  url: string;
  headings: string[];
  text: string;
}

interface IndexedDoc extends SearchDoc {
  nTitle: string;
  nHead: string;
  nText: string;
}

const $ = <T extends Element = HTMLElement>(sel: string, el: ParentNode = document) =>
  el.querySelector<T>(sel);
const $$ = <T extends Element = HTMLElement>(sel: string, el: ParentNode = document) =>
  Array.from(el.querySelectorAll<T>(sel));

// ---- menu principal e navegação da documentação ---------------------------
function toggle(button: HTMLElement | null, target: HTMLElement | null): void {
  if (!button || !target) return;
  button.addEventListener("click", () => {
    const open = button.getAttribute("aria-expanded") !== "true";
    button.setAttribute("aria-expanded", String(open));
    target.classList.toggle("open", open);
  });
}
toggle($(".menu-toggle"), $("#mainnav"));
toggle($(".doc-nav-toggle"), $("#doc-nav-list"));
$$("#mainnav a").forEach((a) =>
  a.addEventListener("click", () => {
    $("#mainnav")?.classList.remove("open");
    $(".menu-toggle")?.setAttribute("aria-expanded", "false");
  }),
);

// ---- abas da galeria ------------------------------------------------------
$$("[data-gallery]").forEach((gallery) => {
  const tabs = $$('[role="tab"]', gallery);
  const select = (tab: HTMLElement) => {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls") ?? "");
      if (panel) panel.hidden = !on;
    });
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => select(tab));
    tab.addEventListener("keydown", (e) => {
      const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      const next = tabs[(i + step + tabs.length) % tabs.length];
      select(next);
      next.focus();
    });
  });
});

// ---- copiar blocos de código ----------------------------------------------
if (navigator.clipboard) {
  $$("pre").forEach((pre) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "copy";
    button.textContent = "Copiar";
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(pre.querySelector("code")?.innerText ?? pre.innerText);
        button.textContent = "Copiado";
      } catch {
        button.textContent = "Falhou";
      }
      setTimeout(() => (button.textContent = "Copiar"), 1600);
    });
    pre.appendChild(button);
  });
}

// ---- âncoras nos títulos dos documentos ------------------------------------
// Ficam no script (e não no HTML) para não entrarem no texto do título, que o
// Astro usa no sumário e na busca.
$$(".prose h2[id], .prose h3[id], .prose h4[id]").forEach((h) => {
  const a = document.createElement("a");
  a.className = "anchor";
  a.href = `#${h.id}`;
  a.textContent = "#";
  a.setAttribute("aria-label", "Link para esta seção");
  h.appendChild(a);
});

// ---- sumário: destaca a seção visível -------------------------------------
const tocLinks = $$<HTMLAnchorElement>(".doc-toc a");
if (tocLinks.length && "IntersectionObserver" in window) {
  const headings = $$(".prose h2[id], .prose h3[id]");
  const byId = new Map(tocLinks.map((a) => [decodeURIComponent(a.hash.slice(1)), a]));
  const seen = new Set<string>();
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((e) => (e.isIntersecting ? seen.add(e.target.id) : seen.delete(e.target.id)));
      const first = headings.find((h) => seen.has(h.id));
      if (!first) return;
      tocLinks.forEach((a) => a.classList.toggle("active", a === byId.get(first.id)));
    },
    { rootMargin: "-70px 0px -65% 0px" },
  );
  headings.forEach((h) => observer.observe(h));
}

// ---- animações de entrada -------------------------------------------------
const motion = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
if (motion && "IntersectionObserver" in window) {
  const io = new IntersectionObserver(
    (entries) =>
      entries.forEach((e) => {
        if (!e.isIntersecting) return;
        e.target.classList.add("in");
        io.unobserve(e.target);
      }),
    { rootMargin: "0px 0px -8% 0px" },
  );
  $$("[data-reveal]").forEach((el, i) => {
    el.classList.add("reveal", `delay-${i % 3}`);
    io.observe(el);
  });
  const shot = $(".hero-shot .frame");
  if (shot) io.observe(shot);
} else {
  $(".hero-shot .frame")?.classList.add("in");
}

// ---- busca na documentação ------------------------------------------------
const dialog = $("#search");
const input = $<HTMLInputElement>("#search-input");
const list = $("#search-results");
let index: IndexedDoc[] | null = null;
let active = -1;
let lastFocus: HTMLElement | null = null;

const normalize = (s: string) =>
  s
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase();
const escape = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const highlight = (text: string, terms: string[]) => {
  let out = escape(text);
  for (const t of terms) {
    if (t.length < 2) continue;
    const re = new RegExp(`(${t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi");
    out = out.replace(re, "<mark>$1</mark>");
  }
  return out;
};

async function load(): Promise<IndexedDoc[]> {
  if (index) return index;
  const res = await fetch("/search-index.json");
  const docs = (await res.json()) as SearchDoc[];
  index = docs.map((d) => ({
    ...d,
    nTitle: normalize(d.title),
    nHead: normalize(d.headings.join(" ")),
    nText: normalize(d.text),
  }));
  return index;
}

function snippet(doc: IndexedDoc, terms: string[]): string {
  const at = terms
    .map((t) => doc.nText.indexOf(t))
    .filter((i) => i >= 0)
    .sort((a, b) => a - b)[0];
  if (at === undefined) return doc.text.slice(0, 120);
  const start = Math.max(0, at - 40);
  return (start ? "…" : "") + doc.text.slice(start, start + 140);
}

function render(docs: IndexedDoc[], query: string): void {
  if (!list) return;
  active = -1;
  if (!query) {
    list.innerHTML = "";
    return;
  }
  const terms = normalize(query).split(/\s+/).filter(Boolean);
  const scored: { d: IndexedDoc; score: number }[] = [];
  for (const d of docs) {
    let score = 0;
    for (const t of terms) {
      const s = (d.nTitle.includes(t) ? 10 : 0) + (d.nHead.includes(t) ? 4 : 0) + (d.nText.includes(t) ? 1 : 0);
      if (!s) {
        score = 0;
        break;
      }
      score += s;
    }
    if (score) scored.push({ d, score });
  }
  scored.sort((a, b) => b.score - a.score);
  if (!scored.length) {
    list.innerHTML = `<li class="empty">Nada encontrado para “${escape(query)}”.</li>`;
    return;
  }
  list.innerHTML = scored
    .slice(0, 8)
    .map(
      ({ d }) =>
        `<li><a href="${d.url}"><small>${escape(d.section)}</small><strong>${highlight(d.title, terms)}</strong>` +
        `<span>${highlight(snippet(d, terms), terms)}</span></a></li>`,
    )
    .join("");
}

async function open(): Promise<void> {
  if (!dialog || !input || !list) return;
  lastFocus = document.activeElement as HTMLElement | null;
  dialog.hidden = false;
  document.body.classList.add("search-lock");
  input.focus();
  input.select();
  try {
    render(await load(), input.value.trim());
  } catch {
    list.innerHTML = '<li class="empty">Não foi possível carregar o índice de busca.</li>';
  }
}

function close(): void {
  if (!dialog || dialog.hidden) return;
  dialog.hidden = true;
  document.body.classList.remove("search-lock");
  lastFocus?.focus();
}

function move(step: number): void {
  if (!list) return;
  const links = $$("a", list);
  if (!links.length) return;
  active = (active + step + links.length) % links.length;
  links.forEach((a, i) => a.setAttribute("aria-selected", String(i === active)));
  links[active].scrollIntoView({ block: "nearest" });
}

$$("[data-search-open]").forEach((b) => b.addEventListener("click", open));
dialog?.addEventListener("click", (e) => {
  if (e.target === dialog) close();
});
input?.addEventListener("input", async () => render(await load(), input.value.trim()));
input?.addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") {
    e.preventDefault();
    move(1);
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    move(-1);
  } else if (e.key === "Enter" && list) {
    const target = $$<HTMLAnchorElement>("a", list)[Math.max(active, 0)];
    if (target) location.href = target.href;
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") close();
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName ?? "");
  if (!typing && (e.key === "/" || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k"))) {
    e.preventDefault();
    void open();
  }
});

// ---- imagem em tela cheia --------------------------------------------------
// No celular as capturas da vitrine e da galeria ficam pequenas demais para
// ler. Um toque abre a maior versão do srcset num <dialog>; no celular ela
// abre mais larga que a tela, e a pessoa rola para os lados.
function largestSource(img: HTMLImageElement): string {
  let best = img.currentSrc || img.src;
  let bestWidth = 0;
  for (const part of img.srcset.split(",")) {
    const [url, descriptor] = part.trim().split(/\s+/);
    const width = Number.parseInt(descriptor ?? "", 10);
    if (url && width > bestWidth) {
      best = url;
      bestWidth = width;
    }
  }
  return best;
}

const zoomables = $$<HTMLImageElement>("img[data-zoom]");
if (zoomables.length && typeof HTMLDialogElement === "function") {
  const dialog = document.createElement("dialog");
  dialog.className = "lightbox";
  dialog.setAttribute("aria-label", "Imagem em tela cheia");
  // A <img> grande só nasce no primeiro toque: sem src, ela contaria como imagem quebrada.
  dialog.innerHTML =
    '<div class="lightbox-scroll"></div><button type="button" class="lightbox-close" aria-label="Fechar">×</button>';
  document.body.append(dialog);
  const big = document.createElement("img");
  const close = () => dialog.close();
  $(".lightbox-close", dialog)?.addEventListener("click", close);
  big.addEventListener("click", (e) => {
    // No desktop a imagem inteira cabe: um clique fecha. No celular o toque é para rolar.
    if (window.matchMedia("(min-width: 861px)").matches) close();
    e.stopPropagation();
  });
  $(".lightbox-scroll", dialog)?.addEventListener("click", close);
  zoomables.forEach((img) => {
    img.tabIndex = 0;
    img.setAttribute("role", "button");
    img.setAttribute("aria-label", `${img.alt} (abrir em tela cheia)`);
    const open = () => {
      big.src = largestSource(img);
      if (!big.isConnected) $(".lightbox-scroll", dialog)?.append(big);
      big.alt = img.alt;
      big.classList.toggle("phone", img.dataset.zoom === "phone");
      dialog.showModal();
    };
    img.addEventListener("click", open);
    img.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open();
      }
    });
  });
}

// ---- changelog: abre as versões recolhidas quando o link aponta para lá ----
function openTarget(): void {
  const id = decodeURIComponent(location.hash.slice(1));
  const target = id ? document.getElementById(id) : null;
  const details = target?.closest("details");
  if (details && !details.open) {
    details.open = true;
    target!.scrollIntoView();
  }
}
openTarget();
window.addEventListener("hashchange", openTarget);
