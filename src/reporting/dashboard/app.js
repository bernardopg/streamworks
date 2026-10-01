/* StreamWorks — client app
 *
 * Consumes a base64-encoded JSON payload embedded in the page as
 * <script id="payload">, talks to the local server at /api/* for mpv
 * playback, and falls back to in-browser HLS.js when the backend is
 * offline. Keeping this external makes iteration on the UI fast.
 */
(function () {
  "use strict";

  const payloadEl = document.getElementById("payload");
  const data = JSON.parse(
    new TextDecoder().decode(
      Uint8Array.from(atob(payloadEl.textContent.trim()), (c) =>
        c.charCodeAt(0),
      ),
    ),
  );

  // --- DOM handles -------------------------------------------------------
  const $ = (id) => document.getElementById(id);
  const searchEl = $("search");
  const groupFilterEl = $("groupFilter");
  const sourceFilterEl = $("sourceFilter");
  const sortFilterEl = $("sortFilter");
  const clearFiltersBtn = $("clearFiltersBtn");
  const loadMoreBtn = $("loadMoreBtn");
  const listEl = $("entryList");
  const countEl = $("libraryCount");
  const profileStripEl = $("profileStrip");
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
  const kodiBadgeEl = $("kodiBadge");
  const kodiHintEl = $("kodiHint");
  const activeProfileNameEl = $("activeProfileName");
  const activeProfileHintEl = $("activeProfileHint");
  const activeSelectionNameEl = $("activeSelectionName");
  const activeSelectionHintEl = $("activeSelectionHint");
  const resultsToolbarEl = $("resultsToolbar");
  const rankingTableEl = $("rankingTable");
  const fetchTableEl = $("fetchTable");
  const regressionTableEl = $("regressionTable");
  const playerEl = $("player");
  const playerTitleEl = $("playerTitle");
  const playerMetaEl = $("playerMeta");
  const playerStatusEl = $("playerStatus");
  const videoEmptyEl = $("videoEmpty");
  const playerLoadingEl = $("playerLoading");
  const openBtn = $("openBtn");
  const copyBtn = $("copyBtn");
  const playBtn = $("playBtn");
  const mpvBtn = $("mpvBtn");
  const stopMpvBtn = $("stopMpvBtn");
  const kodiSetupBtn = $("kodiSetupBtn");
  const kodiInputstreamsBtn = $("kodiInputstreamsBtn");
  const batchToolbarEl = $("batchToolbar");
  const batchCountEl = $("batchCount");
  const batchSelectAllBtn = $("batchSelectAll");
  const batchClearBtn = $("batchClear");
  const batchExportBtn = $("batchExport");

  // --- State -------------------------------------------------------------
  const STORAGE_KEY = "streamworks-state-v1";
  let activeProfile = "";
  let selectedEntry = null;
  let activeHls = null;
  let backendAvailable = false;
  let hlsProxyAvailable = false;
  let mpvFallbackInFlight = false;
  let visibleEntryCount = 0;
  let renderLimit = 500;
  const renderStep = 500;
  let lastEntries = [];
  let _userSelectedChannel = false; // autoplay só após interação explícita do usuário
  const checkedEntries = new Set(); // URLs marcadas para batch

  // --- Static option population -----------------------------------------
  const groups = [
    ...new Set(data.entries.map((e) => e.group).filter(Boolean)),
  ].sort();
  const sources = [
    ...new Set(data.entries.map((e) => e.source).filter(Boolean)),
  ].sort();
  for (const group of groups) {
    const o = document.createElement("option");
    o.value = group;
    o.textContent = group;
    groupFilterEl.appendChild(o);
  }
  for (const source of sources) {
    const o = document.createElement("option");
    o.value = source;
    o.textContent = source;
    sourceFilterEl.appendChild(o);
  }

  restoreUiState();

  // --- Profiles strip ----------------------------------------------------
  function renderProfiles() {
    const all = document.createElement("button");
    all.type = "button";
    all.className = "profile-chip" + (!activeProfile ? " active" : "");
    all.textContent = "Tudo";
    all.onclick = () => {
      activeProfile = "";
      renderLimit = renderStep;
      saveUiState();
      renderProfiles();
      renderEntries();
    };
    profileStripEl.replaceChildren(all);

    for (const profile of data.profiles) {
      const button = document.createElement("button");
      button.type = "button";
      button.className =
        "profile-chip" + (activeProfile === profile.slug ? " active" : "");
      button.textContent = profile.title;
      button.title = profile.description || profile.title;
      button.onclick = () => {
        activeProfile = activeProfile === profile.slug ? "" : profile.slug;
        renderLimit = renderStep;
        saveUiState();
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
      card.className = "profile-card";
      card.innerHTML = `
        <strong>${escapeHtml(profile.title)}</strong>
        <div class="micro">
          <span class="badge">${profile.entries} itens</span>
          <a class="badge" href="../../playlists/current/profiles/${encodeURIComponent(profile.slug)}.m3u">.m3u</a>
        </div>
        <div class="profile-description muted">${escapeHtml(profile.description || "Playlist personalizada")}</div>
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
    const hay = entrySearchText(entry);
    if (
      profile.sources?.length &&
      !profile.sources.map(normalizeText).includes(normalizeText(entry.source))
    )
      return false;
    if (
      profile.groups?.length &&
      !profile.groups.map(normalizeText).includes(normalizeText(entry.group))
    )
      return false;
    if (
      profile.hosts?.length &&
      !profile.hosts.map(normalizeText).includes(normalizeText(entry.host))
    )
      return false;
    if (
      profile.include?.length &&
      !profile.include.some((t) => hay.includes(normalizeText(t)))
    )
      return false;
    if (
      profile.exclude?.length &&
      profile.exclude.some((t) => hay.includes(normalizeText(t)))
    )
      return false;
    if (profile.languages?.length) {
      const lang = normalizeText(entry.language || "");
      if (
        !lang ||
        !profile.languages.some((l) => lang.includes(normalizeText(l)))
      )
        return false;
    }
    if (profile.regions?.length) {
      const country = normalizeText(entry.country || entry.group || "");
      if (
        !country ||
        !profile.regions.some((r) => country.includes(normalizeText(r)))
      )
        return false;
    }
    return true;
  }

  function normalizeText(value) {
    return String(value ?? "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function entrySearchText(entry) {
    if (!entry._searchText) {
      entry._searchText = normalizeText(
        [
          entry.display,
          entry.title,
          entry.group,
          entry.source,
          entry.host,
          entry.url,
          entry.tvg_id,
          entry.tvg_name,
          entry.language,
          entry.country,
        ].join(" "),
      );
    }
    return entry._searchText;
  }

  function entryLogo(entry) {
    const logo = String(entry.logo || "").trim();
    return /^https?:\/\//i.test(logo) ? logo : "";
  }

  function channelInitial(entry) {
    const label = String(entry.title || entry.display || "?").trim();
    return (
      normalizeText(label)
        .replace(/[^a-z0-9]/g, "")
        .slice(0, 2)
        .toUpperCase() || "?"
    );
  }

  function setSearch(value) {
    searchEl.value = value;
    renderLimit = renderStep;
    saveUiState();
    renderEntries();
    searchEl.focus();
  }

  function parseQuery(value) {
    const result = {
      include: [],
      exclude: [],
      fields: [],
    };
    for (const rawToken of normalizeText(value).split(/\s+/).filter(Boolean)) {
      const negative = rawToken.startsWith("-");
      const token = negative ? rawToken.slice(1) : rawToken;
      if (!token) continue;
      const fieldMatch = token.match(/^([a-z]+):(.*)$/);
      if (fieldMatch) {
        result.fields.push({
          key: fieldMatch[1],
          value: fieldMatch[2],
          negative,
        });
      } else if (negative) {
        result.exclude.push(token);
      } else {
        result.include.push(token);
      }
    }
    return result;
  }

  function fieldValue(entry, key) {
    const fields = {
      title: `${entry.display || ""} ${entry.title || ""}`,
      group: entry.group,
      source: entry.source,
      host: entry.host,
      id: entry.tvg_id,
      tvg: `${entry.tvg_id || ""} ${entry.tvg_name || ""}`,
      url: entry.url,
      language: entry.language,
      lang: entry.language,
      country: entry.country,
    };
    if (key === "logo") return entryLogo(entry) ? "yes true logo" : "no false";
    return fields[key] ?? "";
  }

  function entryMatchesQuery(entry, parsedQuery) {
    const hay = entrySearchText(entry);
    if (
      parsedQuery.include.length &&
      !parsedQuery.include.every((token) => hay.includes(token))
    )
      return false;
    if (parsedQuery.exclude.some((token) => hay.includes(token))) return false;
    for (const field of parsedQuery.fields) {
      const value = normalizeText(fieldValue(entry, field.key));
      const matched = value.includes(field.value);
      if (field.negative ? matched : !matched) return false;
    }
    return true;
  }

  function filteredEntries() {
    const parsedQuery = parseQuery(searchEl.value.trim());
    const group = groupFilterEl.value;
    const source = sourceFilterEl.value;
    const sortBy = sortFilterEl.value || "title";
    const profile = activeProfileConfig();
    const entries = data.entries.filter((entry) => {
      if (!entryMatchesQuery(entry, parsedQuery)) return false;
      if (group && entry.group !== group) return false;
      if (source && entry.source !== source) return false;
      return entryMatchesProfile(entry, profile);
    });
    const sorters = {
      title: (a, b) =>
        `${a.display || a.title}`.localeCompare(
          `${b.display || b.title}`,
          "pt-BR",
        ),
      group: (a, b) =>
        `${a.group || ""}`.localeCompare(`${b.group || ""}`, "pt-BR") ||
        `${a.display || a.title}`.localeCompare(
          `${b.display || b.title}`,
          "pt-BR",
        ),
      source: (a, b) =>
        `${a.source || ""}`.localeCompare(`${b.source || ""}`, "pt-BR") ||
        `${a.display || a.title}`.localeCompare(
          `${b.display || b.title}`,
          "pt-BR",
        ),
    };
    entries.sort(sorters[sortBy] || sorters.title);
    return entries;
  }

  // --- Batch selection ---------------------------------------------------
  function updateBatchToolbar() {
    const n = checkedEntries.size;
    if (batchToolbarEl) batchToolbarEl.hidden = n === 0;
    if (batchCountEl)
      batchCountEl.textContent = `${n} selecionado${n !== 1 ? "s" : ""}`;
  }

  function exportBatchM3u() {
    const entries = data.entries.filter((e) => checkedEntries.has(e.url));
    if (!entries.length) return;
    const lines = ["#EXTM3U"];
    for (const e of entries) {
      const attrs = [];
      if (e.tvg_id) attrs.push(`tvg-id="${escapeAttr(e.tvg_id)}"`);
      if (e.tvg_name) attrs.push(`tvg-name="${escapeAttr(e.tvg_name)}"`);
      if (e.group) attrs.push(`group-title="${escapeAttr(e.group)}"`);
      if (e.logo) attrs.push(`tvg-logo="${escapeAttr(e.logo)}"`);
      lines.push(
        `#EXTINF:-1 ${attrs.join(" ")},${(e.display || e.title || "").replace(/,/g, " ")}`,
      );
      lines.push(e.url);
    }
    const blob = new Blob([lines.join("\n") + "\n"], {
      type: "application/x-mpegurl",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `iptv-selecao-${entries.length}.m3u`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function escapeAttr(s) {
    return String(s).replace(/"/g, "&quot;");
  }

  if (batchSelectAllBtn) {
    batchSelectAllBtn.onclick = () => {
      lastEntries
        .slice(0, renderLimit)
        .forEach((e) => checkedEntries.add(e.url));
      updateBatchToolbar();
      renderEntries();
    };
  }
  if (batchClearBtn) {
    batchClearBtn.onclick = () => {
      checkedEntries.clear();
      updateBatchToolbar();
      renderEntries();
    };
  }
  if (batchExportBtn) {
    batchExportBtn.onclick = exportBatchM3u;
  }

  function renderEntries(preserveScroll = false) {
    const scrollTop = preserveScroll ? listEl.scrollTop : 0;
    const entries = filteredEntries();
    lastEntries = entries;
    visibleEntryCount = entries.length;
    countEl.textContent = `${entries.length.toLocaleString("pt-BR")} de ${data.entries.length.toLocaleString("pt-BR")} entradas · ${profileLabel(activeProfileConfig())}`;
    listEl.replaceChildren();

    if (!entries.length) {
      resetPlayer("Nenhum resultado para o recorte atual.");
      listEl.scrollTop = 0;
      loadMoreBtn.hidden = true;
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
    entries.slice(0, renderLimit).forEach((entry) => {
      const row = document.createElement("article");
      const isChecked = checkedEntries.has(entry.url);
      row.className =
        "entry" +
        (selectedEntry?.url === entry.url ? " active" : "") +
        (isChecked ? " batch-checked" : "");
      const logo = entryLogo(entry);
      row.innerHTML = `
        <input type="checkbox" class="entry-checkbox" aria-label="Selecionar ${escapeHtml(entry.display)}" ${isChecked ? "checked" : ""}>
        <div class="channel-logo ${logo ? "" : "logo-fallback"}">
          ${logo ? `<img src="${escapeHtml(logo)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span>${escapeHtml(channelInitial(entry))}</span>`}
        </div>
        <div class="entry-body">
          <strong>${escapeHtml(entry.display)}</strong>
          <div class="micro">
            <span class="badge">${escapeHtml(entry.group || "sem grupo")}</span>
            <span class="badge">${escapeHtml(entry.source)}</span>
            <span class="badge">${escapeHtml(entry.host || "-")}</span>
          </div>
        </div>
      `;
      const cb = row.querySelector(".entry-checkbox");
      cb.onchange = (ev) => {
        ev.stopPropagation();
        if (cb.checked) {
          checkedEntries.add(entry.url);
        } else {
          checkedEntries.delete(entry.url);
        }
        row.classList.toggle("batch-checked", cb.checked);
        updateBatchToolbar();
      };
      row.onclick = (ev) => {
        if (ev.target === cb) return;
        _userSelectedChannel = true;
        selectedEntry = entry;
        hydratePlayer(entry);
        saveUiState();
        renderEntries(true);
      };
      const img = row.querySelector(".channel-logo img");
      if (img) {
        img.onerror = () => {
          const box = row.querySelector(".channel-logo");
          if (!box) return;
          box.classList.add("logo-fallback");
          box.innerHTML = `<span>${escapeHtml(channelInitial(entry))}</span>`;
        };
      }
      frag.appendChild(row);
    });
    listEl.appendChild(frag);
    listEl.scrollTop = scrollTop;
    loadMoreBtn.hidden = entries.length <= renderLimit;
    loadMoreBtn.textContent = `Mostrar mais ${Math.min(renderStep, Math.max(0, entries.length - renderLimit)).toLocaleString("pt-BR")} canais`;
    renderSummary();
  }

  // --- Player ------------------------------------------------------------
  function setPlayerLoading(loading) {
    if (loading) {
      playerLoadingEl.hidden = false;
      videoEmptyEl.style.display = "none";
    } else {
      playerLoadingEl.hidden = true;
    }
  }

  function hydratePlayer(entry) {
    mpvFallbackInFlight = false;
    playerTitleEl.textContent = entry.display;
    const logo = entryLogo(entry);
    playerMetaEl.innerHTML = `
      ${logo ? `<span class="badge logo-badge"><img src="${escapeHtml(logo)}" alt="" loading="lazy" referrerpolicy="no-referrer"> logo</span>` : ""}
      <span class="badge">${escapeHtml(entry.group || "sem grupo")}</span>
      <span class="badge">${escapeHtml(entry.source)}</span>
      <span class="badge">${escapeHtml(entry.host || "-")}</span>
      ${entry.language ? `<span class="badge">${escapeHtml(entry.language)}</span>` : ""}
      ${entry.country ? `<span class="badge">${escapeHtml(entry.country)}</span>` : ""}
    `;
    openBtn.href = /^https?:\/\//i.test(entry.url) ? entry.url : "#";
    videoEmptyEl.style.display = "none";
    playerStatusEl.textContent = `Pronto: ${entry.display}`;
    renderSummary();
    if (_userSelectedChannel) {
      playSelected();
    }
  }

  function resetPlayer(message = "Selecione um canal para começar.") {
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
    if (activeHls) {
      activeHls.destroy();
      activeHls = null;
    }
    playerEl.pause();
    playerEl.removeAttribute("src");
    playerEl.load();
    setPlayerLoading(false);
  }

  (async function callBackend(path, payload = {}, method = "POST") {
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
  });

  function _proxiedUrl(url) {
    return hlsProxyAvailable
      ? `/hls-proxy?url=${encodeURIComponent(url)}`
      : url;
  }

  function _tryNativeVideo(url) {
    setPlayerLoading(true);
    playerEl.src = url;
    playerEl
      .play()
      .then(() => {
        setPlayerLoading(false);
        playerStatusEl.textContent =
          "Playback via suporte nativo do navegador.";
      })
      .catch(() => {
        setPlayerLoading(false);
        playerStatusEl.textContent =
          "O navegador não conseguiu tocar o stream. Use Abrir em mpv para playback confiável.";
      });
  }

  function playSelected() {
    if (!selectedEntry) return;
    mpvFallbackInFlight = false;
    stopPlayback();
    setPlayerLoading(true);

    const url = selectedEntry.url;
    const looksHls = /\.m3u8($|\?)/i.test(url);
    // Quando proxy disponível, tentar HLS.js para todos os streams — o proxy
    // detecta se é HLS e faz rewrite do manifest, ou encaminha o stream direto.
    const useHlsJs =
      window.Hls && Hls.isSupported() && (hlsProxyAvailable || looksHls);
    const src = _proxiedUrl(url);

    if (useHlsJs) {
      activeHls = new Hls({ enableWorker: true, lowLatencyMode: true });
      activeHls.loadSource(src);
      activeHls.attachMedia(playerEl);
      activeHls.on(Hls.Events.MANIFEST_PARSED, () => {
        setPlayerLoading(false);
        playerEl.play().catch(() => null);
      });
      activeHls.on(Hls.Events.ERROR, (_, info) => {
        if (!info.fatal) return;
        setPlayerLoading(false);
        const reason = info.details || info.type || "erro desconhecido";
        // Se proxy disponível e HLS.js falhou por não ser HLS, tentar video nativo via proxy
        if (
          hlsProxyAvailable &&
          info.type === Hls.ErrorTypes.NETWORK_ERROR &&
          !looksHls
        ) {
          activeHls?.destroy();
          activeHls = null;
          playerStatusEl.textContent = `Tentando player nativo (stream pode não ser HLS)…`;
          _tryNativeVideo(src);
          return;
        }
        playerStatusEl.textContent = `Falha no browser (${reason}). Use Abrir em mpv para playback confiável.`;
      });
      playerStatusEl.textContent = hlsProxyAvailable
        ? "Conectando via relay HLS local…"
        : "Conectando via HLS.js…";
      return;
    }

    // Fallback direto para video nativo (sem HLS.js)
    _tryNativeVideo(src);
  }

  (async function playInMpv(reason = "") {
    if (!selectedEntry) return;
    if (!backendAvailable) {
      playerStatusEl.textContent =
        "Backend local indisponivel. Rode `streamworks control-room --open` para habilitar mpv.";
      return;
    }
    stopPlayback();
    try {
      const data = await callBackend("/api/play", {
        url: selectedEntry.url,
        title: selectedEntry.display,
      });
      playerStatusEl.textContent = `${reason ? reason + ". " : ""}mpv ativo: ${data.mpv.title || selectedEntry.display}`;
    } catch (error) {
      playerStatusEl.textContent = `Falha ao tocar no mpv: ${error.message}`;
    }
  });

  (async function stopMpv() {
    if (!backendAvailable) return;
    try {
      await callBackend("/api/stop", {});
      playerStatusEl.textContent = "mpv parado.";
    } catch (error) {
      playerStatusEl.textContent = `Falha ao parar mpv: ${error.message}`;
    }
  });

  (async function detectKodi() {
    if (!backendAvailable) {
      kodiBadgeEl.textContent = "offline";
      kodiHintEl.textContent = "Backend local indisponivel.";
      kodiSetupBtn.disabled = true;
      kodiInputstreamsBtn.disabled = true;
      return;
    }
    try {
      const data = await callBackend("/api/kodi/status", {}, "GET");
      const status = data.kodi || {};
      const missing = status.pvr_iptvsimple !== "installed";
      const missingInputs = status.missing_inputstreams || [];
      kodiBadgeEl.textContent = missing
        ? "addon ausente"
        : missingInputs.length
          ? "deps pendentes"
          : "pronto";
      kodiHintEl.textContent = missing
        ? "Instale/ative PVR IPTV Simple Client no Kodi."
        : missingInputs.length
          ? `Instale no Kodi: ${missingInputs.join(", ")}.`
          : `${status.default_playlist_exists ? "Playlist pronta" : "Playlist ausente"} · ${status.default_playlist || ""}`;
      kodiSetupBtn.disabled = false;
      kodiInputstreamsBtn.disabled = missing || !missingInputs.length;
    } catch (error) {
      kodiBadgeEl.textContent = "erro";
      kodiHintEl.textContent = error.message;
      kodiSetupBtn.disabled = true;
      kodiInputstreamsBtn.disabled = true;
    }
  });

  (async function openKodi() {
    if (!backendAvailable) return;
    try {
      const data = await callBackend("/api/kodi/setup", {});
      const status = data.kodi || {};
      kodiBadgeEl.textContent =
        status.pvr_iptvsimple === "missing" ? "addon ausente" : "abrindo";
      kodiHintEl.textContent =
        status.pvr_iptvsimple === "missing"
          ? "Kodi abriu, mas falta instalar o PVR IPTV Simple Client."
          : `Kodi ${status.kodi || "acionado"} com ${status.playlist || "playlist"}.`;
      playerStatusEl.textContent = kodiHintEl.textContent;
    } catch (error) {
      kodiBadgeEl.textContent = "erro";
      kodiHintEl.textContent = error.message;
    }
  });

  (async function installKodiInputstreams() {
    if (!backendAvailable) return;
    kodiInputstreamsBtn.disabled = true;
    kodiHintEl.textContent = "Instalando dependencias inputstream...";
    try {
      const data = await callBackend("/api/kodi/install-inputstreams", {});
      const status = data.kodi?.status || {};
      const missingInputs = status.missing_inputstreams || [];
      kodiBadgeEl.textContent = missingInputs.length
        ? "deps pendentes"
        : "pronto";
      kodiHintEl.textContent = missingInputs.length
        ? `Ainda faltam: ${missingInputs.join(", ")}.`
        : "Dependencias Kodi instaladas e habilitadas.";
      playerStatusEl.textContent = kodiHintEl.textContent;
      await detectKodi();
    } catch (error) {
      kodiBadgeEl.textContent = "erro";
      kodiHintEl.textContent = error.message;
    }
  });

  (async function detectBackend() {
    try {
      const data = await callBackend("/api/state", {}, "GET");
      backendAvailable = true;
      hlsProxyAvailable = Boolean(data.hls_proxy);
      mpvBtn.disabled = false;
      stopMpvBtn.disabled = false;
      backendBadgeEl.textContent = data.mpv?.running
        ? "online + mpv"
        : "online";
      backendHintEl.textContent = hlsProxyAvailable
        ? "Relay local e API /api ativos para playback híbrido."
        : "API ativa, mas sem relay HLS local.";
      if (data.mpv?.running && !data.mpv?.idle) {
        playerStatusEl.textContent = `StreamWorks online. mpv ativo: ${data.mpv.title || data.mpv.path || "tocando"}`;
      } else {
        playerStatusEl.textContent = hlsProxyAvailable
          ? "StreamWorks online com relay HLS local. Clique em um canal para assistir diretamente no browser."
          : "StreamWorks online. Clique em um canal para assistir — sem relay HLS, use mpv se aparecer CORS.";
      }
      await detectKodi();
    } catch {
      backendAvailable = false;
      hlsProxyAvailable = false;
      mpvBtn.disabled = true;
      stopMpvBtn.disabled = true;
      backendBadgeEl.textContent = "offline";
      backendHintEl.textContent =
        "Inicie streamworks control-room --open para habilitar relay HLS e mpv.";
      kodiBadgeEl.textContent = "offline";
      kodiHintEl.textContent = "Inicie o StreamWorks para diagnosticar o Kodi.";
      kodiSetupBtn.disabled = true;
      kodiInputstreamsBtn.disabled = true;
      playerStatusEl.textContent =
        "StreamWorks backend indisponivel. Inicie com `streamworks control-room --open`; sem isso, so o fallback do navegador fica ativo.";
    }
  });

  function renderSummary() {
    const profile = activeProfileConfig();
    const query = searchEl.value.trim();
    libraryMetricEl.textContent = Number(
      data.library?.entries || data.entries.length,
    ).toLocaleString("pt-BR");
    profileMetricEl.textContent = data.profiles.length.toLocaleString("pt-BR");
    visibleMetricEl.textContent = visibleEntryCount.toLocaleString("pt-BR");
    selectionMetricEl.textContent = selectedEntry
      ? selectedEntry.display
      : "Nenhum";
    libraryHintEl.textContent = `${data.library?.label || "biblioteca"} · ${data.generated_at.slice(0, 10)}`;
    visibleHintEl.textContent = profileLabel(profile);
    selectionHintEl.textContent = selectedEntry
      ? `${selectedEntry.group || "sem grupo"} · ${selectedEntry.source || "fonte"}`
      : "Abra um item para tocar";
    activeProfileNameEl.textContent = profile
      ? profile.title
      : "Todos os perfis";
    activeProfileHintEl.textContent =
      profile?.description || "Sem recorte forçado";
    activeSelectionNameEl.textContent = selectedEntry
      ? selectedEntry.display
      : "Nenhum item selecionado";
    activeSelectionHintEl.textContent = selectedEntry
      ? `${selectedEntry.group || "sem grupo"} · ${selectedEntry.source || "fonte"}`
      : "Escolha uma entrada para playback";
    const chips = [];
    if (query) chips.push(`busca: ${query}`);
    if (groupFilterEl.value) chips.push(`grupo: ${groupFilterEl.value}`);
    if (sourceFilterEl.value) chips.push(`fonte: ${sourceFilterEl.value}`);
    if (profile) chips.push(`perfil: ${profile.title}`);
    chips.push(
      `ordem: ${sortFilterEl.options[sortFilterEl.selectedIndex]?.textContent || "título"}`,
    );
    resultsToolbarEl.textContent = chips.join(" · ") || "Sem filtros ativos.";
  }

  // --- Historical charts -------------------------------------------------
  let _chartInstances = {};
  function renderCharts() {
    if (typeof Chart === "undefined") return;
    const history = Array.isArray(data.history) ? data.history : [];
    if (!history.length) return;

    const labels = history.map((h) => {
      if (!h.generated_at) return h.date;
      const instant = new Date(h.generated_at);
      return Number.isNaN(instant.getTime())
        ? h.date
        : instant.toLocaleString("pt-BR", {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          });
    });
    const successRates = history.map((h) => h.success_rate ?? 0);
    const validCounts = history.map((h) => h.valid ?? 0);
    const sourceFailures = history.map((h) => h.sources_failed ?? 0);
    const logoCoverage = history.map((h) => h.logo_coverage_pct ?? 0);

    const baseOptions = {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 400 },
      plugins: { legend: { display: false } },
      scales: {
        x: {
          ticks: { color: "#9da8bb", font: { size: 11 }, maxTicksLimit: 10 },
          grid: { color: "rgba(255,255,255,0.05)" },
        },
        y: {
          ticks: { color: "#9da8bb", font: { size: 11 } },
          grid: { color: "rgba(255,255,255,0.05)" },
        },
      },
    };

    function mkChart(id, type, datasetColor, borderColor, values, yLabel) {
      const canvas = document.getElementById(id);
      if (!canvas) return;
      if (_chartInstances[id]) {
        _chartInstances[id].destroy();
      }
      _chartInstances[id] = new Chart(canvas, {
        type,
        data: {
          labels,
          datasets: [
            {
              data: values,
              backgroundColor: datasetColor,
              borderColor,
              borderWidth: 2,
              pointRadius: 3,
              tension: 0.3,
              fill: type === "line",
            },
          ],
        },
        options: {
          ...baseOptions,
          scales: {
            ...baseOptions.scales,
            y: {
              ...baseOptions.scales.y,
              title: { display: !!yLabel, text: yLabel, color: "#9da8bb" },
            },
          },
        },
      });
    }

    mkChart(
      "successRateChart",
      "line",
      "rgba(167,139,250,0.15)",
      "#a78bfa",
      successRates,
      "%",
    );
    mkChart(
      "validStreamsChart",
      "bar",
      "rgba(52,211,153,0.55)",
      "#34d399",
      validCounts,
      "streams",
    );
    mkChart(
      "sourceFailureChart",
      "bar",
      "rgba(251,113,133,0.55)",
      "#fb7185",
      sourceFailures,
      "sources",
    );
    mkChart(
      "logoCoverageChart",
      "line",
      "rgba(56,189,248,0.15)",
      "#38bdf8",
      logoCoverage,
      "%",
    );
  }

  function signed(value, suffix = "") {
    return typeof value === "number"
      ? `${value >= 0 ? "+" : ""}${value.toFixed(1)}${suffix}`
      : "—";
  }

  function renderPerformance() {
    const performance = data.performance || {};
    const source = data.source_health || {};
    const status = performance.status || "warming_up";
    const labels = {
      healthy: "Catálogo saudável",
      degraded: "Catálogo publicado com degradação",
      critical: "Degradação crítica do catálogo",
      warming_up: "Baseline em formação",
    };
    $("performanceTitle").textContent = labels[status] || "Saúde indisponível";
    $("performanceTitle").dataset.status = status;
    $("qualityScore").textContent =
      `score ${performance.quality_score ?? "—"}/100`;
    $("previousDelta").textContent = signed(
      performance.vs_previous?.valid_delta_pct,
      "%",
    );
    $("baselineDelta").textContent = signed(
      performance.vs_baseline?.valid_delta_pct,
      "%",
    );
    $("baselineHint").textContent =
      `mediana de ${performance.baseline?.runs ?? 0} execuções`;
    $("sourceCoverage").textContent =
      `${source.fetch_usable ?? source.fetch_ok ?? "—"}/${source.fetch_total ?? "—"}`;
    $("sourceCoverageHint").textContent =
      `${source.fetch_failed ?? "—"} falhas reais · ${source.fetch_recovered ?? "—"} recuperadas · ${source.fetch_backoff_skipped ?? "—"} backoff`;
    $("logoCoverage").textContent =
      `${performance.logos?.coverage_pct ?? "—"}%`;
    const durations = data.stage_durations_seconds || {};
    const slowest = Object.keys(durations).sort(
      (a, b) => Number(durations[b] || 0) - Number(durations[a] || 0),
    )[0];
    $("slowestStage").textContent = slowest || "—";
    $("slowestStageHint").textContent = slowest
      ? `${Number(durations[slowest] || 0).toFixed(1)} segundos`
      : "duração indisponível";
    const alerts = $("performanceAlerts");
    alerts.replaceChildren();
    for (const alert of performance.alerts || []) {
      const item = document.createElement("div");
      item.className = `performance-alert ${alert.level || "warning"}`;
      item.textContent = alert.message || alert.code;
      alerts.appendChild(item);
    }
    regressionTableEl.replaceChildren();
    const regressions = source.regressions || [];
    if (!regressions.length) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        '<td colspan="5" class="muted">Nenhuma regressão comparável.</td>';
      regressionTableEl.appendChild(tr);
      return;
    }
    for (const row of regressions.slice(0, 15)) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td><code>${escapeHtml(row.source)}</code></td><td>${row.valid}</td><td class="rate-bad">${signed(row.valid_delta)}</td><td class="rate-bad">${signed(row.rate_delta_pp, "pp")}</td><td>${Number(row.contribution_pct || 0).toFixed(1)}%</td>`;
      regressionTableEl.appendChild(tr);
    }
  }

  // --- Rankings & fetch tables ------------------------------------------
  function renderRanking() {
    rankingTableEl.replaceChildren();
    if (!data.ranking.length) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        '<td colspan="5" class="muted">Sem dados de validação ainda.</td>';
      rankingTableEl.appendChild(tr);
      return;
    }
    for (const row of data.ranking) {
      const rate = typeof row.success_rate === "number" ? row.success_rate : 0;
      const rateClass =
        rate >= 70 ? "rate-good" : rate >= 40 ? "rate-warn" : "rate-bad";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><code>${escapeHtml(row.source || "")}</code></td>
        <td><span class="pill pill-good">${row.valid ?? 0}</span></td>
        <td><span class="pill pill-bad">${row.invalid ?? 0}</span></td>
        <td class="rate-cell ${rateClass}">${rate.toFixed(1)}%</td>
        <td>${row.score ?? ""}</td>`;
      rankingTableEl.appendChild(tr);
    }
  }

  function renderFetch() {
    fetchTableEl.replaceChildren();
    if (!data.fetch.length) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        '<td colspan="4" class="muted">Sem downloads registrados.</td>';
      fetchTableEl.appendChild(tr);
      return;
    }
    const sorted = [...data.fetch].sort(
      (a, b) => (b.lines || 0) - (a.lines || 0),
    );
    for (const row of sorted) {
      const status = String(row.status || "").toLowerCase();
      const pill =
        status === "ok"
          ? "pill-good"
          : status.startsWith("fail")
            ? "pill-bad"
            : "pill-warn";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${escapeHtml(row.group || "")}</td>
        <td><code>${escapeHtml(row.name || "")}</code></td>
        <td><span class="pill ${pill}">${escapeHtml(row.status || "-")}</span></td>
        <td>${(row.lines || 0).toLocaleString("pt-BR")}</td>`;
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

  function saveUiState() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          search: searchEl.value,
          group: groupFilterEl.value,
          source: sourceFilterEl.value,
          sort: sortFilterEl.value,
          profile: activeProfile,
          selectedUrl: selectedEntry?.url || "",
        }),
      );
    } catch {
      // localStorage may be unavailable when opened as a strict local file.
    }
  }

  function restoreUiState() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      searchEl.value = saved.search || "";
      if (saved.group && groups.includes(saved.group))
        groupFilterEl.value = saved.group;
      if (saved.source && sources.includes(saved.source))
        sourceFilterEl.value = saved.source;
      if (saved.sort) sortFilterEl.value = saved.sort;
      if (
        saved.profile &&
        data.profiles.some((profile) => profile.slug === saved.profile)
      ) {
        activeProfile = saved.profile;
      }
      if (saved.selectedUrl) {
        selectedEntry =
          data.entries.find((entry) => entry.url === saved.selectedUrl) || null;
      }
    } catch {
      return;
    }
  }

  function selectEntryByOffset(offset) {
    if (!lastEntries.length) return;
    const currentIndex = Math.max(
      0,
      lastEntries.findIndex((entry) => entry.url === selectedEntry?.url),
    );
    const nextIndex = Math.min(
      lastEntries.length - 1,
      Math.max(0, currentIndex + offset),
    );
    selectedEntry = lastEntries[nextIndex];
    if (nextIndex >= renderLimit) {
      renderLimit = Math.ceil((nextIndex + 1) / renderStep) * renderStep;
    }
    // Autoplay ao navegar por setas somente se o usuário já iniciou playback
    hydratePlayer(selectedEntry);
    saveUiState();
    renderEntries(true);
    requestAnimationFrame(() => {
      listEl
        .querySelector(".entry.active")
        ?.scrollIntoView({ block: "nearest" });
    });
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
    renderLimit = renderStep;
    saveUiState();
    renderProfiles();
    renderEntries();
  };
  loadMoreBtn.onclick = () => {
    renderLimit += renderStep;
    renderEntries(true);
  };
  playBtn.onclick = () => {
    _userSelectedChannel = true;
    playSelected();
  };
  mpvBtn.onclick = () => playInMpv();
  stopMpvBtn.onclick = () => stopMpv();
  kodiSetupBtn.onclick = () => openKodi();
  kodiInputstreamsBtn.onclick = () => installKodiInputstreams();
  searchEl.oninput = () => {
    renderLimit = renderStep;
    saveUiState();
    renderEntries();
  };
  groupFilterEl.onchange = () => {
    renderLimit = renderStep;
    saveUiState();
    renderEntries();
  };
  sourceFilterEl.onchange = () => {
    renderLimit = renderStep;
    saveUiState();
    renderEntries();
  };
  sortFilterEl.onchange = () => {
    renderLimit = renderStep;
    saveUiState();
    renderEntries();
  };
  document.querySelectorAll("[data-search]").forEach((button) => {
    button.addEventListener("click", () =>
      setSearch(button.dataset.search || ""),
    );
  });

  // --- Section navigation -------------------------------------------------
  // O control room deixou de ser um scroll único (hero + player + tabelas +
  // gráficos empilhados): cada grupo vive numa seção alternada pela nav da
  // topbar. O hash preserva a seção entre reloads.
  const sectionNames = ["controle", "fontes", "performance", "historico"];

  function activateSection(name, { updateHistory = false, scroll = true } = {}) {
    if (!sectionNames.includes(name)) name = "controle";
    document.querySelectorAll("[data-section]").forEach((button) => {
      const isActive = button.dataset.section === name;
      button.classList.toggle("active", isActive);
      if (isActive) {
        button.setAttribute("aria-current", "page");
      } else {
        button.removeAttribute("aria-current");
      }
    });
    document.querySelectorAll("[data-section-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.sectionPanel !== name;
    });
    if (updateHistory && `#${name}` !== window.location.hash) {
      history.pushState(null, "", `#${name}`);
    }
    if (name === "historico") {
      // Chart.js mede o canvas no render; a seção nasce hidden (0x0), então ao
      // abrir o Histórico forçamos resize para recalcular o tamanho real.
      requestAnimationFrame(() => {
        Object.values(_chartInstances).forEach((chart) => chart.resize());
      });
    }
    if (scroll) window.scrollTo({ top: 0, behavior: "instant" });
  }

  document.querySelectorAll("[data-section]").forEach((button) => {
    button.addEventListener("click", () =>
      activateSection(button.dataset.section || "controle", { updateHistory: true }),
    );
  });

  // Os atalhos do mobile-dock (#search/#player/#library) vivem na seção
  // Controle: garante que ela esteja visível antes do anchor scroll.
  document.querySelectorAll(".mobile-dock a").forEach((link) => {
    link.addEventListener("click", () => activateSection("controle", { scroll: false }));
  });

  // Restaurar a URL não escreve outro item no histórico. Os anchors de
  // Controle mantêm o scroll nativo; inclusive ao usar Voltar/Avançar.
  function restoreSection() {
    const name = window.location.hash.slice(1);
    if (sectionNames.includes(name) || !name) {
      activateSection(name || "controle", { scroll: false });
    } else if (["search", "player", "library"].includes(name)) {
      activateSection("controle", { scroll: false });
    }
  }
  window.addEventListener("hashchange", restoreSection);

  window.addEventListener("keydown", (event) => {
    const active = document.activeElement;
    const isTyping =
      active &&
      (active === searchEl ||
        ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName) ||
        active.isContentEditable);
    if (isTyping) return;
    if (event.key === "/" && document.activeElement !== searchEl) {
      event.preventDefault();
      activateSection("controle", { updateHistory: true });
      searchEl.focus();
      searchEl.select();
      return;
    }
    // Não capturar setas/Enter dos botões de navegação nem iniciar playback
    // enquanto o usuário consulta tabelas e gráficos de outra seção.
    if (document.querySelector('[data-section-panel="controle"]').hidden) return;
    if (active?.closest("button, a")) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      selectEntryByOffset(1);
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      selectEntryByOffset(-1);
    }
    if (event.key === "Enter" && selectedEntry) {
      event.preventDefault();
      _userSelectedChannel = true;
      playSelected();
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
  renderPerformance();
  renderCharts();
  renderEntries();
  restoreSection();

  if (!data.entries.length) {
    resetPlayer();
  }
})();
