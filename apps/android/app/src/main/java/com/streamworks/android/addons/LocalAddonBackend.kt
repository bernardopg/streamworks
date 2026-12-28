package com.streamworks.android.addons

import android.content.Context
import com.streamworks.android.data.AddonBackend
import com.streamworks.android.data.AddonCatalogRow
import com.streamworks.android.data.AddonCatalogs
import com.streamworks.android.data.AddonItem
import com.streamworks.android.data.AddonListInfo
import com.streamworks.android.data.AddonMeta
import com.streamworks.android.data.AddonNeedsConfiguration
import com.streamworks.android.data.MissingCatalog
import com.streamworks.android.data.UnansweredAddon
import com.streamworks.android.data.AddonPage
import com.streamworks.android.data.AddonPreferences
import com.streamworks.android.data.AddonSearch
import com.streamworks.android.data.AddonSearchRow
import com.streamworks.android.data.AddonVideo
import com.streamworks.android.data.AddonsInstalled
import com.streamworks.android.data.InstalledAddon
import java.io.File
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.security.SecureRandom
import java.util.Collections
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import com.streamworks.android.data.AddonStream as PlayerStream
import com.streamworks.android.data.AddonSubtitle as PlayerSubtitle

/**
 * ADD-05/ADD-09: addons e listas sem servidor, direto do aparelho.
 *
 * Mesmas regras do servidor (`src/addon_hub.py`, `src/addon_lists.py`):
 * contrato validado por [AddonContract], rede por [AddonNet] (sem rede da
 * casa sem liberação), streams na mesma ordem (toca, mesmo release do
 * episódio anterior, qualidade, áudio preferido), adulto escondido e
 * torrent listado mas não tocado. A URL do addon e a da lista ficam em
 * [LocalAddonRegistry], cifradas; a tela recebe só nome, estado e contagens.
 */
