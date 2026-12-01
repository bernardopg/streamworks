/* StreamWorks — control room (página raiz da control-room)
 *
 * Lê o payload base64 embutido em <script id="payload"> (resumo do run,
 * fontes, perfis e histórico) e, quando a página é servida pela control-room,
 * busca a biblioteca e as playlists nas APIs: /api/channels, /api/categories
 * e /api/playlists. Aberto como arquivo, usa a amostra de canais do payload.
 *
 * O player tenta HLS.js pelo relay /hls-proxy e cai para o vídeo nativo;
 * mpv e Kodi só aparecem quando o servidor os oferece (desktop), conforme
 * docs/architecture/playback.md.
 */
(function () {
  "use strict";

  const payloadEl = document.getElementById("payload");
  const data = decodePayload(payloadEl ? payloadEl.textContent : "");

  function decodePayload(text) {
    try {
      const bytes = Uint8Array.from(atob(String(text).trim()), (c) =>
        c.charCodeAt(0),
      );
      return JSON.parse(new TextDecoder().decode(bytes));
    } catch {
      return {};
    }
  }

  data.metrics = data.metrics || {};
  data.validation = data.validation || {};
  data.performance = data.performance || {};
  data.source_health = data.source_health || {};
  data.profiles = Array.isArray(data.profiles) ? data.profiles : [];
  data.ranking = Array.isArray(data.ranking) ? data.ranking : [];
  data.fetch = Array.isArray(data.fetch) ? data.fetch : [];
  data.history = Array.isArray(data.history) ? data.history : [];
  data.entries = Array.isArray(data.entries) ? data.entries : [];
  data.library = data.library || {};

  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "streamworks-control-room-v2";
  const SECTIONS = [
    "visao",
    "canais",
    "playlists",
    "fontes",
    "performance",
    "historico",
  ];
  // Hashes antigos continuam abrindo a seção equivalente.
  const SECTION_ALIASES = {
    controle: "canais",
    search: "canais",
    player: "canais",
    library: "canais",
  };
  const PAGE_SIZE = 60;
  const FETCH_PAGE = 200;

  // --- Formatação ----------------------------------------------------------
  const nf = new Intl.NumberFormat("pt-BR");
  const pf = new Intl.NumberFormat("pt-BR", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });

  function num(value) {
    // Number(null) e Number("") dão 0; aqui ausente continua ausente.
    if (value == null || value === "") return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function fmtInt(value) {
    const n = num(value);
    return n == null ? "—" : nf.format(Math.round(n));
  }

  function fmtPct(value) {
    const n = num(value);
    return n == null ? "—" : `${pf.format(n)}%`;
  }

  function fmtSigned(value, suffix = "") {
    const n = num(value);
    if (n == null) return "—";
    return `${n > 0 ? "+" : n < 0 ? "−" : ""}${pf.format(Math.abs(n))}${suffix}`;
  }

  function fmtSignedInt(value) {
    const n = num(value);
    if (n == null) return "—";
    return `${n > 0 ? "+" : n < 0 ? "−" : ""}${nf.format(Math.abs(Math.round(n)))}`;
  }

  function fmtDuration(seconds) {
    const s = num(seconds);
    if (s == null) return "—";
    if (s < 60) return `${Math.round(s)} s`;
    const minutes = Math.round(s / 60);
    if (minutes < 60) return `${minutes} min`;
    const h = Math.floor(minutes / 60);
    const m = minutes % 60;
    return `${h}h${String(m).padStart(2, "0")}`;
  }

  function parseDate(value) {
    if (!value) return null;
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  function fmtDateTime(value) {
    const d = parseDate(value);
    if (!d) return value ? String(value) : "—";
    return d.toLocaleString("pt-BR", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function fmtShortDate(value) {
    const d = parseDate(value);
    if (!d) return value ? String(value) : "";
    return d.toLocaleString("pt-BR", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function plural(n, one, many) {
    return `${fmtInt(n)} ${Number(n) === 1 ? one : many}`;
  }

  function normalizeText(value) {
    return String(value ?? "")
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase();
  }

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value == null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "dataset") Object.assign(node.dataset, value);
      else if (key.startsWith("on") && typeof value === "function")
        node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const child of [].concat(children)) {
      if (child == null || child === false) continue;
      node.append(child instanceof Node ? child : String(child));
    }
    return node;
  }

  function loadState() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}") || {};
    } catch {
      return {};
    }
  }

  const saved = loadState();

  function saveState(patch) {
    Object.assign(saved, patch);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(saved));
    } catch {
      // Sem localStorage (arquivo local estrito ou modo privado): segue sem salvar.
    }
  }

  let toastTimer = 0;
  function toast(message) {
    const node = $("toast");
    node.textContent = message;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      node.hidden = true;
    }, 2600);
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Clipboard API exige contexto seguro; HTTP na LAN cai aqui.
      const area = el("textarea", { class: "sr-only", readonly: true });
      area.value = text;
      document.body.append(area);
      area.select();
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch {
        ok = false;
      }
      area.remove();
      return ok;
    }
  }

  // --- Backend -------------------------------------------------------------
  const backend = {
    available: false,
    hlsProxy: false,
    mpv: false,
    kodi: false,
  };
  const servedByHttp = /^https?:$/.test(window.location.protocol);

  async function callBackend(path, payload = {}, method = "POST", signal) {
    const response = await fetch(path, {
      method,
      signal,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(payload),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok || !body.ok) {
      throw new Error(body.error || `${method} ${path} falhou (${response.status})`);
    }
    return body;
  }

  function setBackendPill(state, text) {
    const pill = $("backendPill");
    pill.dataset.state = state;
    $("backendPillText").textContent = text;
  }

  async function detectBackend() {
    if (!servedByHttp) {
      setBackendPill("offline", "arquivo local");
      return;
    }
    try {
      const state = await callBackend("/api/state", {}, "GET");
      backend.available = true;
      backend.hlsProxy = Boolean(state.hls_proxy);
      backend.mpv = Boolean(state.mpv_available);
      const mode = state.backend_mode === "docker-local" ? "servidor" : "local";
      setBackendPill("online", `online · ${mode}`);
    } catch {
      backend.available = false;
      setBackendPill("offline", "servidor offline");
    }
  }

  function logoUrl(raw) {
    const logo = String(raw || "").trim();
    if (!/^https?:\/\//i.test(logo)) return "";
    return backend.available
      ? `/api/logo-proxy?url=${encodeURIComponent(logo)}`
      : logo;
  }

  // --- Navegação por seções ------------------------------------------------
  let currentSection = "";
  const sectionHooks = {};

  function resolveSection(hash) {
    const name = String(hash || "").replace(/^#/, "");
    if (SECTIONS.includes(name)) return name;
    return SECTION_ALIASES[name] || "visao";
  }

  function activateSection(name, { push = false, focus = false } = {}) {
    const target = resolveSection(name);
    for (const button of document.querySelectorAll("[data-section]")) {
      const active = button.dataset.section === target;
      button.classList.toggle("active", active);
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    for (const panel of document.querySelectorAll("[data-section-panel]")) {
      panel.hidden = panel.dataset.sectionPanel !== target;
    }
    if (push && window.location.hash !== `#${target}`) {
      history.pushState(null, "", `#${target}`);
    }
    if (target !== currentSection) {
      window.scrollTo({ top: 0, behavior: "instant" });
      document
        .querySelector(`[data-section="${target}"]`)
        ?.scrollIntoView({ block: "nearest", inline: "center" });
    }
    currentSection = target;
    sectionHooks[target]?.();
    if (focus) $("main").focus({ preventScroll: true });
  }

  for (const button of document.querySelectorAll("[data-section]")) {
    button.addEventListener("click", () =>
      activateSection(button.dataset.section, { push: true }),
    );
  }
  window.addEventListener("hashchange", () =>
    activateSection(window.location.hash),
  );
  window.addEventListener("popstate", () =>
    activateSection(window.location.hash),
  );

  // --- Visão geral -----------------------------------------------------------
  const STATUS_LABELS = {
    healthy: "Saudável",
    degraded: "Degradado",
    critical: "Crítico",
    warming_up: "Em formação",
  };
  const STAGE_LABELS = {
    fetch: "Download",
    epgs: "EPG",
    merge: "Merge",
    normalize: "Normalização",
    validate: "Validação",
    profiles: "Playlists",
    logos: "Logos",
    stats: "Estatísticas",
    dashboard: "Relatório",
    archive: "Arquivo",
  };
  const RUN_KIND_LABELS = {
    daily: "Run diário",
    full: "Validação completa",
    "full-validation": "Validação completa",
    vod: "Run de VOD",
  };

  function currentRun() {
    const runId = data.run_id || "";
    const rows = data.history;
    return (
      rows.find((row) => row && row.run_id === runId) ||
      rows[rows.length - 1] ||
      {}
    );
  }

  function renderOverview() {
    const m = data.metrics;
    const v = data.validation;
    const perf = data.performance;
    const health = data.source_health;
    const run = currentRun();
    const status = perf.status || run.health_status || "warming_up";

    const kind = RUN_KIND_LABELS[run.run_kind] || "Run do pipeline";
    const when = run.generated_at || data.generated_at;
    $("runTitle").textContent = `${kind} de ${fmtShortDate(when) || "—"}`;
    const durations = data.stage_durations_seconds || {};
    const totalSeconds = Object.values(durations).reduce(
      (acc, value) => acc + (num(value) || 0),
      0,
    );
    $("runSubtitle").textContent =
      `Relatório gerado em ${fmtDateTime(data.generated_at)}` +
      (totalSeconds ? ` · execução de ${fmtDuration(totalSeconds)}` : "") +
      ".";

    const chips = $("runChips");
    chips.replaceChildren();
    const chip = (label, value, title) =>
      value
        ? chips.append(
            el("li", { class: "chip", title: title || null }, [
              el("span", { class: "chip-label", text: label }),
              el("span", { text: value }),
            ]),
          )
        : null;
    chip("Preset", run.preset);
    chip("Run", data.run_id ? String(data.run_id).slice(0, 8) : "", data.run_id);
    const egress = run.connection?.egress;
    const vpn = run.connection?.vpn;
    if (egress) {
      const where = [egress.city, egress.country].filter(Boolean).join(", ");
      chip(
        "Egress",
        `${where || egress.ip || "?"}${vpn?.active ? " · VPN" : ""}`,
        run.connection?.summary,
      );
    }
    if (run.image_digest) chip("Imagem", String(run.image_digest).slice(0, 12), run.image_digest);

    const badge = $("healthBadge");
    badge.dataset.status = status;
    badge.textContent = STATUS_LABELS[status] || "Indisponível";
    $("qualityScoreHero").textContent =
      perf.quality_score == null ? "—" : `${perf.quality_score}/100`;

    renderKpis(m, v, perf, health);
    renderAlerts($("overviewAlerts"), perf.alerts);
    renderFunnel(m, v);
    renderStages(durations);
    renderFailures(v);
    $("footRun").textContent = data.run_id ? `run ${data.run_id}` : "";
  }

  function renderKpis(m, v, perf, health) {
    const published = m.published_entries ?? m.validated_entries;
    const prev = perf.vs_previous || {};
    const logoPct =
      perf.logos?.coverage_pct ??
      (num(m.normalized_entries)
        ? (Number(m.logos_accessible || 0) / Number(m.normalized_entries)) * 100
        : null);
    const kpis = [
      {
        label: "Canais publicados",
        value: fmtInt(published),
        hint:
          prev.valid_delta_pct != null
            ? `${fmtSigned(prev.valid_delta_pct, "%")} vs run anterior`
            : "no catálogo funcional",
        tone:
          prev.valid_delta_pct == null
            ? ""
            : prev.valid_delta_pct >= 0
              ? "good"
              : "bad",
        accent: true,
      },
      {
        label: "Sucesso dos testados",
        value: fmtPct(v.tested_success_rate),
        hint: v.tested_total != null ? `${fmtInt(v.tested_total)} avaliados` : "",
      },
      {
        label: "Candidatos únicos",
        value: fmtInt(m.normalized_entries),
        hint: `de ${fmtInt(m.merged_entries)} entradas baixadas`,
      },
      {
        label: "Fontes baixadas",
        value:
          health.fetch_total != null
            ? `${fmtInt(health.fetch_usable ?? health.fetch_ok)}/${fmtInt(health.fetch_total)}`
            : fmtInt(m.sources_total),
        hint:
          health.fetch_failed != null
            ? `${plural(health.fetch_failed, "falha", "falhas")} · ${fmtInt(health.fetch_recovered)} do cache`
            : "",
        tone: Number(health.fetch_failed) > 0 ? "warn" : "",
      },
      {
        label: "Logos acessíveis",
        value: fmtPct(logoPct),
        hint: m.logos_accessible != null ? `${fmtInt(m.logos_accessible)} logos` : "",
      },
      {
        label: "Playlists",
        value: fmtInt(m.profiles_total ?? data.profiles.length),
        hint: "recortes publicados",
        href: "#playlists",
      },
    ];
    const grid = $("kpiGrid");
    grid.replaceChildren(
      ...kpis.map((kpi) => {
        const body = [
          el("span", { class: "kpi-label", text: kpi.label }),
          el("strong", { class: "kpi-value", text: kpi.value }),
          kpi.hint
            ? el("small", { class: `kpi-hint ${kpi.tone || ""}`, text: kpi.hint })
            : null,
        ];
        return kpi.href
          ? el("a", { class: "kpi", href: kpi.href }, body)
          : el("article", { class: `kpi${kpi.accent ? " kpi-accent" : ""}` }, body);
      }),
    );
  }

  function renderAlerts(container, alerts) {
    container.replaceChildren();
    for (const alert of alerts || []) {
      const level = ["critical", "warning", "info"].includes(alert.level)
        ? alert.level
        : "warning";
      container.append(
        el("div", { class: `alert ${level}`, role: level === "critical" ? "alert" : null }, [
          el("strong", { text: level === "critical" ? "Crítico" : level === "info" ? "Info" : "Atenção" }),
          el("span", { text: alert.message || alert.code || "" }),
        ]),
      );
    }
  }

  function renderFunnel(m, v) {
    const candidates = num(m.normalized_entries) || 0;
    const steps = [
      {
        label: "Entradas baixadas",
        value: m.merged_entries,
        hint: `de ${plural(m.sources_total ?? data.source_health.fetch_total, "fonte", "fontes")}`,
        ratio: 1,
      },
      {
        label: "Candidatos únicos",
        value: m.normalized_entries,
        hint: "após deduplicação, filtros e hosts bloqueados",
        ratio: 1,
      },
      {
        label: "Avaliados neste run",
        value: v.tested_total,
        hint: `${fmtInt(v.fresh_tested ?? m.fresh_tested_entries)} testes novos · ${fmtInt(v.cache_hits ?? m.validation_cache_hits)} do cache · ${fmtInt(v.not_tested ?? m.validation_not_tested)} em descanso`,
      },
      {
        label: "Válidos",
        value: m.validated_entries ?? v.valid,
        hint: `${fmtPct(v.tested_success_rate)} dos avaliados`,
      },
      {
        label: "Publicados",
        value: m.published_entries ?? v.published,
        hint: m.hysteresis_held
          ? `${fmtInt(m.hysteresis_held)} mantidos por histerese`
          : "no catálogo funcional",
        tone: "good",
      },
    ];
    $("funnel").replaceChildren(
      ...steps.map((step) => {
        const value = num(step.value);
        const ratio =
          step.ratio ?? (candidates && value != null ? value / candidates : 0);
        const width = Math.max(2, Math.min(100, ratio * 100));
        return el("li", { class: `funnel-step ${step.tone || ""}` }, [
          el("div", { class: "funnel-row" }, [
            el("span", { class: "funnel-label", text: step.label }),
            el("strong", { class: "funnel-value", text: fmtInt(value) }),
          ]),
          el("div", { class: "meter", "aria-hidden": "true" }, [
            el("span", { style: `width:${width.toFixed(1)}%` }),
          ]),
          el("small", { class: "funnel-hint", text: step.hint }),
        ]);
      }),
    );
  }

  function renderStages(durations) {
    const entries = Object.entries(durations)
      .map(([key, value]) => [key, num(value) || 0])
      .filter(([, value]) => value > 0);
    const total = entries.reduce((acc, [, value]) => acc + value, 0);
    $("stagesTotal").textContent = total
      ? `Total de ${fmtDuration(total)} em ${entries.length} etapas.`
      : "Sem tempos registrados neste run.";
    const bar = $("stageBar");
    const list = $("stageList");
    bar.replaceChildren();
    list.replaceChildren();
    entries.forEach(([key, value], index) => {
      const share = total ? (value / total) * 100 : 0;
      const tone = `tone-${index % 6}`;
      bar.append(
        el("span", {
          class: tone,
          style: `flex-grow:${Math.max(share, 0.6).toFixed(2)}`,
          title: `${STAGE_LABELS[key] || key}: ${fmtDuration(value)}`,
        }),
      );
      list.append(
        el("li", {}, [
          el("span", { class: `swatch ${tone}`, "aria-hidden": "true" }),
          el("span", { class: "stage-name", text: STAGE_LABELS[key] || key }),
          el("span", { class: "stage-time", text: fmtDuration(value) }),
          el("span", { class: "stage-share", text: `${pf.format(share)}%` }),
        ]),
      );
    });
  }

  const FAILURE_RULES = [
    [/html response/i, "Página HTML no lugar do stream"],
    [/segment_http=404/i, "Segmento HLS não encontrado (404)"],
    [/http=404/i, "Não encontrado (HTTP 404)"],
    [/http=403/i, "Acesso negado (HTTP 403)"],
    [/http=401|failure=auth/i, "Exige autenticação"],
    [/http=400/i, "Requisição recusada (HTTP 400)"],
    [/http=5\d\d/i, "Erro do servidor (HTTP 5xx)"],
    [/http=000|connection|conex/i, "Sem conexão com o host"],
    [/invalid hls manifest/i, "Manifesto HLS inválido"],
    [/timeout/i, "Tempo esgotado"],
    [/drm/i, "Protegido por DRM"],
    [/decoder|ffprobe|ffmpeg/i, "Falha ao decodificar"],
  ];

  function failureLabel(detail) {
    for (const [pattern, label] of FAILURE_RULES) {
      if (pattern.test(detail)) return label;
    }
    return detail;
  }

  function failureStage(detail) {
    const match = /^\[([a-z-]+)\]/i.exec(detail);
    const stage = match ? match[1] : "";
    return (
      { "slow-lane": "reteste lento", transient: "transitório", http: "HTTP" }[
        stage
      ] || stage
    );
  }

  function renderFailures(v) {
    const rows = Array.isArray(v.top_failures) ? v.top_failures : [];
    const list = $("failureList");
    list.replaceChildren();
    const total = rows.reduce((acc, row) => acc + (num(row.count) || 0), 0);
    $("failuresTotal").textContent = total ? `${fmtInt(total)} nos principais` : "—";
    if (!rows.length) {
      list.append(el("li", { class: "empty", text: "Nenhuma falha registrada neste run." }));
      return;
    }
    const max = Math.max(...rows.map((row) => num(row.count) || 0), 1);
    for (const row of rows) {
      const detail = String(row.detail || "");
      const stage = failureStage(detail);
      list.append(
        el("li", { title: detail }, [
          el("div", { class: "bar-row" }, [
            el("span", { class: "bar-label" }, [
              failureLabel(detail),
              stage ? el("span", { class: "badge subtle", text: stage }) : null,
            ]),
            el("strong", { text: fmtInt(row.count) }),
          ]),
          el("div", { class: "meter bad", "aria-hidden": "true" }, [
            el("span", { style: `width:${(((num(row.count) || 0) / max) * 100).toFixed(1)}%` }),
          ]),
        ]),
      );
    }
  }

  // --- Canais ----------------------------------------------------------------
  const lib = {
    mode: "loading", // api | embedded
    items: [],
    total: 0,
    offset: 0,
    query: saved.search || "",
    category: saved.category || "",
    controller: null,
    loading: false,
    started: false,
  };
  let selected = null;
  let activeHls = null;
  let userStarted = false;

  const searchEl = $("search");
  const categoryEl = $("categoryFilter");
  const listEl = $("entryList");
  const countEl = $("libraryCount");
  const loadMoreBtn = $("loadMoreBtn");
  const playerEl = $("player");
  const playBtn = $("playBtn");
  const copyBtn = $("copyBtn");
  const openBtn = $("openBtn");
  const mpvBtn = $("mpvBtn");
  const stopMpvBtn = $("stopMpvBtn");
  const statusEl = $("playerStatus");

  searchEl.value = lib.query;

  function fromApi(channel) {
    const catalog = channel.catalog || {};
    return {
      id: channel.id,
      display: channel.title,
      title: channel.title,
      url: channel.url,
      logo: channel.logo,
      group: channel.group,
      source: channel.source,
      quality: channel.quality,
      country: catalog.country && catalog.country !== "unknown" ? catalog.country : "",
    };
  }

  function embeddedMatches(entry, query) {
    if (!query) return true;
    const hay = normalizeText(
      [entry.display, entry.title, entry.group, entry.source, entry.tvg_id].join(" "),
    );
    return normalizeText(query)
      .split(/\s+/)
      .filter(Boolean)
      .every((token) => hay.includes(token));
  }

  async function loadCategories() {
    if (!backend.available) return;
    try {
      const body = await callBackend("/api/categories", {}, "GET");
      for (const cat of body.categories || []) {
        categoryEl.append(
          el("option", { value: cat.slug, text: `${cat.title} (${fmtInt(cat.count)})` }),
        );
      }
      if (lib.category && [...categoryEl.options].some((o) => o.value === lib.category)) {
        categoryEl.value = lib.category;
      } else {
        lib.category = "";
      }
    } catch {
      categoryEl.disabled = true;
    }
  }

  async function fetchChannels({ append = false } = {}) {
    if (lib.mode === "embedded") {
      const matches = data.entries.filter((entry) => embeddedMatches(entry, lib.query));
      lib.items = matches;
      lib.total = matches.length;
      renderLibrary();
      return;
    }
    lib.controller?.abort();
    const controller = new AbortController();
    lib.controller = controller;
    lib.loading = true;
    const offset = append ? lib.items.length : 0;
    if (!append) countEl.textContent = "Carregando…";
    loadMoreBtn.disabled = true;
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (lib.query) params.set("q", lib.query);
    if (lib.category) params.set("category", lib.category);
    try {
      const body = await callBackend(`/api/channels?${params}`, {}, "GET", controller.signal);
      const page = (body.channels || []).map(fromApi);
      lib.items = append ? lib.items.concat(page) : page;
      lib.total = Number(body.total || 0);
      renderLibrary({ keepScroll: append });
    } catch (error) {
      if (error.name === "AbortError") return;
      // API indisponível: segue com a amostra embutida em vez de lista vazia.
      lib.mode = "embedded";
      showLibraryNotice();
      await fetchChannels();
    } finally {
      if (lib.controller === controller) lib.loading = false;
      loadMoreBtn.disabled = false;
    }
  }

  function showLibraryNotice() {
    const notice = $("libraryNotice");
    if (lib.mode !== "embedded") {
      notice.hidden = true;
      return;
    }
    notice.hidden = false;
    notice.textContent = `Servidor indisponível: mostrando a amostra de ${fmtInt(data.entries.length)} canais embutida no relatório (de ${fmtInt(data.library.entries)}). Abra pela control-room para a lista completa.`;
    categoryEl.disabled = true;
  }

  function renderLibrary({ keepScroll = false } = {}) {
    const scrollTop = keepScroll ? listEl.scrollTop : 0;
    const shown = lib.items.length;
    countEl.textContent = lib.total
      ? `${fmtInt(shown)} de ${fmtInt(lib.total)} ${lib.total === 1 ? "canal" : "canais"}`
      : "Nenhum canal";
    listEl.replaceChildren();
    if (!shown) {
      listEl.append(
        el("div", { class: "empty-state" }, [
          el("strong", { text: "Nenhum canal para este filtro." }),
          el("span", { text: "Troque o termo de busca ou a categoria." }),
        ]),
      );
      loadMoreBtn.hidden = true;
      return;
    }
    const frag = document.createDocumentFragment();
    lib.items.forEach((entry, index) => frag.append(entryRow(entry, index)));
    listEl.append(frag);
    listEl.scrollTop = scrollTop;
    const remaining = lib.total - shown;
    loadMoreBtn.hidden = remaining <= 0;
    loadMoreBtn.textContent = `Mostrar mais ${fmtInt(Math.min(PAGE_SIZE, remaining))}`;
  }

  function initials(entry) {
    return (
      normalizeText(entry.display || entry.title || "?")
        .replace(/[^a-z0-9]/g, "")
        .slice(0, 2)
        .toUpperCase() || "?"
    );
  }

  function logoBox(entry, className = "channel-logo") {
    const src = logoUrl(entry.logo);
    const box = el("span", { class: `${className}${src ? "" : " logo-fallback"}`, "aria-hidden": "true" });
    if (src) {
      const img = el("img", { src, alt: "", loading: "lazy", referrerpolicy: "no-referrer", decoding: "async" });
      img.addEventListener("error", () => {
        box.classList.add("logo-fallback");
        box.replaceChildren(el("span", { text: initials(entry) }));
      });
      box.append(img);
    } else {
      box.append(el("span", { text: initials(entry) }));
    }
    return box;
  }

  function entryRow(entry, index) {
    const active = selected && selected.url === entry.url;
    const meta = [entry.group, entry.country ? entry.country.toUpperCase() : "", entry.quality]
      .filter(Boolean)
      .join(" · ");
    return el(
      "button",
      {
        type: "button",
        role: "listitem",
        class: `entry${active ? " active" : ""}`,
        "aria-current": active ? "true" : null,
        dataset: { index: String(index) },
        title: entry.source ? `Fonte: ${entry.source}` : null,
        onclick: () => selectEntry(entry, { play: true }),
      },
      [
        logoBox(entry),
        el("span", { class: "entry-body" }, [
          el("strong", { text: entry.display || entry.title || "Sem nome" }),
          el("small", { text: meta || "sem grupo" }),
        ]),
      ],
    );
  }

  function setPlayerEnabled(enabled) {
    playBtn.disabled = !enabled;
    copyBtn.disabled = !enabled;
    openBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
    mpvBtn.disabled = !enabled;
  }

  function selectEntry(entry, { play = false } = {}) {
    selected = entry;
    $("playerTitle").textContent = entry.display || entry.title;
    const meta = $("playerMeta");
    meta.replaceChildren(
      ...[entry.group, entry.country ? entry.country.toUpperCase() : "", entry.quality, entry.source]
        .filter(Boolean)
        .map((text) => el("span", { class: "badge", text })),
    );
    openBtn.href = /^https?:\/\//i.test(entry.url) ? entry.url : "#";
    setPlayerEnabled(true);
    $("videoEmpty").hidden = true;
    statusEl.textContent = `Pronto: ${entry.display || entry.title}.`;
    for (const row of listEl.querySelectorAll(".entry")) {
      const isActive = lib.items[Number(row.dataset.index)]?.url === entry.url;
      row.classList.toggle("active", isActive);
      if (isActive) row.setAttribute("aria-current", "true");
      else row.removeAttribute("aria-current");
    }
    if (play) {
      userStarted = true;
      playSelected();
      if (window.matchMedia("(max-width: 900px)").matches) {
        $("player").scrollIntoView({ block: "start", behavior: "smooth" });
      }
    }
  }

  function setLoading(loading) {
    $("playerLoading").hidden = !loading;
  }

  function stopPlayback() {
    if (activeHls) {
      activeHls.destroy();
      activeHls = null;
    }
    playerEl.pause();
    playerEl.removeAttribute("src");
    playerEl.load();
    setLoading(false);
  }

  function proxied(url) {
    return backend.hlsProxy ? `/hls-proxy?url=${encodeURIComponent(url)}` : url;
  }

  function playNative(src) {
    setLoading(true);
    playerEl.src = src;
    playerEl
      .play()
      .then(() => {
        setLoading(false);
        statusEl.textContent = "Tocando pelo player nativo do navegador.";
      })
      .catch(() => {
        setLoading(false);
        statusEl.textContent = backend.mpv
          ? "O navegador não tocou este stream. Tente no mpv."
          : "O navegador não tocou este stream. Tente a URL original num player externo.";
      });
  }

  function playSelected() {
    if (!selected) return;
    stopPlayback();
    const url = selected.url;
    const looksHls = /\.m3u8($|\?)/i.test(url);
    const src = proxied(url);
    const canHls = window.Hls && window.Hls.isSupported();
    if (canHls && (backend.hlsProxy || looksHls)) {
      setLoading(true);
      const hls = new window.Hls({ enableWorker: true, lowLatencyMode: true });
      activeHls = hls;
      hls.loadSource(src);
      hls.attachMedia(playerEl);
      hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
        setLoading(false);
        playerEl.play().catch(() => null);
        statusEl.textContent = backend.hlsProxy
          ? "Tocando pelo relay HLS do servidor."
          : "Tocando via HLS.js.";
      });
      hls.on(window.Hls.Events.ERROR, (_event, info) => {
        if (!info.fatal) return;
        setLoading(false);
        // O relay devolve o stream cru quando não é HLS: tenta o vídeo nativo.
        if (backend.hlsProxy && !looksHls && info.type === window.Hls.ErrorTypes.NETWORK_ERROR) {
          hls.destroy();
          activeHls = null;
          statusEl.textContent = "Tentando o player nativo…";
          playNative(src);
          return;
        }
        statusEl.textContent = `Falha no navegador (${info.details || info.type || "erro"}).`;
      });
      statusEl.textContent = "Conectando…";
      return;
    }
    playNative(src);
  }

  async function playInMpv() {
    if (!selected || !backend.mpv) return;
    stopPlayback();
    try {
      const body = await callBackend("/api/play", {
        url: selected.url,
        title: selected.display,
      });
      statusEl.textContent = `Tocando no mpv: ${body.mpv?.title || selected.display}.`;
    } catch (error) {
      statusEl.textContent = `Falha ao tocar no mpv: ${error.message}`;
    }
  }

  async function stopMpv() {
    try {
      await callBackend("/api/stop", {});
      statusEl.textContent = "mpv parado.";
    } catch (error) {
      statusEl.textContent = `Falha ao parar o mpv: ${error.message}`;
    }
  }

  async function detectKodi() {
    if (!backend.available) return;
    try {
      const body = await callBackend("/api/kodi/status", {}, "GET");
      const status = body.kodi || {};
      // Sem binário do Kodi (contêiner, por exemplo) o painel nem aparece.
      if (!status.kodi_binary) return;
      backend.kodi = true;
      $("kodiPanel").hidden = false;
      const missingAddon = status.pvr_iptvsimple !== "installed";
      const missingInputs = status.missing_inputstreams || [];
      $("kodiBadge").textContent = missingAddon
        ? "addon ausente"
        : missingInputs.length
          ? "dependências pendentes"
          : "pronto";
      $("kodiHint").textContent = missingAddon
        ? "Instale e ative o PVR IPTV Simple Client no Kodi."
        : missingInputs.length
          ? `Falta instalar: ${missingInputs.join(", ")}.`
          : `Playlist ${status.default_playlist_exists ? "pronta" : "ausente"}: ${status.default_playlist || "—"}`;
      $("kodiInputstreamsBtn").disabled = missingAddon || !missingInputs.length;
    } catch {
      $("kodiPanel").hidden = true;
    }
  }

  async function kodiAction(path, button) {
    button.disabled = true;
    try {
      const body = await callBackend(path, {});
      const status = body.kodi?.status || body.kodi || {};
      toast(status.pvr_iptvsimple === "missing" ? "Kodi aberto, mas sem o PVR IPTV Simple." : "Kodi acionado.");
      await detectKodi();
    } catch (error) {
      toast(`Kodi: ${error.message}`);
    } finally {
      button.disabled = false;
    }
  }

  let searchTimer = 0;
  searchEl.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      lib.query = searchEl.value.trim();
      saveState({ search: lib.query });
      fetchChannels();
    }, 250);
  });
  categoryEl.addEventListener("change", () => {
    lib.category = categoryEl.value;
    saveState({ category: lib.category });
    fetchChannels();
  });
  loadMoreBtn.addEventListener("click", () => fetchChannels({ append: true }));
  playBtn.addEventListener("click", () => {
    userStarted = true;
    playSelected();
  });
  copyBtn.addEventListener("click", async () => {
    if (!selected) return;
    toast((await copyText(selected.url)) ? "URL copiada." : "Não foi possível copiar.");
  });
  openBtn.addEventListener("click", (event) => {
    if (openBtn.getAttribute("aria-disabled") === "true") event.preventDefault();
  });
  mpvBtn.addEventListener("click", playInMpv);
  stopMpvBtn.addEventListener("click", stopMpv);
  $("kodiSetupBtn").addEventListener("click", (e) => kodiAction("/api/kodi/setup", e.currentTarget));
  $("kodiInputstreamsBtn").addEventListener("click", (e) =>
    kodiAction("/api/kodi/install-inputstreams", e.currentTarget),
  );

  async function startLibrary() {
    if (lib.started) return;
    lib.started = true;
    lib.mode = backend.available ? "api" : "embedded";
    showLibraryNotice();
    mpvBtn.hidden = !backend.mpv;
    stopMpvBtn.hidden = !backend.mpv;
    if (!backend.hlsProxy && !backend.available) {
      statusEl.textContent =
        "Sem servidor: o navegador toca só streams que permitem CORS.";
    }
    await loadCategories();
    await fetchChannels();
    detectKodi();
  }

  function moveSelection(offset) {
    if (!lib.items.length) return;
    const current = lib.items.findIndex((entry) => entry.url === selected?.url);
    const next = Math.min(lib.items.length - 1, Math.max(0, current + offset));
    selectEntry(lib.items[next], { play: userStarted });
    listEl
      .querySelector(`.entry[data-index="${next}"]`)
      ?.scrollIntoView({ block: "nearest" });
    listEl.querySelector(`.entry[data-index="${next}"]`)?.focus({ preventScroll: true });
  }

  // --- Playlists -------------------------------------------------------------
  const playlists = { items: null, links: false, loaded: false };

  function profileFallback() {
    return data.profiles.map((profile) => ({
      slug: profile.slug,
      title: profile.title,
      description: profile.description,
      section: profile.section || "",
      entries: profile.entries,
      url: "",
    }));
  }

  async function loadPlaylists() {
    if (playlists.loaded) return;
    playlists.loaded = true;
    if (backend.available) {
      try {
        const body = await callBackend("/api/playlists", {}, "GET");
        playlists.items = body.playlists || [];
        playlists.links = Boolean(body.links);
      } catch {
        playlists.items = null;
      }
    }
    if (!playlists.items) {
      playlists.items = profileFallback();
      const notice = $("playlistNotice");
      notice.hidden = false;
      notice.textContent =
        "Sem acesso à API de playlists: a lista vem do relatório e não tem links.";
    } else if (!playlists.links) {
      const notice = $("playlistNotice");
      notice.hidden = false;
      notice.textContent =
        "O gateway de playlists não está configurado (PLAYLIST_TOKEN): os links ficam indisponíveis.";
    }
    renderPlaylists();
  }

  function splitTitle(item) {
    const title = String(item.title || item.slug || "");
    const parts = title.split(" · ");
    if (parts.length > 1) return { section: parts[0], name: parts.slice(1).join(" · ") };
    return { section: item.section || "Outras", name: title };
  }

  function renderPlaylists() {
    const query = normalizeText($("playlistSearch").value.trim());
    const container = $("playlistSections");
    container.replaceChildren();
    const groups = new Map();
    let shown = 0;
    for (const item of playlists.items || []) {
      const hay = normalizeText(`${item.title} ${item.description} ${item.section} ${item.slug}`);
      if (query && !hay.includes(query)) continue;
      const { name } = splitTitle(item);
      const section = item.section || splitTitle(item).section;
      if (!groups.has(section)) groups.set(section, []);
      groups.get(section).push({ ...item, name });
      shown += 1;
    }
    $("playlistCount").textContent = `${plural(shown, "playlist", "playlists")}`;
    if (!shown) {
      container.append(
        el("div", { class: "empty-state" }, [
          el("strong", { text: "Nenhuma playlist para este filtro." }),
        ]),
      );
      return;
    }
    for (const [section, items] of groups) {
      container.append(
        el("section", { class: "playlist-section", "aria-label": section }, [
          el("h2", { text: section }),
          el("div", { class: "playlist-grid" }, items.map(playlistCard)),
        ]),
      );
    }
  }

  function playlistCard(item) {
    const count = num(item.entries);
    const ready = count != null;
    const actions = [];
    if (item.url) {
      actions.push(
        el("button", {
          type: "button",
          class: "btn btn-sm",
          text: "Copiar link",
          disabled: !ready,
          onclick: async () =>
            toast((await copyText(item.url)) ? `Link de ${item.title} copiado.` : "Não foi possível copiar."),
        }),
        ready
          ? el("a", { class: "btn btn-sm", href: item.url, download: `${item.slug}.m3u`, text: "Baixar .m3u" })
          : null,
      );
    }
    return el("article", { class: `playlist-card${ready ? "" : " pending"}` }, [
      el("header", {}, [
        el("h3", { text: item.name || item.title }),
        el("span", {
          class: `badge ${ready ? "" : "subtle"}`,
          text: ready ? plural(count, "canal", "canais") : "no próximo run",
          title: ready ? null : "Playlist nova: será gerada no próximo run do pipeline.",
        }),
      ]),
      item.description ? el("p", { class: "muted", text: item.description }) : null,
      actions.length ? el("div", { class: "action-row" }, actions) : null,
    ]);
  }

  $("playlistSearch").addEventListener("input", () => renderPlaylists());

  // --- Fontes ------------------------------------------------------------------
  const sources = {
    tab: saved.sourcesTab === "fetch" ? "fetch" : "ranking",
    rankingSort: { key: "valid", dir: -1 },
    fetchSort: { key: "status", dir: 1 },
    fetchLimit: FETCH_PAGE,
  };

  function rateTone(rate) {
    if (rate == null) return "";
    return rate >= 70 ? "good" : rate >= 40 ? "warn" : "bad";
  }

  function compare(a, b, key, dir) {
    const x = a[key];
    const y = b[key];
    if (typeof x === "number" || typeof y === "number") {
      return ((Number(x) || 0) - (Number(y) || 0)) * dir;
    }
    return String(x ?? "").localeCompare(String(y ?? ""), "pt-BR") * dir;
  }

  function markSort(selector, attr, state) {
    for (const button of document.querySelectorAll(selector)) {
      const th = button.closest("th");
      const active = button.dataset[attr] === state.key;
      th.setAttribute("aria-sort", active ? (state.dir > 0 ? "ascending" : "descending") : "none");
    }
  }

  function td(label, content, className = "") {
    return el("td", { "data-label": label, class: className || null }, content);
  }

  function renderRanking() {
    const query = normalizeText($("rankingSearch").value.trim());
    const rows = data.ranking
      .filter((row) => !query || normalizeText(row.source).includes(query))
      .sort((a, b) => compare(a, b, sources.rankingSort.key, sources.rankingSort.dir));
    $("rankingCount").textContent = `${fmtInt(rows.length)} de ${fmtInt(data.ranking.length)}`;
    markSort("[data-sort]", "sort", sources.rankingSort);
    const body = $("rankingTable");
    if (!rows.length) {
      body.replaceChildren(el("tr", {}, [el("td", { colspan: "6", class: "muted", text: "Sem dados de validação." })]));
      return;
    }
    body.replaceChildren(
      ...rows.map((row) => {
        const rate = num(row.success_rate);
        return el("tr", {}, [
          td("Fonte", el("code", { text: row.source || "" }), "cell-main"),
          td("Válidas", el("span", { class: "pill good", text: fmtInt(row.valid) }), "num"),
          td("Inválidas", el("span", { class: "pill bad", text: fmtInt(row.invalid) }), "num"),
          td("Taxa", el("span", { class: `rate ${rateTone(rate)}`, text: fmtPct(rate) }), "num"),
          td("Estab. 30d", fmtPct(row.fresh_uptime_30d), "num"),
          td("Score", row.score == null ? "—" : pf.format(row.score), "num"),
        ]);
      }),
    );
  }

  function fetchTone(status) {
    const s = String(status || "").toLowerCase();
    if (s === "ok") return "good";
    if (s.startsWith("fail") || s.startsWith("error")) return "bad";
    return "warn";
  }

  function renderFetch() {
    const query = normalizeText($("fetchSearch").value.trim());
    const statusFilter = $("fetchStatus").value;
    const rows = data.fetch
      .filter((row) => {
        if (query && !normalizeText(`${row.name} ${row.group}`).includes(query)) return false;
        const ok = String(row.status || "").toLowerCase() === "ok";
        if (statusFilter === "ok" && !ok) return false;
        if (statusFilter === "problem" && ok) return false;
        return true;
      })
      .sort((a, b) => {
        // Por padrão, problemas primeiro.
        if (sources.fetchSort.key === "status") {
          const order = { bad: 0, warn: 1, good: 2 };
          const diff = order[fetchTone(a.status)] - order[fetchTone(b.status)];
          if (diff) return diff * sources.fetchSort.dir;
          return compare(a, b, "name", 1);
        }
        return compare(a, b, sources.fetchSort.key, sources.fetchSort.dir);
      });
    const problems = data.fetch.filter((row) => String(row.status).toLowerCase() !== "ok").length;
    $("fetchCount").textContent = `${fmtInt(rows.length)} de ${fmtInt(data.fetch.length)} · ${plural(problems, "com problema", "com problema")}`;
    markSort("[data-fetch-sort]", "fetchSort", sources.fetchSort);
    const body = $("fetchTable");
    const visible = rows.slice(0, sources.fetchLimit);
    if (!visible.length) {
      body.replaceChildren(el("tr", {}, [el("td", { colspan: "4", class: "muted", text: "Nenhum download para este filtro." })]));
    } else {
      body.replaceChildren(
        ...visible.map((row) =>
          el("tr", { title: row.detail || null }, [
            td("Fonte", el("code", { text: row.name || "" }), "cell-main"),
            td("Grupo", row.group || "—"),
            td("Status", el("span", { class: `pill ${fetchTone(row.status)}`, text: row.status || "—" })),
            td("Linhas", fmtInt(row.lines), "num"),
          ]),
        ),
      );
    }
    const more = $("fetchMoreBtn");
    const remaining = rows.length - visible.length;
    more.hidden = remaining <= 0;
    more.textContent = `Mostrar mais ${fmtInt(Math.min(FETCH_PAGE, remaining))}`;
  }

  function setSourcesTab(tab) {
    sources.tab = tab;
    saveState({ sourcesTab: tab });
    for (const button of document.querySelectorAll("[data-tab]")) {
      const active = button.dataset.tab === tab;
      button.setAttribute("aria-selected", active ? "true" : "false");
      button.tabIndex = active ? 0 : -1;
    }
    $("panelRanking").hidden = tab !== "ranking";
    $("panelFetch").hidden = tab !== "fetch";
  }

  for (const button of document.querySelectorAll("[data-tab]")) {
    button.addEventListener("click", () => setSourcesTab(button.dataset.tab));
    button.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      const next = sources.tab === "ranking" ? "fetch" : "ranking";
      setSourcesTab(next);
      document.querySelector(`[data-tab="${next}"]`).focus();
    });
  }
  for (const button of document.querySelectorAll("[data-sort]")) {
    button.addEventListener("click", () => {
      const key = button.dataset.sort;
      sources.rankingSort =
        sources.rankingSort.key === key
          ? { key, dir: -sources.rankingSort.dir }
          : { key, dir: key === "source" ? 1 : -1 };
      renderRanking();
    });
  }
  for (const button of document.querySelectorAll("[data-fetch-sort]")) {
    button.addEventListener("click", () => {
      const key = button.dataset.fetchSort;
      sources.fetchSort =
        sources.fetchSort.key === key
          ? { key, dir: -sources.fetchSort.dir }
          : { key, dir: key === "lines" ? -1 : 1 };
      renderFetch();
    });
  }
  $("rankingSearch").addEventListener("input", renderRanking);
  $("fetchSearch").addEventListener("input", () => {
    sources.fetchLimit = FETCH_PAGE;
    renderFetch();
  });
  $("fetchStatus").addEventListener("change", () => {
    sources.fetchLimit = FETCH_PAGE;
    renderFetch();
  });
  $("fetchMoreBtn").addEventListener("click", () => {
    sources.fetchLimit += FETCH_PAGE;
    renderFetch();
  });

  function renderSourcesHead() {
    const h = data.source_health;
    if (h.fetch_total == null) return;
    $("sourcesSub").textContent =
      `${fmtInt(h.fetch_usable ?? h.fetch_ok)} de ${fmtInt(h.fetch_total)} listas baixadas neste run; ` +
      `${fmtInt(h.sources_with_normalized_entries)} contribuíram com candidatos.`;
  }

  // --- Performance -------------------------------------------------------------
  function renderPerformance() {
    const perf = data.performance;
    const h = data.source_health;
    const status = perf.status || "warming_up";
    const labels = {
      healthy: "Catálogo saudável",
      degraded: "Catálogo publicado com degradação",
      critical: "Degradação crítica do catálogo",
      warming_up: "Baseline em formação",
    };
    $("performanceTitle").textContent = labels[status] || "Saúde indisponível";
    $("performanceTitle").dataset.status = status;
    $("qualityScore").textContent = `score ${perf.quality_score ?? "—"}/100`;
    const prev = perf.vs_previous || {};
    $("previousDelta").textContent = fmtSigned(prev.valid_delta_pct, "%");
    $("previousDelta").dataset.tone = rateDelta(prev.valid_delta_pct);
    $("previousHint").textContent =
      prev.valid_delta != null
        ? `${fmtSignedInt(prev.valid_delta)} válidos · ${fmtSigned(prev.success_rate_delta_pp, " pp")} na taxa`
        : "streams válidos";
    $("baselineDelta").textContent = fmtSigned(perf.vs_baseline?.valid_delta_pct, "%");
    $("baselineDelta").dataset.tone = rateDelta(perf.vs_baseline?.valid_delta_pct);
    $("baselineHint").textContent = `mediana de ${plural(perf.baseline?.runs ?? 0, "run", "runs")}`;
    $("sourceCoverage").textContent =
      h.fetch_total != null ? `${fmtInt(h.fetch_usable ?? h.fetch_ok)}/${fmtInt(h.fetch_total)}` : "—";
    $("sourceCoverageHint").textContent =
      `${plural(h.fetch_failed ?? 0, "falha real", "falhas reais")} · ${fmtInt(h.fetch_recovered)} do cache · ${fmtInt(h.fetch_backoff_skipped)} em backoff`;
    $("logoCoverage").textContent = fmtPct(perf.logos?.coverage_pct);
    const durations = data.stage_durations_seconds || {};
    const slowest = Object.keys(durations).sort(
      (a, b) => Number(durations[b] || 0) - Number(durations[a] || 0),
    )[0];
    $("slowestStage").textContent = slowest ? STAGE_LABELS[slowest] || slowest : "—";
    $("slowestStageHint").textContent = slowest ? fmtDuration(durations[slowest]) : "duração indisponível";
    renderAlerts($("performanceAlerts"), perf.alerts);
    renderDeltaTable($("regressionTable"), h.regressions, "Nenhuma queda comparável.");
    renderDeltaTable($("gainsTable"), h.gains, "Nenhum ganho comparável.");
  }

  function rateDelta(value) {
    const n = num(value);
    if (n == null || n === 0) return "";
    return n > 0 ? "good" : "bad";
  }

  function renderDeltaTable(body, rows, emptyText) {
    const list = Array.isArray(rows) ? rows.slice(0, 15) : [];
    if (!list.length) {
      body.replaceChildren(el("tr", {}, [el("td", { colspan: "4", class: "muted", text: emptyText })]));
      return;
    }
    body.replaceChildren(
      ...list.map((row) =>
        el("tr", {}, [
          td("Fonte", el("code", { text: row.source || "" }), "cell-main"),
          td("Válidas", fmtInt(row.valid), "num"),
          td("Δ válidas", el("span", { class: `rate ${rateDelta(row.valid_delta)}`, text: fmtSignedInt(row.valid_delta) }), "num"),
          td("Δ taxa", el("span", { class: `rate ${rateDelta(row.rate_delta_pp)}`, text: fmtSigned(row.rate_delta_pp, " pp") }), "num"),
        ]),
      ),
    );
  }

  // --- Histórico ---------------------------------------------------------------
  const charts = {};

  function renderCharts() {
    const history = data.history;
    const empty = history.length < 2;
    $("historyEmpty").hidden = !empty;
    if (typeof window.Chart === "undefined") {
      $("historyEmpty").hidden = false;
      $("historyEmpty").textContent =
        "Os gráficos precisam do Chart.js, carregado do CDN. Sem internet, eles não aparecem.";
      return;
    }
    if (!history.length) return;
    $("historySub").textContent = `Últimos ${plural(history.length, "run", "runs")}: sucesso dos testados, streams válidos, falhas de fontes e logos.`;
    const labels = history.map((row) => fmtShortDate(row.generated_at) || row.date);
    const grid = "rgba(255,255,255,0.06)";
    const tick = "#a49dc4";
    const base = {
      responsive: true,
      maintainAspectRatio: false,
      animation: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 300 },
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => ` ${nf.format(ctx.parsed.y)}`,
          },
        },
      },
      scales: {
        x: { ticks: { color: tick, font: { size: 11 }, maxTicksLimit: 8, maxRotation: 0 }, grid: { color: grid } },
        y: {
          beginAtZero: true,
          ticks: { color: tick, font: { size: 11 }, callback: (value) => nf.format(value) },
          grid: { color: grid },
        },
      },
    };
    const make = (id, type, color, values) => {
      const canvas = $(id);
      if (!canvas) return;
      charts[id]?.destroy();
      charts[id] = new window.Chart(canvas, {
        type,
        data: {
          labels,
          datasets: [
            {
              data: values,
              borderColor: color,
              backgroundColor: type === "line" ? `${color}26` : `${color}b3`,
              borderWidth: 2,
              borderRadius: type === "bar" ? 4 : 0,
              pointRadius: history.length > 30 ? 0 : 2.5,
              tension: 0.3,
              fill: type === "line",
            },
          ],
        },
        options: base,
      });
    };
    make("successRateChart", "line", "#a78bfa", history.map((row) => row.success_rate ?? null));
    make("validStreamsChart", "bar", "#34d399", history.map((row) => row.valid ?? null));
    make("sourceFailureChart", "bar", "#fb7185", history.map((row) => row.sources_failed ?? null));
    make("logoCoverageChart", "line", "#38bdf8", history.map((row) => row.logo_coverage_pct ?? null));
  }

  // --- Teclado -----------------------------------------------------------------
  window.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    const active = document.activeElement;
    const typing =
      active &&
      (["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName) || active.isContentEditable);
    if (typing) return;
    if (event.key === "/") {
      event.preventDefault();
      activateSection("canais", { push: true });
      searchEl.focus();
      searchEl.select();
      return;
    }
    if (currentSection !== "canais") return;
    // Setas só navegam a lista quando o foco está nela (ou em lugar nenhum).
    const inList = !active || active === document.body || listEl.contains(active);
    if (!inList) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      moveSelection(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      moveSelection(-1);
    }
  });

  // --- Inicialização -------------------------------------------------------------
  // Biblioteca e playlists só começam depois de saber se há servidor; sem
  // isso, a primeira visita cairia na amostra embutida por corrida.
  const backendReady = detectBackend();
  sectionHooks.canais = () => {
    backendReady.then(startLibrary);
  };
  sectionHooks.playlists = () => {
    backendReady.then(loadPlaylists);
  };
  sectionHooks.historico = () => {
    // Chart.js mede o canvas ao desenhar; a seção nasce hidden (0×0).
    requestAnimationFrame(() => {
      for (const chart of Object.values(charts)) chart.resize();
    });
  };

  $("footGenerated").textContent = fmtDateTime(data.generated_at);
  renderOverview();
  renderSourcesHead();
  setSourcesTab(sources.tab);
  renderRanking();
  renderFetch();
  renderPerformance();
  renderCharts();
  setPlayerEnabled(false);

  activateSection(window.location.hash);
})();
