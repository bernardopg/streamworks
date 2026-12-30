package com.streamworks.android.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.streamworks.android.catalog.PublishedCatalogClient
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.ADDON_ID_PREFIX
import com.streamworks.android.data.AddonNeedsConfiguration
import com.streamworks.android.data.AddonPreferences
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.PipelineStats
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodSource
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.VodSeason
import com.streamworks.android.data.AddonCatalogRow
import com.streamworks.android.data.AddonCatalogs
import com.streamworks.android.data.AddonSection
import com.streamworks.android.data.AddonMeta
import com.streamworks.android.data.AddonListInfo
import com.streamworks.android.data.InstalledAddon
import com.streamworks.android.data.MAX_ADDON_ROWS
import com.streamworks.android.data.addonRef
import com.streamworks.android.data.playerStreams
import com.streamworks.android.data.registerSubtitles
import com.streamworks.android.data.subtitlesFor
import com.streamworks.android.data.AddonBackend
import com.streamworks.android.addons.LocalAddonBackend
import com.streamworks.android.data.VodEpisodes
import com.streamworks.android.data.episodes
import com.streamworks.android.data.seasons
import com.streamworks.android.data.toPlaybackGroup
import com.streamworks.android.data.toVodTitle
import com.streamworks.android.data.unplayableReason
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

data class RemoteHubState(
    val kind: String = "movies", val query: String = "", val offset: Int = 0, val total: Int = 0,
    val loading: Boolean = false, val error: String? = null, val items: List<VodTitle> = emptyList(),
    val series: VodTitle? = null, val seasons: List<VodSeason> = emptyList(), val season: Int? = null,
    val stats: PipelineStats? = null, val message: String? = null,
    /** O último título aberto no player; muda sozinho quando o episódio seguinte entra. */
    val playing: VodTitle? = null,
    /** O servidor tem addons com catálogo: a aba Addons aparece no Cinema. */
    val hasAddons: Boolean = false,
    /** ADD-23: seções com fileira de addon e a escolhida na aba Addons (vazia: tudo). */
    val sections: List<AddonSection> = emptyList(),
    val section: String = "",
    /** Aba Addons: há fileiras que a grade ainda não pediu. */
    val moreAddonRows: Boolean = false,
    val missingRows: List<AddonCatalogRow> = emptyList(),
    /** Consultando os addons pelos streams do título aberto na ficha. */
    val resolving: Boolean = false,
    /** Por que o título da ficha não tocou (nenhum stream, só torrent...). */
    val notice: String? = null,
    /** Gestão (ADD-05): os addons do servidor e se este aparelho pode mexer neles. */
    val addons: List<InstalledAddon> = emptyList(),
    /** Quais addons são listas do usuário (id do addon -> contagens). */
    val addonLists: Map<String, AddonListInfo> = emptyMap(),
    val canManageAddons: Boolean = false,
    val addonBusy: Boolean = false,
    val addonNotice: String? = null,
    /** Onde o aviso aparece: junto do formulário que o causou ("install", "list") ou da lista ("items"). */
    val addonNoticeAt: String = "items",
    /** Página de configuração a abrir no navegador; `addonConfigureNeeded`: a instalação esperou por ela. */
    val addonConfigureUrl: String? = null,
    val addonConfigureNeeded: Boolean = false,
    /** Áudio preferido nos streams de addon: "", "dub" ou "leg". */
    val addonAudio: String = "",
    /** Sem servidor: addons e listas no aparelho (ADD-05). */
    val standalone: Boolean = false,
    val canSort: Boolean = false, val alphabetical: Boolean = false,
    /** Standalone: addons e listas podem usar a rede da casa e o tailnet. */
    val allowLocal: Boolean = false,
)

