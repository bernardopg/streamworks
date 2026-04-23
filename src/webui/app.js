/* IPTV Control Room — client app
 *
 * Consumes a base64-encoded JSON payload embedded in the page as
 * <script id="payload">, talks to the local server at /api/* for mpv
 * playback, and falls back to in-browser HLS.js when the backend is
 * offline. Keeping this external makes iteration on the UI fast.
 */
(function () {
  "use strict";

  const payloadEl = document.getElementById("payload");
  const data = JSON.parse(new TextDecoder().decode(
    Uint8Array.from(atob(payloadEl.textContent.trim()), (c) => c.charCodeAt(0)),
  ));

  // --- DOM handles -------------------------------------------------------
  const $ = (id) => document.getElementById(id);
  const searchEl        = $("search");
  const groupFilterEl   = $("groupFilter");
  const sourceFilterEl  = $("sourceFilter");
  const sortFilterEl    = $("sortFilter");
  const clearFiltersBtn = $("clearFiltersBtn");
  const listEl          = $("entryList");
  const countEl         = $("libraryCount");
  const profileStripEl  = $("profileStrip");
  const profileManifestEl = $("profileManifest");
  const libraryMetricEl = $("libraryMetric");
  const profileMetricEl = $("profileMetric");
  const visibleMetricEl = $("visibleMetric");
  const selectionMetricEl = $("selectionMetric");
  const libraryHintEl = $("libraryHint");
  const visibleHintEl = $("visibleHint");
  const selectionHintEl = $("selectionHint");
  const backendBadgeEl = $("backendBadge");
  const backendHintEl = $("backendHint");
  const activeProfileNameEl = $("activeProfileName");
  const activeProfileHintEl = $("activeProfileHint");
  const activeSelectionNameEl = $("activeSelectionName");
  const activeSelectionHintEl = $("activeSelectionHint");
  const resultsToolbarEl = $("resultsToolbar");
  const rankingTableEl  = $("rankingTable");
  const fetchTableEl    = $("fetchTable");
  const playerEl        = $("player");
  const playerTitleEl   = $("playerTitle");
  const playerMetaEl    = $("playerMeta");
  const playerStatusEl  = $("playerStatus");
  const videoEmptyEl    = $("videoEmpty");
  const openBtn         = $("openBtn");
  const copyBtn         = $("copyBtn");
  const playBtn         = $("playBtn");
  const mpvBtn          = $("mpvBtn");
  const stopMpvBtn      = $("stopMpvBtn");

  // --- State -------------------------------------------------------------
  let activeProfile = "";
  let selectedEntry = null;
  let activeHls = null;
  let backendAvailable = false;
  let hlsProxyAvailable = false;
  let mpvFallbackInFlight = false;
  let visibleEntryCount = 0;

  // --- Static option population -----------------------------------------
  const groups  = [...new Set(data.entries.map((e) => e.group).filter(Boolean))].sort();
  const sources = [...new Set(data.entries.map((e) => e.source).filter(Boolean))].sort();
  for (const group of groups) {
    const o = document.createElement("option");
    o.value = group; o.textContent = group;
    groupFilterEl.appendChild(o);
  }
  for (const source of sources) {
    const o = document.createElement("option");
    o.value = source; o.textContent = source;
    sourceFilterEl.appendChild(o);
  }

  // --- Profiles strip ----------------------------------------------------
  function renderProfiles() {
    const all = document.createElement("button");
    all.type = "button";
    all.className = "profile-chip" + (!activeProfile ? " active" : "");
    all.textContent = "Tudo";
    all.onclick = () => { activeProfile = ""; renderProfiles(); renderEntries(); };
    profileStripEl.replaceChildren(all);

    for (const profile of data.profiles) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "profile-chip" + (activeProfile === profile.slug ? " active" : "");
      button.textContent = profile.title;
      button.title = profile.description || profile.title;
      button.onclick = () => {
        activeProfile = activeProfile === profile.slug ? "" : profile.slug;
        renderProfiles();
        renderEntries();
      };
      profileStripEl.appendChild(button);
    }
    renderSummary();
  }

  function renderProfileManifest() {
    profileManifestEl.replaceChildren();
    if (!data.profiles.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.textContent = "Nenhum perfil gerado ainda.";
      profileManifestEl.appendChild(empty);
      return;
    }
    for (const profile of data.profiles) {
      const card = document.createElement("div");
      card.className = "entry";
      card.innerHTML = `
        <strong>${escapeHtml(profile.title)}</strong>
        <div class="micro">
          <span class="badge">${profile.entries} itens</span>
          <a class="badge" href="../../playlists/current/profiles/${encodeURIComponent(profile.slug)}.m3u">.m3u</a>
        </div>
        <div class="muted" style="margin-top:6px;font-size:11px;">${escapeHtml(profile.description || "Playlist personalizada")}</div>
      `;
      profileManifestEl.appendChild(card);
    }
  }

  function activeProfileConfig() {
    return data.profiles.find((p) => p.slug === activeProfile) || null;
  }

  function profileLabel(profile) {
    return profile ? profile.title : "Todos os perfis";
  }

  function entryMatchesProfile(entry, profile) {
    if (!profile) return true;
    const hay = [entry.display, entry.title, entry.group, entry.source, entry.host, entry.url]
      .join(" ").toLowerCase();
    if (profile.sources?.length && !profile.sources.includes(entry.source)) return false;
    if (profile.groups?.length  && !profile.groups.includes(entry.group))   return false;
    if (profile.hosts?.length   && !profile.hosts.includes(entry.host))     return false;
    if (profile.include?.length && !profile.include.some((t) => hay.includes(String(t).toLowerCase()))) return false;
    if (profile.exclude?.length &&  profile.exclude.some((t) => hay.includes(String(t).toLowerCase()))) return false;
    return true;
  }

  function filteredEntries() {
    const query   = searchEl.value.trim().toLowerCase();
    const group   = groupFilterEl.value;
    const source  = sourceFilterEl.value;
    const sortBy  = sortFilterEl.value || "title";
    const profile = activeProfileConfig();
    const entries = data.entries.filter((entry) => {
      if (query) {
        const hay = [entry.display, entry.title, entry.group, entry.source, entry.host, entry.url]
          .join(" ").toLowerCase();
        if (!hay.includes(query)) return false;
      }
      if (group  && entry.group  !== group)  return false;
      if (source && entry.source !== source) return false;
      return entryMatchesProfile(entry, profile);
    });
    const sorters = {
      title: (a, b) => `${a.display || a.title}`.localeCompare(`${b.display || b.title}`, "pt-BR"),
      group: (a, b) => `${a.group || ""}`.localeCompare(`${b.group || ""}`, "pt-BR") || `${a.display || a.title}`.localeCompare(`${b.display || b.title}`, "pt-BR"),
      source: (a, b) => `${a.source || ""}`.localeCompare(`${b.source || ""}`, "pt-BR") || `${a.display || a.title}`.localeCompare(`${b.display || b.title}`, "pt-BR"),
    };
    entries.sort(sorters[sortBy] || sorters.title);
    return entries;
  }

  function renderEntries() {
    const entries = filteredEntries();
    visibleEntryCount = entries.length;
    countEl.textContent =
      `${entries.length.toLocaleString("pt-BR")} de ${data.entries.length.toLocaleString("pt-BR")} entradas · ${profileLabel(activeProfileConfig())}`;
    listEl.replaceChildren();

    if (!entries.length) {
      resetPlayer("Nenhum resultado para o recorte atual.");
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML = `
        <strong>Nenhum resultado para o recorte atual.</strong>
        <span>Altere o termo, o grupo ou o perfil para recuperar entradas.</span>
      `;
      listEl.appendChild(empty);
      renderSummary();
      return;
    }

    if (!entries.some((entry) => selectedEntry?.url === entry.url)) {
      selectedEntry = entries[0] || null;
      if (selectedEntry) {
        hydratePlayer(selectedEntry);
      }
    }

    const frag = document.createDocumentFragment();
    entries.slice(0, 400).forEach((entry) => {
      const row = document.createElement("article");
      row.className = "entry" + (selectedEntry?.url === entry.url ? " active" : "");
      row.innerHTML = `
        <strong>${escapeHtml(entry.display)}</strong>
        <div class="micro">
          <span class="badge">${escapeHtml(entry.group || "sem grupo")}</span>
          <span class="badge">${escapeHtml(entry.source)}</span>
          <span class="badge">${escapeHtml(entry.host || "-")}</span>
        </div>
      `;
      row.onclick = () => {
        selectedEntry = entry;
        hydratePlayer(entry);
        renderEntries();
      };
      frag.appendChild(row);
    });
    listEl.appendChild(frag);
    renderSummary();
  }

  // --- Player ------------------------------------------------------------
  function hydratePlayer(entry) {
    mpvFallbackInFlight = false;
    playerTitleEl.textContent = entry.display;
    playerMetaEl.innerHTML = `
      <span class="badge">${escapeHtml(entry.group || "sem grupo")}</span>
      <span class="badge">${escapeHtml(entry.source)}</span>
      <span class="badge">${escapeHtml(entry.host || "-")}</span>
    `;
    openBtn.href = entry.url;
    videoEmptyEl.style.display = "none";
    playerStatusEl.textContent = `URL ativa: ${entry.url}`;
    renderSummary();
  }

  function resetPlayer(message = "Escolha um stream e use mpv como player principal.") {
    selectedEntry = null;
    playerTitleEl.textContent = "Selecione um item da biblioteca";
    playerMetaEl.replaceChildren();
    openBtn.href = "#";
    stopPlayback();
    videoEmptyEl.textContent = message;
    videoEmptyEl.style.display = "grid";
    playerStatusEl.textContent = message;
    renderSummary();
  }

  function stopPlayback() {
    if (activeHls) { activeHls.destroy(); activeHls = null; }
    playerEl.pause();
    playerEl.removeAttribute("src");
    playerEl.load();
  }

  async function callBackend(path, payload = {}, method = "POST") {
    const response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) {
      throw new Error(data.error || `backend ${method} ${path} falhou`);
    }
    return data;
  }

  function localHlsUrl(url) {
    return hlsProxyAvailable ? `/hls-proxy?url=${encodeURIComponent(url)}` : url;
  }

  function playSelected() {
    if (!selectedEntry) return;
    mpvFallbackInFlight = false;
    stopPlayback();
    const url = selectedEntry.url;
    const looksHls = /\.m3u8($|\?)/i.test(url);

    if (window.Hls && Hls.isSupported() && looksHls) {
      activeHls = new Hls({ enableWorker: true, lowLatencyMode: true });
      activeHls.loadSource(localHlsUrl(url));
      activeHls.attachMedia(playerEl);
      activeHls.on(Hls.Events.MANIFEST_PARSED, () => playerEl.play().catch(() => null));
      activeHls.on(Hls.Events.ERROR, (_, info) => {
        const reason = info.details || info.type || "erro desconhecido";
        if (backendAvailable && !mpvFallbackInFlight) {
          mpvFallbackInFlight = true;
          playerStatusEl.textContent = `Browser bloqueou ou falhou no HLS (${reason}). Alternando para mpv.`;
          playInMpv(`fallback automatico apos falha HLS: ${reason}`);
          return;
        }
        playerStatusEl.textContent = `Browser bloqueou ou falhou no HLS (${reason}). Use Play in mpv para contornar CORS.`;
      });
      playerStatusEl.textContent = hlsProxyAvailable
        ? "Tentando playback via HLS.js com relay local para evitar CORS."
        : "Tentando playback via HLS.js direto; use Play in mpv caso apareça CORS.";
      return;
    }
    playerEl.src = url;
    playerEl.play().then(() => {
      playerStatusEl.textContent = "Playback via suporte nativo do navegador.";
    }).catch(() => {
      if (backendAvailable && !mpvFallbackInFlight) {
        mpvFallbackInFlight = true;
        playInMpv("fallback automatico apos recusa do navegador");
        return;
      }
      playerStatusEl.textContent = "O navegador recusou o stream. Use Play in mpv para playback nativo.";
    });
  }

  async function playInMpv(reason = "") {
    if (!selectedEntry) return;
    if (!backendAvailable) {
      playerStatusEl.textContent = "Backend local indisponivel. Rode `./iptv control-room --open` para habilitar mpv.";
      return;
    }
    stopPlayback();
    try {
      const data = await callBackend("/api/play", { url: selectedEntry.url, title: selectedEntry.display });
      playerStatusEl.textContent = `${reason ? reason + ". " : ""}mpv ativo: ${data.mpv.title || selectedEntry.display}`;
    } catch (error) {
      playerStatusEl.textContent = `Falha ao tocar no mpv: ${error.message}`;
    }
  }

  async function stopMpv() {
    if (!backendAvailable) return;
    try {
      await callBackend("/api/stop", {});
      playerStatusEl.textContent = "mpv parado.";
    } catch (error) {
      playerStatusEl.textContent = `Falha ao parar mpv: ${error.message}`;
    }
  }

  async function detectBackend() {
    try {
      const data = await callBackend("/api/state", {}, "GET");
      backendAvailable = true;
      hlsProxyAvailable = Boolean(data.hls_proxy);
      mpvBtn.disabled = false;
      stopMpvBtn.disabled = false;
      backendBadgeEl.textContent = data.mpv?.running ? "online + mpv" : "online";
      backendHintEl.textContent = hlsProxyAvailable
        ? "Relay local e API /api ativos para playback híbrido."
        : "API ativa, mas sem relay HLS local.";
      if (data.mpv?.running && !data.mpv?.idle) {
        playerStatusEl.textContent = `Control room online. mpv atual: ${data.mpv.title || data.mpv.path || "ativo"}`;
      } else {
        playerStatusEl.textContent = hlsProxyAvailable
          ? "Control room online. Browser usa relay local; mpv continua sendo o playback mais confiavel."
          : "Control room online. Use Play in mpv para evitar bloqueios CORS.";
      }
    } catch {
      backendAvailable = false;
      hlsProxyAvailable = false;
      mpvBtn.disabled = true;
      stopMpvBtn.disabled = true;
      backendBadgeEl.textContent = "offline";
      backendHintEl.textContent = "Inicie ./iptv control-room --open para habilitar API, relay e mpv.";
      playerStatusEl.textContent = "Control room backend indisponivel. Inicie com `./iptv control-room --open`; sem isso, so o fallback do navegador fica ativo.";
    }
  }

  function renderSummary() {
    const profile = activeProfileConfig();
    const query = searchEl.value.trim();
    libraryMetricEl.textContent = Number(data.library?.entries || data.entries.length).toLocaleString("pt-BR");
    profileMetricEl.textContent = data.profiles.length.toLocaleString("pt-BR");
    visibleMetricEl.textContent = visibleEntryCount.toLocaleString("pt-BR");
    selectionMetricEl.textContent = selectedEntry ? selectedEntry.display : "Nenhum";
    libraryHintEl.textContent = `${data.library?.label || "biblioteca"} · ${data.generated_at.slice(0, 10)}`;
    visibleHintEl.textContent = profileLabel(profile);
    selectionHintEl.textContent = selectedEntry
      ? `${selectedEntry.group || "sem grupo"} · ${selectedEntry.source || "fonte"}`
      : "Abra um item para tocar";
    activeProfileNameEl.textContent = profile ? profile.title : "Todos os perfis";
    activeProfileHintEl.textContent = profile?.description || "Sem recorte forçado";
    activeSelectionNameEl.textContent = selectedEntry ? selectedEntry.display : "Nenhum item selecionado";
    activeSelectionHintEl.textContent = selectedEntry
      ? `${selectedEntry.group || "sem grupo"} · ${selectedEntry.source || "fonte"}`
      : "Escolha uma entrada para playback";
    const chips = [];
    if (query) chips.push(`busca: ${query}`);
    if (groupFilterEl.value) chips.push(`grupo: ${groupFilterEl.value}`);
    if (sourceFilterEl.value) chips.push(`fonte: ${sourceFilterEl.value}`);
    if (profile) chips.push(`perfil: ${profile.title}`);
    chips.push(`ordem: ${sortFilterEl.options[sortFilterEl.selectedIndex]?.textContent || "título"}`);
    resultsToolbarEl.textContent = chips.join(" · ") || "Sem filtros ativos.";
  }

  // --- Rankings & fetch tables ------------------------------------------
  function renderRanking() {
    rankingTableEl.replaceChildren();
    if (!data.ranking.length) {
      const tr = document.createElement("tr");
      tr.innerHTML = '<td colspan="4" class="muted">Sem dados de validacao ainda.</td>';
      rankingTableEl.appendChild(tr);
      return;
    }
    for (const row of data.ranking) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><code>${escapeHtml(row.source || "")}</code></td>
        <td><span class="pill pill-good">${row.valid}</span></td>
        <td><span class="pill pill-bad">${row.invalid}</span></td>
        <td>${row.score ?? ""}</td>`;
      rankingTableEl.appendChild(tr);
    }
  }

  function renderFetch() {
    fetchTableEl.replaceChildren();
    if (!data.fetch.length) {
      const tr = document.createElement("tr");
      tr.innerHTML = '<td colspan="4" class="muted">Sem downloads registrados.</td>';
      fetchTableEl.appendChild(tr);
      return;
    }
    for (const row of data.fetch) {
      const status = String(row.status || "").toLowerCase();
      const pill = status === "ok" ? "pill-good" : status.startsWith("err") ? "pill-bad" : "pill-warn";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${escapeHtml(row.group || "")}</td>
        <td><code>${escapeHtml(row.name || "")}</code></td>
        <td><span class="pill ${pill}">${escapeHtml(row.status || "-")}</span></td>
        <td>${row.lines || 0}</td>`;
      fetchTableEl.appendChild(tr);
    }
  }

  // --- Helpers -----------------------------------------------------------
  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  // --- Wiring ------------------------------------------------------------
  copyBtn.onclick = async () => {
    if (!selectedEntry) return;
    try {
      await navigator.clipboard.writeText(selectedEntry.url);
      playerStatusEl.textContent = "URL copiada para a area de transferencia.";
    } catch {
      playerStatusEl.textContent = "Nao foi possivel copiar automaticamente.";
    }
  };
  clearFiltersBtn.onclick = () => {
    searchEl.value = "";
    groupFilterEl.value = "";
    sourceFilterEl.value = "";
    sortFilterEl.value = "title";
    activeProfile = "";
    renderProfiles();
    renderEntries();
  };
  playBtn.onclick    = () => playSelected();
  mpvBtn.onclick     = () => playInMpv();
  stopMpvBtn.onclick = () => stopMpv();
  searchEl.oninput       = () => renderEntries();
  groupFilterEl.onchange = () => renderEntries();
  sourceFilterEl.onchange = () => renderEntries();
  sortFilterEl.onchange = () => renderEntries();

  window.addEventListener("keydown", (event) => {
    if (event.key === "/" && document.activeElement !== searchEl) {
      event.preventDefault();
      searchEl.focus();
      searchEl.select();
    }
    if (event.key.toLowerCase() === "p" && selectedEntry) {
      event.preventDefault();
      playInMpv();
    }
  });

  renderProfiles();
  renderProfileManifest();
  renderRanking();
  renderFetch();
  renderEntries();
  detectBackend();

  if (!data.entries.length) {
    resetPlayer();
  }
})();