class LocalAddonBackend(
    private val registry: LocalAddonRegistry,
    private val lists: LocalListStore,
    private val net: AddonNet,
    private val allowLocal: () -> Boolean,
    private val subtitleDir: File,
    private val scope: CoroutineScope,
    private val clock: () -> Long = System::currentTimeMillis,
) : AddonBackend {
    private val refreshing = Collections.synchronizedSet(HashSet<String>())

    private fun manifestOf(addon: LocalAddon): AddonManifest? =
        if (addon.kind != "addon") null else runCatching { AddonContract.parseManifest(addon.manifest) }.getOrNull()

    /** Habilitados, na ordem do usuário; addon adulto só com liberação. */
    private fun active(): List<Pair<LocalAddon, AddonManifest?>> = registry.all()
        .filter { it.enabled }
        .map { it to manifestOf(it) }
        .filter { (addon, manifest) -> addon.kind != "addon" || (manifest != null && (!manifest.adult || addon.adultAllowed)) }

    private fun listKey(addon: LocalAddon) = addon.key.removePrefix(LIST_PREFIX)

    // -- catálogo -------------------------------------------------------------

    override suspend fun addonCatalogs(): AddonCatalogs = withContext(Dispatchers.IO) {
        val rows = active().flatMap { (addon, manifest) ->
            if (manifest == null) {
                val info = lists.info(listKey(addon)) ?: return@flatMap emptyList()
                refreshIfStale(addon, info)
                LIST_ROWS.filter { (_, _, _, count) -> count(info) > 0 }.map { (type, id, label, _) ->
                    AddonCatalogRow(
                        addon = addon.key, type = type, id = id, addon_name = addon.name, name = label, search = true,
                        section = CinemaSections.forCatalog(type),
                    )
                } + info.sectionIds.map { section ->
                    // Os títulos continuam em Filmes e Séries; a seção é mais uma porta.
                    AddonCatalogRow(
                        addon = addon.key, type = section, id = section, addon_name = addon.name,
                        name = CinemaSections.LABELS.getValue(section), search = true, section = section,
                    )
                }
            } else {
                manifest.catalogs.filter { catalog -> catalog.required.all { it == "search" } }.map { catalog ->
                    AddonCatalogRow(
                        addon = addon.key, type = catalog.type, id = catalog.id, addon_name = manifest.name,
                        name = catalog.name, search = "search" in catalog.extra, search_only = "search" in catalog.required,
                        section = CinemaSections.forCatalog(catalog.type, catalog.name, catalog.id),
                    )
                }
            }
        }
        AddonCatalogs(ok = true, catalogs = rows, sections = CinemaSections.present(rows.filter { !it.search_only }.map { it.section }))
    }

    override suspend fun addonCatalog(row: AddonCatalogRow): AddonPage = withContext(Dispatchers.IO) {
        val active = active()
        val addon = active.firstOrNull { it.first.key == row.addon }?.first
            ?: return@withContext AddonPage(error = "addon não instalado")
        try {
            AddonPage(ok = true, items = catalogItems(addon, row.type, row.id, row.query, active.mapNotNull { it.second }))
        } catch (error: CancellationException) {
            throw error
        } catch (error: Exception) {
            failed(addon, error)
            AddonPage(error = error.message.orEmpty(), unanswered = listOf(
                UnansweredAddon(row.addon, row.addon_name, catalogs = listOf(MissingCatalog(row.type, row.id, row.section))),
            ))
        }
    }

    private suspend fun catalogItems(
        addon: LocalAddon, type: String, id: String, search: String, manifests: List<AddonManifest>,
    ): List<AddonItem> {
        if (addon.kind != "addon") {
            val key = listKey(addon)
            if (type in CinemaSections.LABELS) {
                return if (id == type) lists.sectionPage(key, type, search).map { item -> item.toAddonItem(key) } else emptyList()
            }
            val kind = LIST_ROWS.firstOrNull { it.first == type && it.second == id }?.let { LIST_KIND.getValue(type) } ?: return emptyList()
            return lists.page(key, kind, search = search).map { item -> item.toAddonItem(key) }
        }
        val raw = net.get(
            AddonContract.resourceUrl(addon.base, "catalog", type, id, if (search.isEmpty()) emptyMap() else mapOf("search" to search)),
            AddonContract.RESPONSE_MAX_BYTES,
        )
        // Sem VOD da casa, só a ausência de um provedor é conclusiva.
        // Reuse os manifestos da fileira ou da busca, sem sondar streams por título.
        val items = AddonContract.parseCatalog(raw.decodeToString()).map { item ->
            val unavailable = (item.type == "movie" || item.type == "series") &&
                manifests.none { AddonContract.supports(it, "stream", item.type, item.id) }
            item.toAddonItem(source = if (unavailable) "none" else null)
        }
        succeeded(addon)
        return items
    }

    override suspend fun addonSearch(query: String): AddonSearch = withContext(Dispatchers.IO) {
        val text = query.trim()
        require(text.length in 2..200) { "Busca curta demais" }
        val active = active()
        val manifests = active.mapNotNull { it.second }
        val targets = active.flatMap { (addon, manifest) ->
            if (manifest == null) LIST_ROWS.map { (type, id, _, _) -> Triple(addon, type, id) }
            else manifest.catalogs.filter { "search" in it.extra && it.required.all { name -> name == "search" } }
                .map { Triple(addon, it.type, it.id) }
        }.take(MAX_SEARCH_CATALOGS)
        val rows = coroutineScope {
            targets.map { (addon, type, id) ->
                async {
                    try { catalogItems(addon, type, id, text, manifests) } catch (error: CancellationException) { throw error }
                    catch (_: Exception) { null }
                }
            }.awaitAll()
        }
        val missing = targets.mapIndexedNotNull { index, (addon, type, id) ->
            if (rows[index] != null) null else UnansweredAddon(
                addon.key, manifestOf(addon)?.name ?: addon.name, catalogs = listOf(MissingCatalog(type, id)),
            )
        }
        AddonSearch(ok = true, rows = rows.filterNotNull().filter { it.isNotEmpty() }.map { AddonSearchRow(it) }, unanswered = missing)
    }

    override suspend fun addonMeta(type: String, id: String): AddonMeta? = withContext(Dispatchers.IO) {
        listRef(id)?.let { (key, kind, own) ->
            if (kind == "series") {
                val episodes = lists.episodes(key, own)
                val first = episodes.firstOrNull() ?: return@withContext null
                return@withContext AddonMeta(
                    id = id, type = "series", name = first.series, poster = first.logo,
                    genres = listOfNotNull(first.group.ifBlank { null }),
                    videos = episodes.distinctBy { it.season to it.episode }.map { episode ->
                        AddonVideo(id = "$LIST_ID${key}:ep:${episode.id}", title = episode.name, season = episode.season, episode = episode.episode)
                    },
                )
            }
            val item = lists.item(key, LIST_KIND[type] ?: return@withContext null, own) ?: return@withContext null
            // ADD-22: filme de conta Xtream ganha a sinopse e a capa do painel ao abrir a ficha.
            val sheet = if (type == "movie") xtreamMovieSheet(registry.get(LIST_PREFIX + key), item.url) else null
            return@withContext AddonMeta(
                id = id, type = type, name = item.name, poster = item.logo.ifEmpty { sheet?.second.orEmpty() },
                description = sheet?.first.orEmpty(), genres = listOfNotNull(item.group.ifBlank { null }),
            )
        }
        for ((addon, manifest) in active()) {
            if (manifest == null || !AddonContract.supports(manifest, "meta", type, id)) continue
            val meta = try {
                AddonContract.parseMeta(net.get(AddonContract.resourceUrl(addon.base, "meta", type, id), AddonContract.RESPONSE_MAX_BYTES).decodeToString())
                    .also { succeeded(addon) }
            } catch (error: CancellationException) { throw error } catch (error: Exception) { failed(addon, error); null } ?: continue
            return@withContext AddonMeta(
                id = meta.preview.id, type = meta.preview.type, name = meta.preview.name, poster = meta.preview.poster,
                description = meta.preview.description, genres = meta.preview.genres,
                videos = meta.videos.map { AddonVideo(it.id, it.title, it.season, it.episode) },
            )
        }
        null
    }

    /**
     * Sinopse e capa de um filme da conta Xtream (`get_vod_info`), pedidas ao
     * painel na hora de abrir a ficha. Falha ou painel sem a API: ficha sem
     * sinopse. As fichas de série ficam com o servidor: precisam da lista
     * inteira de séries do painel (10 MB numa conta real).
     */
    private suspend fun xtreamMovieSheet(addon: LocalAddon?, streamUrl: String): Pair<String, String>? {
        if (addon?.kind != "xtream") return null
        val account = xtreamAccount(addon.base) ?: return null
        val id = Regex("/(\\d{1,12})(?:\\.[A-Za-z0-9]{1,5})?$").find(streamUrl.substringBefore('?'))?.groupValues?.get(1) ?: return null
        val url = "${account.first}/player_api.php?username=${account.second}&password=${account.third}&action=get_vod_info&vod_id=$id"
        return try {
            var body = ByteArray(0)
            net.download(url, VOD_INFO_MAX_BYTES, VOD_INFO_TIMEOUT_SECONDS, allowHttp = true, who = NetTarget.LIST) { input -> body = input.readBytes() }
            val info = (Json.parseToJsonElement(body.decodeToString()) as? JsonObject)?.get("info") as? JsonObject ?: return null
            fun text(vararg names: String) = names.firstNotNullOfOrNull { name ->
                (info[name] as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()?.takeIf { it.isNotEmpty() }
            }.orEmpty()
            val poster = text("movie_image", "cover").takeIf { (it.startsWith("https://") || it.startsWith("http://")) && it.length < 1000 }.orEmpty()
            text("plot", "description").take(2000) to poster
        } catch (error: CancellationException) { throw error } catch (_: Exception) { null }
    }

    // -- streams e legendas ----------------------------------------------------

    override suspend fun addonStreams(type: String, id: String, audio: String, binge: String): List<PlayerStream> = withContext(Dispatchers.IO) {
        listRef(id)?.let { (key, kind, own) -> return@withContext listStreams(key, kind, own) }
        val found = coroutineScope {
            active().filter { (_, manifest) -> manifest != null && AddonContract.supports(manifest, "stream", type, id) }
                .map { (addon, manifest) ->
                    async {
                        try {
                            val raw = net.get(AddonContract.resourceUrl(addon.base, "stream", type, id), AddonContract.RESPONSE_MAX_BYTES)
                            succeeded(addon)
                            Triple(addon, manifest!!, AddonContract.parseStreams(raw.decodeToString()))
                        } catch (error: CancellationException) { throw error } catch (error: Exception) { failed(addon, error); null }
                    }
                }.awaitAll().filterNotNull()
        }
        val streams = found.flatMap { (addon, manifest, items) ->
            val adultAllowed = manifest.adult && addon.adultAllowed
            items.filter { adultAllowed || !LocalListStore.looksAdult(listOf(it.name, it.title, it.filename, it.url).joinToString(" ")) }
                .map { it.toPlayer(manifest.name) }
        }.take(AddonContract.MAX_STREAMS)
        sortStreams(streams, audio, binge)
    }

    private fun listStreams(key: String, kind: String, own: String): List<PlayerStream> {
        val name = registry.get(LIST_PREFIX + key)?.name.orEmpty()
        val items = when (kind) {
            "ep" -> lists.copies(key, own)
            "tv", "movie" -> listOfNotNull(lists.item(key, kind, own))
            else -> emptyList()
        }
        // A fonte principal e as alternativas (lista do Saimo), com o rótulo.
        return items.flatMap { item ->
            item.sources.map { source ->
                val title = if (source.label.isEmpty()) item.name else "${item.name} · ${source.label}"
                PlayerStream(
                    // O seletor de fontes mostra "lista · nome": o rótulo da fonte entra ali.
                    kind = "url", name = source.label.ifEmpty { name }, title = title, url = source.url, headers = source.headers,
                    quality = AddonContract.streamQuality(title), audio = AddonContract.streamAudio(title),
                    addon_name = name, playable = reachable(source.url), reason = if (reachable(source.url)) "" else PRIVATE_REASON,
                    clear_keys = source.clearKeys,
                )
            }
        }
    }

    private fun AddonStream.toPlayer(addonName: String): PlayerStream {
        val text = listOf(name, title, filename).joinToString(" ")
        val playable = kind == "url" && reachable(url)
        return PlayerStream(
            kind = kind, name = name, title = title, url = url, quality = AddonContract.streamQuality(text),
            audio = AddonContract.streamAudio(text), headers = headers, addon_name = addonName, playable = playable,
            reason = when {
                kind == "infoHash" -> TORRENT_REASON
                kind == "url" && !playable -> PRIVATE_REASON
                else -> ""
            },
            subtitles = subtitles.map { PlayerSubtitle(it.url, it.lang, languageLabel(it.lang)) }.sortedBy { languageRank(it.lang) },
            binge_group = bingeGroup,
            clear_keys = clearKeys,
        )
    }

    /** O player abre o stream direto: sem liberação, nada de rede da casa por IP. */
    private fun reachable(url: String): Boolean {
        val parsed = url.toHttpUrlOrNull() ?: return false
        return allowLocal() || !AddonNet.isLocalHost(parsed.host)
    }

    override suspend fun addonSubtitles(type: String, id: String): List<PlayerSubtitle> = withContext(Dispatchers.IO) {
        if (listRef(id) != null) return@withContext emptyList()
        coroutineScope {
            active().filter { (_, manifest) -> manifest != null && AddonContract.supports(manifest, "subtitles", type, id) }
                .map { (addon, _) ->
                    async {
                        try {
                            AddonContract.parseSubtitles(
                                net.get(AddonContract.resourceUrl(addon.base, "subtitles", type, id), AddonContract.RESPONSE_MAX_BYTES).decodeToString(),
                            ).also { succeeded(addon) }
                        } catch (error: CancellationException) { throw error } catch (error: Exception) { failed(addon, error); emptyList() }
                    }
                }.awaitAll().flatten()
        }.distinctBy { it.url }.map { PlayerSubtitle(it.url, it.lang, languageLabel(it.lang)) }.sortedBy { languageRank(it.lang) }
    }

    /**
     * Baixa as legendas para o cache, em UTF-8 (legenda em Latin-1 é comum), e
     * entrega o arquivo ao player. Só as primeiras, em português primeiro: a
     * caixa de 1 GB não precisa de 40 legendas de um filme.
     */
    override suspend fun subtitleTracks(originals: List<PlayerSubtitle>): Map<String, String> = withContext(Dispatchers.IO) {
        subtitleDir.mkdirs()
        val gate = Semaphore(4)
        val picked = originals.distinctBy { it.url }.sortedBy { languageRank(it.lang) }.take(MAX_SUBTITLE_DOWNLOADS)
        val result = coroutineScope {
            picked.map { subtitle ->
                async {
                    gate.withPermit {
                        try { subtitle.url to subtitleFile(subtitle.url) } catch (error: CancellationException) { throw error } catch (_: Exception) { null }
                    }
                }
            }.awaitAll().filterNotNull().toMap()
        }
        subtitleDir.listFiles()?.sortedByDescending { it.lastModified() }?.drop(MAX_SUBTITLE_FILES)?.forEach { it.delete() }
        result
    }

    private suspend fun subtitleFile(url: String): String {
        val text = decodeSubtitle(net.get(url, SUBTITLE_MAX_BYTES))
        val extension = if (text.trimStart().startsWith("WEBVTT")) "vtt" else "srt"
        val file = File(subtitleDir, "${LocalListStore.digest(url)}.$extension")
        file.writeText(text)
        return file.toURI().toString()
    }

    // -- gestão ---------------------------------------------------------------

    override suspend fun addonsInstalled(): AddonsInstalled = withContext(Dispatchers.IO) {
        val all = registry.all()
        AddonsInstalled(
            ok = true,
            can_manage = true,
            addons = all.map { addon ->
                val manifest = manifestOf(addon)
                InstalledAddon(
                    id = addon.key,
                    name = if (manifest == null) addon.name else manifest.name,
                    description = manifest?.description.orEmpty(),
                    version = manifest?.version.orEmpty(),
                    enabled = addon.enabled,
                    health = if (addon.failures == 0) "ok" else "degraded",
                    adult = manifest?.adult == true,
                    p2p = manifest?.p2p == true,
                    catalogs = manifest?.catalogs?.size ?: 0,
                    resources = manifest?.resources?.map { it.name }.orEmpty(),
                    last_error_message = addon.lastError,
                    configurable = manifest?.configurable == true,
                )
            },
            lists = all.filter { it.kind != "addon" }.associate { addon ->
                val info = lists.info(listKey(addon))
                addon.key to AddonListInfo(kind = addon.kind, live = info?.live ?: 0, movies = info?.movies ?: 0, series = info?.series ?: 0, error = addon.lastError)
            },
        )
    }

    override suspend fun addonInstall(url: String) = withContext(Dispatchers.IO) {
        val base = AddonContract.normalizeBaseUrl(url)
        val raw = net.get(AddonContract.manifestUrl(base), MANIFEST_MAX_BYTES).decodeToString()
        val manifest = AddonContract.parseManifest(raw)
        if (manifest.configurationRequired) {
            throw AddonNeedsConfiguration("o addon precisa ser configurado antes de instalar", AddonContract.configureUrl(base))
        }
        if (manifest.id.startsWith(LIST_PREFIX)) throw AddonContractException("id de addon reservado")
        registry.put(LocalAddon(key = manifest.id, base = base, manifest = raw, installedAt = clock()))
    }

    override suspend fun addonConfigure(id: String): String {
        val addon = registry.get(id) ?: throw AddonContractException("addon não instalado")
        if (manifestOf(addon)?.configurable != true) throw AddonContractException("este addon não tem página de configuração")
        return AddonContract.configureUrl(addon.base)
    }

    override suspend fun addonListCreate(name: String, url: String) = createList("m3u", name, listUrl(url))

    override suspend fun addonAccountCreate(name: String, server: String, username: String, password: String) {
        require(username.isNotBlank() && password.isNotEmpty()) { "Informe usuário e senha da conta" }
        createList("xtream", name, xtreamUrl(server, username.trim(), password))
    }

    private suspend fun createList(kind: String, name: String, url: String) = withContext(Dispatchers.IO) {
        val label = name.trim()
        require(label.length in 1..60) { "Dê um nome à lista" }
        if (registry.all().count { it.kind != "addon" } >= MAX_LISTS) throw AddonContractException("limite de $MAX_LISTS listas")
        val key = newKey()
        try {
            // Pasta do Saimo colada como lista: o card diz o que ela é.
            val stored = if (download(key, url)) "saimo" else kind
            registry.put(LocalAddon(key = LIST_PREFIX + key, base = url, manifest = "", kind = stored, name = label, installedAt = clock()))
        } catch (error: Throwable) {
            lists.forget(key)
            throw error
        }
    }

    /** Baixa e guarda a lista; `true` quando ela entrou como endereço do Saimo. */
    private suspend fun download(key: String, url: String): Boolean {
        try {
            net.download(url, LIST_MAX_BYTES, LIST_TIMEOUT_SECONDS, allowHttp = true, who = NetTarget.LIST) { input -> lists.store(key, input) }
            return false
        } catch (error: CancellationException) { throw error } catch (error: Exception) {
            // ADD-22: o endereço do Saimo é uma pasta, não um arquivo. Quando a
            // lista falha e a URL não aponta para um arquivo, lê `canais.txt` e
            // `radios.txt` dali. O acervo de filmes e séries (perto de 500 mil
            // linhas em 185 arquivos) só entra pelo servidor.
            if (!isFolderUrl(url) || !downloadSaimo(key, url)) throw error
            return true
        }
    }

    private suspend fun downloadSaimo(key: String, folder: String): Boolean {
        val base = if (folder.endsWith("/")) folder else "$folder/"
        suspend fun file(name: String): List<ListItem>? = try {
            var items: List<ListItem> = emptyList()
            net.download(base + name, SAIMO_FILE_MAX_BYTES, LIST_TIMEOUT_SECONDS, allowHttp = true, who = NetTarget.LIST) { input ->
                val lines = input.bufferedReader(Charsets.UTF_8).limitedLines()
                items = (if (name == "radios.txt") ListFormats.parseSaimoRadios(lines) else ListFormats.parseSaimoChannels(lines)).toList()
            }
            items
        } catch (error: AddonNetException) {
            if (error.category == "http_404") null else throw error
        }
        val channels = file("canais.txt") ?: run {
            // Só o acervo (filmes e séries): perto de 500 mil linhas em 185
            // arquivos, acima do teto de itens do aparelho. Diz por que não entra.
            if (file("indice.txt") != null) {
                throw AddonContractException("o acervo de filmes e séries do Saimo só entra pelo servidor do StreamWorks")
            }
            return false
        }
        val radios = file("radios.txt").orEmpty()
        lists.storeItems(key, (channels + radios).asSequence(), ListFormats.SAIMO)
        return true
    }

    /** Releitura a cada 12 horas, em segundo plano; falha mantém o conteúdo anterior. */
    private fun refreshIfStale(addon: LocalAddon, info: ListInfo) {
        if (clock() - info.refreshedAt < REFRESH_MILLIS || !refreshing.add(addon.key)) return
        scope.launch {
            try {
                download(listKey(addon), addon.base)
                // Lista removida enquanto era relida: o que a releitura gravou sai.
                if (registry.get(addon.key) == null) lists.forget(listKey(addon))
                runCatching { registry.update(addon.key) { it.copy(failures = 0, lastError = "") } }
            } catch (error: CancellationException) { throw error } catch (error: Exception) {
                runCatching { registry.update(addon.key) { it.copy(failures = it.failures + 1, lastError = errorMessage(error)) } }
            } finally {
                refreshing.remove(addon.key)
            }
        }
    }

    override suspend fun addonSetEnabled(id: String, enabled: Boolean) = withContext(Dispatchers.IO) {
        registry.update(id) { it.copy(enabled = enabled) }
    }

    override suspend fun addonRemove(id: String) = withContext(Dispatchers.IO) {
        val addon = registry.get(id) ?: throw AddonContractException("addon não instalado")
        registry.remove(id)
        if (addon.kind != "addon") lists.forget(listKey(addon))
    }

    private fun succeeded(addon: LocalAddon) {
        if (addon.failures != 0) runCatching { registry.update(addon.key) { it.copy(failures = 0, lastError = "") } }
    }

    private fun failed(addon: LocalAddon, error: Exception) {
        runCatching { registry.update(addon.key) { it.copy(failures = it.failures + 1, lastError = errorMessage(error)) } }
    }

    companion object {
        const val LIST_PREFIX = "lista."
        private const val LIST_ID = "lista:"
        const val MAX_LISTS = 8
        const val LIST_MAX_BYTES = 256L * 1024 * 1024
        /** Cada arquivo do endereço do Saimo (o `canais.txt` publicado tem perto de 170 KB). */
        const val SAIMO_FILE_MAX_BYTES = 16L * 1024 * 1024
        const val LIST_TIMEOUT_SECONDS = 180L
        const val MANIFEST_MAX_BYTES = 256 * 1024
        const val SUBTITLE_MAX_BYTES = 2 * 1024 * 1024
        const val MAX_SUBTITLE_DOWNLOADS = 8
        const val MAX_SUBTITLE_FILES = 40
        const val MAX_SEARCH_CATALOGS = 16
        const val REFRESH_MILLIS = 12L * 3600 * 1000
        const val TORRENT_REASON = "torrent precisa de um resolvedor (debrid ou motor), ainda indisponível"
        const val PRIVATE_REASON = "endereço de rede interna; libere a rede local em Addons para tocar"
        private val KEY_PART = Regex("^[a-f0-9]{10}$")
        private val OWN_PART = Regex("^[0-9a-f]{16}$")

        /** Tipo, id da fileira, nome e contagem da fileira de uma lista. */
        private val LIST_ROWS: List<Quad> = listOf(
            Quad("tv", "canais", "Canais") { it.live },
            Quad("movie", "filmes", "Filmes") { it.movies },
            Quad("series", "series", "Séries") { it.series },
        )
        private val LIST_KIND = mapOf("tv" to "tv", "movie" to "movie", "series" to "episode")

        private val LANGUAGE_LABELS = mapOf(
            "pt" to "Português", "por" to "Português", "pob" to "Português", "pt-br" to "Português",
            "en" to "Inglês", "eng" to "Inglês", "es" to "Espanhol", "spa" to "Espanhol",
            "fr" to "Francês", "fre" to "Francês", "fra" to "Francês", "it" to "Italiano", "ita" to "Italiano",
            "de" to "Alemão", "ger" to "Alemão", "deu" to "Alemão", "ja" to "Japonês", "jpn" to "Japonês",
            "ko" to "Coreano", "kor" to "Coreano",
        )
        private val LANGUAGE_ORDER = listOf("Português", "Inglês", "Espanhol")

        fun languageLabel(code: String) = LANGUAGE_LABELS[code.lowercase()] ?: code.uppercase()
        fun languageRank(code: String) = LANGUAGE_ORDER.indexOf(languageLabel(code)).takeIf { it >= 0 } ?: 99

        /** Toca primeiro; depois mesmo release do episódio anterior, qualidade e áudio preferido. */
        fun sortStreams(streams: List<PlayerStream>, audio: String, binge: String): List<PlayerStream> =
            streams.sortedWith(
                compareBy<PlayerStream> { if (it.playable) 0 else 1 }
                    .thenBy { if (binge.isNotEmpty() && it.binge_group == binge) 0 else 1 }
                    .thenByDescending { AddonContract.QUALITY_RANK[it.quality] ?: 0 }
                    .thenBy { if (audio.isEmpty() || it.audio == audio || it.audio == "dual") 0 else 1 },
            )

        /** `lista:<chave>:<tipo>:<id>`, ou `null` para id de addon. */
        fun listRef(id: String): Triple<String, String, String>? {
            if (!id.startsWith(LIST_ID)) return null
            val parts = id.removePrefix(LIST_ID).split(':')
            if (parts.size != 3 || !KEY_PART.matches(parts[0]) || !OWN_PART.matches(parts[2])) return null
            return Triple(parts[0], parts[1], parts[2]).takeIf { it.second in setOf("tv", "movie", "series", "ep") }
        }

        const val VOD_INFO_MAX_BYTES = 1024L * 1024
        const val VOD_INFO_TIMEOUT_SECONDS = 8L

        /** `(raiz, usuário, senha)` da lista de uma conta Xtream, já codificados; nulo se não for conta. */
        fun xtreamAccount(url: String): Triple<String, String, String>? {
            val parsed = url.toHttpUrlOrNull() ?: return null
            if (!parsed.encodedPath.endsWith("/get.php")) return null
            val user = parsed.queryParameter("username").orEmpty()
            val secret = parsed.queryParameter("password").orEmpty()
            if (user.isEmpty() || secret.isEmpty()) return null
            fun encode(value: String) = java.net.URLEncoder.encode(value, "UTF-8")
            return Triple("${parsed.scheme}://${parsed.host}:${parsed.port}", encode(user), encode(secret))
        }

        /** A URL aponta para uma pasta (sem arquivo nem consulta)? */
        fun isFolderUrl(url: String): Boolean {
            val path = url.substringAfter("://").substringAfter('/', "")
            return '?' !in url && (path.isEmpty() || path.endsWith("/"))
        }

        fun listUrl(raw: String): String {
            val url = raw.trim()
            val parsed = url.toHttpUrlOrNull()
            require(parsed != null && url.length <= 2000 && parsed.username.isEmpty() && parsed.password.isEmpty()) {
                "Cole a URL da lista (http://… ou https://…)"
            }
            return url
        }

        /** Mesmo `get.php` que o servidor monta para a conta (`m3u_plus`, TS). */
        fun xtreamUrl(server: String, username: String, password: String): String {
            val parsed = server.trim().trimEnd('/').toHttpUrlOrNull()
            require(parsed != null && parsed.encodedPath in setOf("", "/") && parsed.query == null && parsed.username.isEmpty()) {
                "Informe o servidor da conta (http://servidor:porta)"
            }
            return parsed.newBuilder().encodedPath("/get.php")
                .addQueryParameter("username", username).addQueryParameter("password", password)
                .addQueryParameter("type", "m3u_plus").addQueryParameter("output", "ts").build().toString()
        }

        /** UTF-8 quando é; senão Windows-1252, o comum em legenda brasileira antiga. */
        fun decodeSubtitle(raw: ByteArray): String {
            val body = if (raw.size >= 3 && raw[0] == 0xEF.toByte() && raw[1] == 0xBB.toByte() && raw[2] == 0xBF.toByte()) raw.copyOfRange(3, raw.size) else raw
            return try {
                Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(body)).toString()
            } catch (_: CharacterCodingException) {
                String(body, charset("windows-1252"))
            }
        }

        private fun errorMessage(error: Exception): String = when (error) {
            is AddonNetException, is AddonContractException -> error.message.orEmpty()
            else -> "não foi possível ler o addon"
        }.take(200)

        private fun newKey(): String = ByteArray(5).also(SecureRandom()::nextBytes).joinToString("") { "%02x".format(it) }

        @Volatile private var instance: LocalAddonBackend? = null

        fun get(context: Context): LocalAddonBackend = instance ?: synchronized(this) {
            instance ?: create(context.applicationContext).also { instance = it }
        }

        private fun create(context: Context): LocalAddonBackend {
            val prefs = AddonPreferences(context)
            val allow = { prefs.allowLocal }
            return LocalAddonBackend(
                registry = LocalAddonRegistry(context),
                lists = LocalListStore(File(context.filesDir, "addon-lists")),
                net = AddonNet(allow, localPermitted = { LocalNetworkPermission.granted(context) }),
                allowLocal = allow,
                subtitleDir = File(context.cacheDir, SUBTITLE_DIR),
                scope = CoroutineScope(SupervisorJob() + Dispatchers.IO),
            )
        }

        const val SUBTITLE_DIR = "addon-subtitles"
    }
}

private data class Quad(val first: String, val second: String, val third: String, val fourth: (ListInfo) -> Int)

private fun ListItem.toAddonItem(key: String): AddonItem = when (kind) {
    "episode" -> AddonItem(id = "lista:$key:series:$seriesId", type = "series", name = series, poster = logo, genres = listOfNotNull(group.ifBlank { null }))
    else -> AddonItem(id = "lista:$key:$kind:$id", type = kind, name = name, poster = logo, genres = listOfNotNull(group.ifBlank { null }))
}

private fun AddonPreview.toAddonItem(source: String?) =
    AddonItem(id = id, type = type, name = name, poster = poster, release_info = releaseInfo, genres = genres, description = description, source = source)