class RemoteHubViewModel internal constructor(
    app: Application,
    private val localBackend: () -> AddonBackend,
) : AndroidViewModel(app) {
    constructor(app: Application) : this(app, { LocalAddonBackend.get(app) })

    private val mutable = MutableStateFlow(RemoteHubState(addonAudio = AddonPreferences(app).audio))
    val state = mutable.asStateFlow()
    private val addonPrefs = AddonPreferences(app)
    private var client: RemoteHubClient? = null
    /** Addons do servidor ou, sem servidor, do próprio aparelho (ADD-05). */
    private var addonApi: AddonBackend? = null
    private var job: Job? = null
    private var discovered = AddonCatalogs()
    private var addonMeta: AddonMeta? = null
    private var resolveJob: Job? = null
    private var discovery: Job? = null
    private var posters: RemoteHubState? = null
    private var nextJob: Job? = null

    // O estado da grade só pode ser restaurado com as páginas que a compõem.
    // A TV e as telas de operação continuam encerrando a sessão ao sair.
    private var cinemaSession: Pair<String, String>? = null
    private var cinemaSince = 0L

    internal fun resumeCinema(base: String, destination: String) {
        val session = base to destination
        val now = android.os.SystemClock.elapsedRealtime()
        // O processo pode viver dias: depois do prazo o Cinema relê o servidor.
        if (cinemaSession == session && state.value.error == null && now - cinemaSince < CINEMA_SESSION_MS) return
        connect(base, destination)
        cinemaSession = session
        cinemaSince = now
    }

    /** `stats` abre Estatísticas; qualquer outro destino abre o Cinema. */
    fun connect(base: String, destination: String, searchSeries: VodTitle? = null) {
        disconnect()
        client = null
        addonApi = null
        discovered = AddonCatalogs()
        mutable.value = RemoteHubState(addonAudio = addonPrefs.audio)
        if (base.isBlank()) {
            // Standalone: os addons e as listas ficam no aparelho; VOD do
            // servidor e estatísticas não existem sem servidor.
            addonApi = localBackend()
            mutable.value = mutable.value.copy(standalone = true, kind = "addons", allowLocal = addonPrefs.allowLocal)
            when (destination) {
                "stats" -> mutable.value = mutable.value.copy(error = "Configure o servidor em Conexões para ver as Estatísticas.")
                "addons" -> loadAddons()
                else -> { mutable.value = mutable.value.copy(hasAddons = true); load("addons") }
            }
            return
        }
        // Mesmo bearer do catálogo: pelo gateway, VOD e estatísticas exigem a credencial do aparelho.
        val store = CatalogCredentialStore(getApplication())
        client = try { RemoteHubClient(base) { store.bearerToken(base) } }
        catch (_: Exception) { mutable.value = mutable.value.copy(error = "Endereço do servidor inválido"); return }
        addonApi = client
        if (searchSeries != null) {
            mutable.value = mutable.value.copy(kind = "series")
            episodes(searchSeries)
            return
        }
        when (destination) {
            "stats" -> loadStats()
            "addons" -> loadAddons()
            else -> { load(if (destination == "series") "series" else "movies"); discoverAddons() }
        }
    }

    fun loadAddons() {
        val api = addonApi ?: return
        job?.cancel()
        mutable.value = state.value.copy(loading = true, error = null)
        job = viewModelScope.launch {
            try {
                val result = api.addonsInstalled()
                mutable.value = state.value.copy(addons = result.addons, addonLists = result.lists, canManageAddons = result.can_manage, loading = false)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }

    /** Uma escrita de gestão, seguida da lista atualizada; a falha vira aviso na tela. */
    private fun manageAddons(done: String, at: String = "items", action: suspend (AddonBackend) -> Unit) {
        val api = addonApi ?: return
        if (state.value.addonBusy) return
        mutable.value = state.value.copy(addonBusy = true, addonNotice = null, addonNoticeAt = at, addonConfigureUrl = null)
        viewModelScope.launch {
            var configure: AddonNeedsConfiguration? = null
            val notice = try { action(api); done } catch (error: CancellationException) { throw error }
                catch (error: AddonNeedsConfiguration) { configure = error; "Este addon precisa ser configurado antes." }
                catch (error: Exception) { PublishedCatalogClient.requestFailureMessage(error, "O servidor recusou o pedido") }
            val result = try { api.addonsInstalled() } catch (error: CancellationException) { throw error } catch (_: Exception) { null }
            mutable.value = state.value.copy(
                addonBusy = false, addonNotice = notice,
                addonConfigureUrl = configure?.configureUrl, addonConfigureNeeded = configure != null,
                addons = result?.addons ?: state.value.addons,
                addonLists = result?.lists ?: state.value.addonLists,
                canManageAddons = result?.can_manage ?: state.value.canManageAddons,
            )
        }
    }
    internal val pairingService: com.streamworks.android.data.AddonPairService? get() = client

    internal suspend fun installPairedAddon(url: String) {
        check(state.value.canManageAddons && !state.value.addonBusy)
        checkNotNull(addonApi).addonInstall(url)
    }

    fun installAddon(url: String) = manageAddons("Addon instalado.", at = "install") { it.addonInstall(url) }
    /** Busca a página de configuração de um addon instalado para abrir no navegador. */
    fun configureAddon(id: String) {
        val api = addonApi ?: return
        if (state.value.addonBusy) return
        mutable.value = state.value.copy(addonBusy = true, addonNotice = null, addonConfigureUrl = null)
        viewModelScope.launch {
            mutable.value = try {
                state.value.copy(addonBusy = false, addonConfigureUrl = api.addonConfigure(id), addonConfigureNeeded = false)
            } catch (error: CancellationException) { throw error } catch (error: Exception) {
                state.value.copy(addonBusy = false, addonNotice = PublishedCatalogClient.requestFailureMessage(error, "O servidor recusou o pedido"))
            }
        }
    }
    /** Link de addon recebido pelo sistema: só preenche o campo. */
    fun addonLinkReceived() {
        mutable.value = state.value.copy(addonNotice = "Link de addon recebido. Confira o endereço e toque em Instalar.", addonConfigureUrl = null)
    }
    fun addList(name: String, url: String) = manageAddons("Lista adicionada.", at = "list") { it.addonListCreate(name, url) }
    fun addAccount(name: String, server: String, username: String, password: String) =
        manageAddons("Conta adicionada.", at = "list") { it.addonAccountCreate(name, server, username, password) }
    fun setAddonEnabled(id: String, enabled: Boolean) =
        manageAddons(if (enabled) "Addon habilitado." else "Addon desabilitado.") { it.addonSetEnabled(id, enabled) }
    fun removeAddon(id: String) =
        manageAddons(if (id in state.value.addonLists) "Lista removida, com a credencial." else "Addon removido.") { it.addonRemove(id) }

    /** Servidor sem addons, ou anterior à 1.22, só não mostra a aba. */
    private fun discoverAddons() {
        val api = addonApi ?: return
        discovery = viewModelScope.launch {
            val found = try { api.addonCatalogs() } catch (error: CancellationException) { throw error } catch (_: Exception) { AddonCatalogs() }
            discovered = found
            mutable.value = state.value.copy(hasAddons = found.catalogs.isNotEmpty() || found.unanswered.isNotEmpty(), sections = found.sections)
        }
    }
    fun disconnect() {
        cinemaSession = null
        job?.cancel()
        discovery?.cancel()
        resolveJob?.cancel()
        posters = null
    }

    fun backToPosters() {
        val saved = posters ?: return load()
        job?.cancel()
        clearNotice()
        mutable.value = state.value.returnToPosters(saved)
        posters = null
    }

    fun sortTitles(alphabetical: Boolean) {
        val current = state.value
        if (!current.canSort || current.alphabetical == alphabetical) return
        mutable.value = current.copy(alphabetical = alphabetical)
        load()
    }

    fun load(requested: String = state.value.kind, query: String = state.value.query, offset: Int = 0) {
        val api = addonApi ?: return
        val kind = if (client == null) "addons" else requested
        job?.cancel()
        posters = null
        addonMeta = null
        clearNotice()
        mutable.value = state.value.loadingTitles(kind, query, offset)
        job = viewModelScope.launch {
            try {
                if (kind == "addons") {
                    fetchAddonTitles(api, query)
                    mutable.value = state.value.copy(
                        message = if (state.value.items.isNotEmpty() || query.isNotBlank()) null
                            else if (state.value.standalone) "Instale um addon ou adicione sua lista em Addons, no menu."
                            else "Os addons do servidor não responderam agora.")
                    return@launch
                }
                mutable.fetchTitles(client ?: return@launch)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    /** Próxima página do Cinema, emendada na grade (rolagem contínua, sem "Próxima"). */
    fun loadMore() {
        val current = state.value
        if (!current.canLoadMore()) return
        val api = client
        if (current.kind == "addons") {
            val addons = addonApi ?: return
            mutable.value = current.copy(loading = true, error = null)
            job = viewModelScope.launch {
                try { fetchAddonTitles(addons, "") } catch (error: CancellationException) { throw error } catch (error: Exception) { failed(error) }
            }
            return
        }
        if (api == null) return
        mutable.value = current.copy(loading = true, error = null)
        job = viewModelScope.launch { mutable.fetchTitles(api) }
    }
    /** Escolhe a seção do Cinema na aba Addons; a mesma seção de novo desfaz. */
    fun selectSection(section: String) {
        mutable.value = state.value.copy(section = if (section == state.value.section) "" else section)
        load("addons", "")
    }

    private suspend fun loadAddonRows(api: AddonBackend): List<AddonCatalogRow> {
        val found = api.addonCatalogs()
        discovered = found
        mutable.value = state.value.copy(sections = found.sections)
        return found.catalogs
    }

    /**
     * Fileiras dos addons numa grade só, [MAX_ADDON_ROWS] por vez: antes a grade
     * parava nas primeiras, e a lista adicionada por último não aparecia. Com
     * busca, o que cada addon achou.
     */
    private suspend fun fetchAddonTitles(api: AddonBackend, query: String) {
        if (query.trim().length >= 2) {
            val result = api.addonSearch(query)
            val found = result.rows.flatMap { it.items }.map { it.toVodTitle() }
            mutable.value = state.value.appendAddonRows(found, 0, more = false)
                .copy(missingRows = result.unanswered.flatMap { it.rows(query.trim()) })
            return
        }
        val section = state.value.section
        val rows = discovered.catalogs.ifEmpty { loadAddonRows(api) }.shownRows(section)
        var read = state.value.offset
        val missing = if (read == 0) discovered.unanswered.flatMap { it.rows() }.shownRows(section).toMutableList()
            else state.value.missingRows.toMutableList()
        var batch: AddonBatch
        do {
            val requested = rows.drop(read).take(MAX_ADDON_ROWS)
            read += requested.size
            batch = fetchAddonBatch(api, requested) { partial ->
                mutable.value = state.value.appendAddonRows(partial.titles, read, more = read < rows.size)
                    .copy(loading = true, missingRows = missing + partial.missing)
            }
            missing += batch.missing
        } while (batch.titles.isEmpty() && read < rows.size)
        mutable.value = state.value.appendAddonRows(batch.titles, read, more = read < rows.size)
            .copy(missingRows = missing.distinct())
    }

    fun retryAddon(onlyPending: Boolean) {
        val api = addonApi ?: return
        val current = state.value
        if (current.loading || current.series != null || current.kind != "addons") return
        val (retry, keep) = current.missingRows.partition { !onlyPending || it.pending }
        if (retry.isEmpty()) return
        mutable.value = current.copy(loading = true)
        job = viewModelScope.launch {
            val batch = retryMissing(api, retry)
            mutable.value = state.value.appendAddonRows(batch.titles, current.offset, current.moreAddonRows)
                .copy(missingRows = keep + batch.missing.map { it.copy(pending = false) }, message = null)
        }
    }

    /**
     * Toca o título da ficha. Num episódio, procura o seguinte e o entrega a
     * [onUpNext] com a ação que o abre, que serve também com esta tela fora da
     * composição (PiP).
     */
    fun playTitle(item: VodTitle, series: VodTitle?, onPlay: (ChannelGroup) -> Unit, onUpNext: (UpNext) -> Unit) {
        val start = { group: ChannelGroup ->
            mutable.value = state.value.copy(playing = item)
            onPlay(group)
            nextJob?.cancel()
            if (series != null && item.episode != null) nextJob = viewModelScope.launch {
                // Sem o próximo o episódio toca do mesmo jeito, só não emenda.
                val next = try { nextEpisode(series, item) } catch (error: CancellationException) { throw error } catch (_: Exception) { null }
                if (next != null) onUpNext(UpNext(group.key, episodeHeading(next, series)) { playTitle(next, series, onPlay, onUpNext) })
            }
        }
        if (item.addonRef() == null) return start(item.toPlaybackGroup())
        // Episódio de addon toca com o nome da série; o título dele é só "Piloto".
        val name = series?.takeIf { item.episode != null }?.let { "${it.displayTitle()} · T${item.season ?: 1}E${item.episode}" } ?: item.displayTitle()
        playAddon(item, name, series, start)
    }

    private suspend fun nextEpisode(series: VodTitle, item: VodTitle): VodTitle? {
        val here = episodeList(series, item.season)
        nextInSeason(here.items, item)?.let { return it }
        val season = nextSeason(here.seasons, item.season) ?: return null
        return episodeList(series, season).items.minByOrNull { it.episode ?: Int.MAX_VALUE }
    }

    private suspend fun episodeList(series: VodTitle, season: Int?): VodEpisodes {
        val shown = state.value
        if (shown.series?.id == series.id && shown.season == season && shown.items.isNotEmpty()) return VodEpisodes(seasons = shown.seasons, items = shown.items)
        val ref = series.addonRef() ?: return client?.episodes(series.id, season) ?: VodEpisodes()
        val meta = addonMeta?.takeIf { it.id == ref.second } ?: addonApi?.addonMeta(ref.first, ref.second) ?: return VodEpisodes()
        return VodEpisodes(seasons = meta.seasons(), items = meta.episodes(series, season ?: 1))
    }

    /**
     * Pede aos addons os streams do título e entrega ao player os que tocam,
     * como fontes do mesmo título (troca e queda automática já são do player).
     */
    private fun playAddon(item: VodTitle, name: String, from: VodTitle?, onReady: (ChannelGroup) -> Unit) {
        val api = addonApi ?: return
        val (type, id) = item.addonRef() ?: return
        resolveJob?.cancel()
        mutable.value = state.value.copy(resolving = true, notice = null)
        // Episódio: o grupo (release) do episódio anterior da série vem primeiro.
        val series = from?.takeIf { item.episode != null }?.addonRef()?.second.orEmpty()
        resolveJob = viewModelScope.launch {
            try {
                val streams = api.addonStreams(type, id, audio = addonPrefs.audio, binge = if (series.isBlank()) "" else addonPrefs.bingeGroup(series))
                val group = streams.toPlaybackGroup(item, name)
                streams.playerStreams().firstOrNull()?.binge_group
                    ?.let { addonPrefs.rememberBingeGroup(series, it) }
                if (group != null) {
                    // Sem legendas o título toca do mesmo jeito.
                    val shared = try { api.addonSubtitles(type, id) } catch (error: CancellationException) { throw error } catch (_: Exception) { emptyList() }
                    val tracks = try { api.subtitleTracks(streams.subtitlesFor(group, shared)) } catch (error: CancellationException) { throw error } catch (_: Exception) { emptyMap() }
                    streams.registerSubtitles(group, shared, tracks::get)
                }
                mutable.value = state.value.copy(resolving = false, notice = if (group == null) streams.unplayableReason() else null)
                group?.let(onReady)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) {
                mutable.value = state.value.copy(resolving = false, notice = PublishedCatalogClient.requestFailureMessage(error, "Não foi possível consultar os addons"))
            }
        }
    }
    fun clearNotice() { resolveJob?.cancel(); mutable.value = state.value.copy(resolving = false, notice = null) }

    /** Standalone: liberar addons, listas e streams na rede da casa e no tailnet. */
    /** Aviso que não vem de um pedido (ex.: o Android negou a rede local). */
    fun showAddonNotice(text: String) {
        mutable.value = state.value.copy(addonNotice = text, addonNoticeAt = "items")
    }

    fun setAllowLocal(value: Boolean) {
        addonPrefs.allowLocal = value
        mutable.value = state.value.copy(allowLocal = addonPrefs.allowLocal)
    }

    /** ADD-06: áudio preferido nos streams de addon ("", "dub" ou "leg"). */
    fun setAddonAudio(value: String) {
        addonPrefs.audio = value
        mutable.value = state.value.copy(addonAudio = addonPrefs.audio)
    }

    fun episodes(series: VodTitle, season: Int? = null) {
        val api = addonApi ?: return
        job?.cancel()
        if (state.value.series == null) posters = state.value
        mutable.value = state.value.copy(series = series, season = season, items = emptyList(), loading = true, error = null, message = null)
        job = viewModelScope.launch {
            try {
                val ref = series.addonRef()
                if (ref != null) {
                    val meta = addonMeta?.takeIf { it.id == ref.second } ?: api.addonMeta(ref.first, ref.second)
                    addonMeta = meta
                    val seasons = meta?.seasons().orEmpty()
                    val chosen = season ?: seasons.firstOrNull()?.season
                    val items = if (meta == null || chosen == null) emptyList() else meta.episodes(series, chosen)
                    mutable.value = state.value.copy(items = items, seasons = seasons, season = chosen, total = items.size, loading = false,
                        message = if (items.isEmpty()) "O addon não listou episódios desta série." else null)
                    return@launch
                }
                val result = (client ?: return@launch).episodes(series.id, season)
                mutable.value = state.value.showEpisodes(result)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    fun loadStats() {
        val api = client ?: return
        job?.cancel()
        mutable.value = state.value.copy(loading = true, error = null)
        job = viewModelScope.launch {
            try { mutable.value = state.value.copy(stats = api.stats(), loading = false) }
            catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    private fun failed(error: Throwable) {
        mutable.value = state.value.failedRequest(error)
    }
}

/** As fileiras que a grade pede: só as da seção escolhida, se houver uma. */
internal fun List<AddonCatalogRow>.shownRows(section: String): List<AddonCatalogRow> =
    filter { !it.search_only && (section.isEmpty() || it.section == section) }

internal fun RemoteHubState.loadingTitles(kind: String, query: String, offset: Int) =
    copy(
        canSort = kind == this.kind && canSort,
        alphabetical = kind == this.kind && alphabetical,
        kind = kind, query = query, offset = offset, season = null, message = null, series = null,
        seasons = emptyList(), items = emptyList(), total = 0, loading = true, error = null, notice = null, moreAddonRows = false, missingRows = emptyList(),
    )

internal suspend fun MutableStateFlow<RemoteHubState>.fetchTitles(api: RemoteHubClient) {
    val request = value
    try {
        val page = api.titles(request.kind, request.query, request.offset, request.alphabetical)
        // A descoberta de addons pode ter completado durante o pedido.
        value = value.appendTitles(page)
    } catch (error: CancellationException) {
        throw error
    } catch (error: Exception) {
        value = value.failedRequest(error)
    }
}

private fun RemoteHubState.failedRequest(error: Throwable) =
    copy(
        loading = false,
        error = if (error is kotlinx.serialization.SerializationException) "Resposta do servidor incompatível"
            else PublishedCatalogClient.requestFailureMessage(error, "Não foi possível consultar o servidor"),
    )

fun VodTitle.toPlaybackGroup(): ChannelGroup {
    // O histórico ("Continue assistindo") guarda a variante: título traduzido e
    // pôster no lugar do nome cru da fonte e das iniciais.
    val name = displayTitle()
    val poster = tmdbImage(meta?.poster_path.orEmpty(), "w185") ?: logo
    val copies = sources.ifEmpty { listOf(VodSource(id = id, url = url, source = source, quality = quality, audio = audio, headers = headers)) }
    val variants = copies.map { it.toVariant(name, poster) }
    val primary = variants.first()
    return ChannelGroup(key = "$VOD_ID_PREFIX$id", display_name = name, brand = "", logo = poster, group = "Cinema", quality = primary.quality, primary = primary, variants = variants, variant_count = variants.size)
}

private fun VodSource.toVariant(name: String, poster: String) = ChannelVariant(
    id = "$VOD_ID_PREFIX$id", title = name, url = url, source = source, logo = poster, group = "Cinema",
    quality = quality, label = audioLabel(audio), headers = headers,
)

private fun audioLabel(audio: String): String = when (audio) {
    "dublado" -> "Dublado"
    "legendado" -> "Legendado"
    "dual" -> "Dual áudio"
    else -> ""
}

/**
 * Título do histórico com as fontes que o servidor tem hoje. A guardada fica
 * na frente, porque é ela que está tocando; as outras são a reserva para
 * quando a URL dela já morreu.
 */
internal fun ChannelGroup.withCurrentSources(current: List<VodSource>): ChannelGroup {
    val others = current.map { it.toVariant(display_name, logo) }.filter { it.url.isNotBlank() && it.url != primary.url }
    if (others.isEmpty()) return this
    val all = listOf(primary) + others
    return copy(variants = all, variant_count = all.size)
}

/** Fontes guardadas com um título do histórico: cada uma é uma chance de reencontrá-lo. */
private const val MAX_SOURCE_IDS = 6
private const val CINEMA_SESSION_MS = 30 * 60_000L

/**
 * O título no histórico: o id é o do título, e as fontes vão junto, a que toca
 * na frente. Aberto do histórico, o card tem uma fonte só, com o id do título:
 * ficam as que já estavam em [saved].
 */
internal fun titleEntry(group: ChannelGroup, playing: ChannelVariant, saved: Channel?): Channel {
    val sources = listOf(playing.id) + group.variants.map { it.id } + saved?.source_ids.orEmpty()
    return playing.toChannel().copy(
        id = group.key,
        source_ids = sources.distinct().filter { it != group.key }.take(MAX_SOURCE_IDS),
        progress_key = saved?.progress_key,
    )
}

/** O id do título de addon, sem o número da fonte que versões antigas gravavam no histórico. */
internal fun addonTitleId(id: String): String =
    if (id.startsWith(ADDON_ID_PREFIX)) id.replace(ADDON_SOURCE_SUFFIX, "") else id

private val ADDON_SOURCE_SUFFIX = Regex("#\\d+$")

/**
 * Título de addon no histórico: o id é o do título, que também é a chave do
 * ponto onde parou. Com o id da fonte, cada tentativa virava um cartão e
 * reabrir pelo histórico recomeçava do zero.
 */
internal fun addonEntry(group: ChannelGroup, playing: ChannelVariant): Channel =
    playing.toChannel().copy(id = addonTitleId(group.key))

/**
 * O mesmo filme chega de várias fontes ("#Comvocê: Volume 2" duas vezes, lado a
 * lado). Na grade fica o primeiro de cada título e ano; as outras fontes não
 * somem do servidor, só deixam de repetir o pôster.
 */
internal fun withoutRepeatedTitles(existing: List<VodTitle>, page: List<VodTitle>): List<VodTitle> {
    val ids = existing.mapTo(HashSet()) { it.id }
    // Anos já vistos por título ("" = sem ano).
    val years = HashMap<String, MutableSet<String>>()
    existing.forEach { years.getOrPut(it.titleBase()) { HashSet() }.add(it.titleYear()) }
    return page.filter { item ->
        if (item.id in ids) return@filter false
        val seen = years.getOrPut(item.titleBase()) { HashSet() }
        val year = item.titleYear()
        // O mesmo filme chega com e sem o ano ("Título" e "Título (2021)"):
        // sem ano de um dos lados, é o mesmo. Anos diferentes são refilmagens.
        val repeated = year in seen || (year.isEmpty() && seen.isNotEmpty()) || "" in seen
        if (repeated) return@filter false
        seen.add(year)
        ids.add(item.id)
        true
    }
}

private val trailingYear = Regex("""\s*\((\d{4})\)\s*$""")

/** O título sem o ano entre parênteses no fim. Marcas como "[L]" ficam: são outra versão. */
private fun VodTitle.titleBase(): String =
    (meta?.title?.ifBlank { title } ?: title).replace(trailingYear, "").lowercase().filter { it.isLetterOrDigit() || it == '[' }

private fun VodTitle.titleYear(): String =
    (year ?: meta?.year)?.toString() ?: trailingYear.find(meta?.title?.ifBlank { title } ?: title)?.groupValues?.get(1).orEmpty()

