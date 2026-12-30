package com.streamworks.android.ui

import android.app.Application
import android.content.Context
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.streamworks.android.catalog.PublishedCatalogClient
import com.streamworks.android.catalog.CatalogRepository
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.ChannelIndexClient
import com.streamworks.android.catalog.IndexCapability
import com.streamworks.android.catalog.CategoryPages
import com.streamworks.android.catalog.IndexFilters
import com.streamworks.android.catalog.IndexCatalog
import com.streamworks.android.catalog.IndexCategoryPager
import com.streamworks.android.catalog.categoryFilters
import com.streamworks.android.catalog.indexCategoryEligible
import com.streamworks.android.catalog.IndexLibrary
import com.streamworks.android.catalog.syncedFromServer
import com.streamworks.android.catalog.SourceSpec
import com.streamworks.android.catalog.SourcesLoader
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.ADDON_ID_PREFIX
import com.streamworks.android.data.CatalogScopePreference
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.data.PlaybackReporter
import com.streamworks.android.data.ScopeSync
import com.streamworks.android.data.defaultCatalogScope
import com.streamworks.android.data.deliveredCatalogScope
import com.streamworks.android.data.shouldSyncForScope
import com.streamworks.android.catalog.ScopeFallback
import com.streamworks.android.data.GuideInfo
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.guideIds
import com.streamworks.android.data.pickGuide
import com.streamworks.android.data.DiagnosticsShare
import com.streamworks.android.data.UserPrefs
import com.streamworks.android.data.PreferencesDecision
import com.streamworks.android.data.PreferencesDocument
import com.streamworks.android.data.PreferencesReply
import com.streamworks.android.data.PreferencesSyncClient
import com.streamworks.android.data.PreferencesUnauthorized
import kotlinx.coroutines.async
import com.streamworks.android.player.PlaybackProgress
import com.streamworks.android.player.SharedProgress
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import com.streamworks.android.data.ControlRoomEndpoint
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.debounce
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.mapLatest
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.text.Normalizer
import java.util.Locale

class CatalogViewModel internal constructor(
    app: Application,
    offline: CatalogSnapshot?,
    /** Fontes do modo sem servidor; o teste troca as embarcadas por locais. */
    loadSources: (Context) -> List<SourceSpec> = SourcesLoader::loadSources,
) : AndroidViewModel(app) {
    constructor(app: Application) : this(app, null)


    val prefs = UserPrefs(app)
    private val vodHistory = VodSourceHistory(app)
    private var pendingTitle: kotlinx.coroutines.Job? = null

    /**
     * ATV-14: escopo do catálogo no modo conectado. Quem nunca escolheu fica
     * com Brasil na TV de tier `LOW` e com todos os países no resto.
     */
    private val scopePreference = CatalogScopePreference(
        app,
        defaultCatalogScope(
            isTelevision = isTelevision(app),
            lowTier = resolveDeviceProfile(app, 0).tier == DeviceTier.LOW,
        ),
    )
    val catalogScope: StateFlow<String> = scopePreference.scope

    private val repo = CatalogRepository(app, loadSources) { scopePreference.scope.value }

    /**
     * CAT-02: cliente das rotas do índice de canais. Lê a URL e o token
     * (Keystore) fora da thread principal.
     */
    private val indexClient = ChannelIndexClient(
        httpClient = repo.httpClient,
        baseUrl = { repo.controlRoom.url.value },
        bearerToken = { repo.catalogCredentials.bearerToken(it) },
    )

    /**
     * O servidor oferece o índice de canais? O painel de conexões mostra a
     * resposta, e favoritos e "Continue assistindo" dependem dela; as outras
     * listas continuam vindo do catálogo móvel.
     */
    private val indexCatalog = IndexCatalog(
        scope = viewModelScope,
        connected = { repo.controlRoom.url.value.isNotBlank() },
        probe = { indexClient.categories(country = scopeCountry()) },
    )

    /** Cards de favoritos e do histórico pedidos ao índice, só em memória. */
    private val indexLibrary = IndexLibrary(
        scope = viewModelScope,
        onIndexLost = indexCatalog::onIndexReadFailed,
        lookup = { keys, run -> indexClient.lookup(keys, run, scopeCountries()) },
    )

    /** Categoria aberta pelo índice, uma página por vez (CAT-02). */
    private val categoryPager = IndexCategoryPager(
        scope = viewModelScope,
        // A lista de canais é rota do próprio índice: sem ela, não há índice.
        onIndexLost = { indexCatalog.onIndexReadFailed(it, coreRoute = true) },
        fetch = { filters, offset, limit, run -> indexClient.channelGroups(filters, offset, limit, expectedRunId = run) },
    )
    val categoryPages: StateFlow<CategoryPages?> = categoryPager.pages

    /** O cartão de posição [index] da categoria paginada entrou na tela. */
    fun onCategoryCardShown(index: Int) = categoryPager.onCardShown(index)

    /** País do recorte que o catálogo na tela usa (ATV-14); vazio para todos. */
    private fun scopeCountry(): String = deliveredCatalogScope(repo.snapshot.value)

    private fun scopeCountries(): Set<String> = scopeCountry().let { if (it.isBlank()) emptySet() else setOf(it) }
    val indexCapability: StateFlow<IndexCapability?> = indexCatalog.capability
    val indexCategories: StateFlow<List<Category>> = indexCatalog.categories
    val indexProbing: StateFlow<Boolean> = indexCatalog.probing

    /** "Verificar o índice de canais" do painel de conexões. */
    fun retryIndexProbe() {
        indexCatalog.retry()
        // O gateway pode ter ganhado a rota dos favoritos desde a última recusa.
        indexLibrary.recheckRoute()
    }

    /**
     * Sincroniza o catálogo móvel e, terminada a sincronização (com ou sem
     * sucesso), deixa o [indexCatalog] decidir se sonda o índice. A sonda roda
     * à parte: não segura esta corrotina nem muda o que a tela mostra.
     */
    private suspend fun syncCatalog(): Result<CatalogSnapshot> =
        repo.sync().also {
            indexCatalog.onCatalogSynced(fromServer = syncedFromServer(it), country = scopeCountry())
            // O que uma falha passageira deixou sem resposta é pedido de novo.
            indexLibrary.retry()
            categoryPager.retry()
        }

    /** Por que o catálogo na tela não é o recorte pedido, quando o app sabe. */
    val scopeFallback: StateFlow<ScopeFallback> = repo.scopeFallback

    /** Sincronização disparada pela troca de escopo; as outras não aparecem na opção. */
    private val _scopeSync = MutableStateFlow(ScopeSync.NONE)
    val scopeSync: StateFlow<ScopeSync> = _scopeSync.asStateFlow()

    val snapshot: StateFlow<CatalogSnapshot?> = if (offline == null) repo.snapshot else MutableStateFlow(offline)
    val progress: StateFlow<SyncProgress> = repo.progress

    /** M2-ENDPOINT: URL do Control Room configurada, ou vazio se standalone. */
    val controlRoomUrl: StateFlow<String> = if (offline == null) repo.controlRoom.url else MutableStateFlow("")
    val catalogTokenConfigured: StateFlow<Boolean> = repo.catalogCredentials.configured

    private val _endpointError = MutableStateFlow<String?>(null)
    val endpointError: StateFlow<String?> = _endpointError.asStateFlow()

    /**
     * Persiste a URL do Control Room e ressincroniza. URL inválida não é
     * gravada: o erro volta em [endpointError] e o catálogo atual fica intacto.
     */
    fun saveControlRoomUrl(raw: String, allowCleartext: Boolean, token: String = "") = viewModelScope.launch {
        val normalized = ControlRoomEndpoint.normalize(raw, allowCleartext)
        if (normalized.isFailure) {
            _endpointError.value = normalized.exceptionOrNull()?.message ?: "URL inválida"
            return@launch
        }
        invalidatePreferences()
        syncJob?.cancelAndJoin()
        // Daqui até o fim da troca nenhuma sonda do índice sai: um clique em
        // "Verificar o índice de canais" mandaria o token novo ao endereço
        // antigo. O `finally` libera em qualquer saída, inclusive nas recusas.
        indexCatalog.onServerChanging()
        indexLibrary.onServerChanged()
        categoryPager.onServerChanged()
        filterOverride.value = null
        try {
            if (token.isBlank() && normalized.getOrNull() != controlRoomUrl.value) {
                repo.catalogCredentials.clear().onFailure {
                    _endpointError.value = "Não foi possível remover a credencial da máquina anterior"
                    return@launch
                }
            }
            if (token.isNotBlank()) {
                val saved = repo.catalogCredentials.save(token, normalized.getOrDefault(""))
                if (saved.isFailure) {
                    _endpointError.value = saved.exceptionOrNull()?.message ?: "Token inválido"
                    return@launch
                }
            }
            repo.controlRoom.save(raw, allowCleartext)
                .onSuccess {
                    _endpointError.value = null
                    // Token ou máquina nova: uma recusa anterior de favoritos não vale mais.
                    preferencesBlockedForToken = false
                    credentialGeneration++
                    DiagnosticsLogger.log(
                        "endpoint",
                        "control_room_saved",
                        mapOf("cleartext" to allowCleartext.toString()),
                    )
                    sync()
                }
                .onFailure { _endpointError.value = it.message ?: "URL inválida" }
        } finally {
            // Endereço ou token novos: o que se sabia do índice era do
            // servidor anterior; a sincronização pedida acima traz a sonda.
            changingServer = false
            SharedProgress.changes.value++
            indexCatalog.onServerChanged()
        }
    }

    /**
     * ATV-14: troca o escopo do catálogo e sincroniza de novo. A sincronização
     * em curso é cancelada (ela pedia o escopo anterior); o cliente descarta o
     * ETag do outro escopo e poda os chunks dele quando a nova termina.
     */
    fun setCatalogScope(scope: String) = viewModelScope.launch {
        val changed = scopePreference.set(scope)
        // Mesma opção de novo com outro catálogo na tela (a troca anterior
        // falhou): sincroniza assim mesmo.
        if (!shouldSyncForScope(changed, scope, deliveredCatalogScope(snapshot.value))) return@launch
        if (controlRoomUrl.value.isBlank()) return@launch
        DiagnosticsLogger.log("ui", "catalog_scope_changed", mapOf("scope" to scopePreference.scope.value))
        syncJob?.cancelAndJoin()
        // Duas escolhas seguidas esperam o mesmo cancelamento: a primeira que
        // voltar sincroniza (o escopo é lido na hora do pedido) e a outra sai.
        if (syncJob?.isActive == true) return@launch
        _scopeSync.value = ScopeSync.RUNNING
        syncJob = viewModelScope.launch {
            var outcome = ScopeSync.NONE
            try {
                if (syncCatalog().isFailure) outcome = ScopeSync.FAILED
                syncPreferences()
            } finally {
                // Cancelada por outra ação (troca de servidor): sem erro a mostrar.
                _scopeSync.value = outcome
            }
        }
    }

    /** Volta ao modo standalone e reconstrói do catálogo embarcado. */
    fun clearControlRoomUrl() = viewModelScope.launch {
        invalidatePreferences()
        syncJob?.cancelAndJoin()
        indexCatalog.onServerChanging()
        indexLibrary.onServerChanged()
        categoryPager.onServerChanged()
        filterOverride.value = null
        try {
            val removed = repo.catalogCredentials.clear()
            if (removed.isFailure) { _endpointError.value = "Não foi possível remover a credencial"; return@launch }
            repo.controlRoom.clear()
            _endpointError.value = null
            DiagnosticsLogger.log("endpoint", "control_room_cleared")
            sync()
        } finally {
            changingServer = false
            SharedProgress.changes.value++
            indexCatalog.onServerChanged()
        }
    }

    /** HUB-F5-ANDROID: último resultado da sincronização de favoritos/recentes. */
    private val _preferencesSync = MutableStateFlow<String?>(null)
    val preferencesSync: StateFlow<String?> = _preferencesSync.asStateFlow()
    private val playbackProgress = PlaybackProgress(app)
    private val preferencesMutex = Mutex()
    private var changingServer = false
    private var activePreferences: Job? = null

    private suspend fun invalidatePreferences() {
        changingServer = true
        activePreferences?.cancelAndJoin()
    }
    private var preferencesBlockedForToken = false
    /** Sobe a cada troca de token ou de servidor; só muda na thread principal. */
    private var credentialGeneration = 0

    /**
     * "Agora" e "a seguir" do canal, para o painel INFO/GUIDE do player. Sem
     * servidor ou sem `tvg_id` não há pedido: o guia é montado só no servidor.
     */
    suspend fun guideFor(group: ChannelGroup): GuideInfo {
        val base = controlRoomUrl.value
        val ids = guideIds(group)
        if (base.isBlank() || ids.isEmpty()) return GuideInfo.Unavailable
        return try {
            pickGuide(RemoteHubClient(base) { repo.catalogCredentials.bearerToken(base) }.guide(ids), ids)
        } catch (error: kotlinx.coroutines.CancellationException) {
            throw error
        } catch (error: Exception) {
            GuideInfo.Failed(PublishedCatalogClient.requestFailureMessage(error, "Não foi possível carregar o guia"))
        }
    }

    // Um pool por servidor, não um novo cliente HTTP por fileira e por minuto.
    private var railClient: Pair<String, RemoteHubClient>? = null

    @Synchronized
    private fun guideClient(base: String): RemoteHubClient {
        railClient?.takeIf { it.first == base }?.let { return it.second }
        return RemoteHubClient(base) { repo.catalogCredentials.bearerToken(base) }.also { railClient = base to it }
    }

    /** Doze cartões × oito ids por canal ficam abaixo do limite de 200 do guia. */
    internal suspend fun railGuide(groups: List<ChannelGroup>): Map<String, GuideEntry> = kotlinx.coroutines.withContext(Dispatchers.Default) {
        val base = controlRoomUrl.value
        if (base.isBlank()) return@withContext emptyMap()
        val byChannel = groups.associate { it.key to guideIds(it) }
        val ids = byChannel.values.flatten().distinct()
        if (ids.isEmpty()) return@withContext emptyMap()
        try {
            val guide = guideClient(base).guide(ids)
            byChannel.mapNotNull { (key, alternatives) ->
                (pickGuide(guide, alternatives) as? GuideInfo.Found)?.let { key to it.entry }
            }.toMap()
        } catch (error: kotlinx.coroutines.CancellationException) {
            throw error
        } catch (_: Exception) {
            // O guia é opcional. A fileira continua navegável sem rede.
            emptyMap()
        }
    }

    /**
     * Sincroniza favoritos e recentes com o Hub pelo gateway (`<base>/api/preferences`)
     * usando o token do aparelho. Standalone ou token só de catálogo: nada muda
     * localmente; 401/403 suspende novas tentativas até o token ser trocado.
     */
    fun syncPreferences() = viewModelScope.launch {
        preferencesMutex.withLock {
            // Lidos aqui, juntos: quem esperou a vez atrás de outro pedido não
            // pode levar o servidor de antes de uma troca. No meio dela nada
            // sai: a troca sincroniza ao terminar.
            if (changingServer) return@withLock
            val base = controlRoomUrl.value
            val credential = credentialGeneration
            activePreferences = coroutineContext[Job]
            kotlinx.coroutines.withContext(Dispatchers.IO) { playbackProgress.prune(base) }
            if (base.isBlank() || preferencesBlockedForToken) return@withLock
            runCatching {
                // Uma troca de servidor entre GET e POST não pode mandar a
                // credencial nova para o endereço anterior.
                val token = kotlinx.coroutines.withContext(Dispatchers.IO) { repo.catalogCredentials.bearerToken(base) }
                val client = PreferencesSyncClient(base, { token })
                val reply = client.fetch()
                val (document, message) = reply.revision?.let { shareFavorites(client, base, reply) }
                    ?: replaceFavorites(client, reply.document)
                kotlinx.coroutines.withContext(Dispatchers.IO) {
                    client.syncProgress(document, playbackProgress.forServer(base))
                }
                message
            }.onSuccess { message ->
                _preferencesSync.value = message
                DiagnosticsLogger.log("preferences", "synced")
            }.onFailure { error ->
                if (error is kotlinx.coroutines.CancellationException) throw error
                // A recusa de um token ou servidor já trocado não vale para o atual.
                if (error is PreferencesUnauthorized && credential == credentialGeneration) preferencesBlockedForToken = true
                _preferencesSync.value = PublishedCatalogClient.requestFailureMessage(error, "Falha ao sincronizar favoritos")
                DiagnosticsLogger.log("preferences", "sync_failed", mapOf("kind" to error.javaClass.simpleName))
            }
        }
    }

    /** Junta as listas e só envia sobre a que acabou de ler; devolve o documento do servidor e o aviso. */
    private suspend fun shareFavorites(
        client: PreferencesSyncClient, server: String, first: PreferencesReply,
    ): Pair<JsonObject, String> {
        var reply = first
        val before = prefs.favorites.value to prefs.history.value
        repeat(PREFERENCE_ATTEMPTS) {
            val remote = withContext(Dispatchers.Default) { PreferencesDocument.parse(reply.document) }
            prefs.mergeRemote(server, remote)
            val stamp = prefs.updatedAt.value
            val favorites = prefs.favorites.value
            val history = prefs.history.value
            if (stamp <= remote.updatedAt) {
                val same = before == favorites to history
                return reply.document to if (same) "Favoritos em dia com o Hub" else "Favoritos atualizados a partir do Hub"
            }
            val payload = withContext(Dispatchers.Default) {
                PreferencesDocument.build(remote.raw, stamp, favorites, history)
            }
            prefs.favoritesSending(server, favorites)
            reply = client.push(payload, reply.revision)
            if (reply.saved) {
                prefs.favoritesSaved(server, favorites)
                return reply.document to "Favoritos enviados ao Hub"
            }
        }
        // Outro aparelho gravou a cada tentativa: a próxima sincronização continua daqui.
        return reply.document to "Favoritos mudando em outro aparelho; nova tentativa em instantes"
    }

    /** Servidor até a 1.28.0, sem `revision`: a lista mais nova troca a outra. */
    private suspend fun replaceFavorites(client: PreferencesSyncClient, document: JsonObject): Pair<JsonObject, String> {
        prefs.forgetFavoritesRead()
        val remote = withContext(Dispatchers.Default) { PreferencesDocument.parse(document) }
        return when (PreferencesDocument.decide(prefs.updatedAt.value, remote)) {
            PreferencesDecision.ADOPT_REMOTE -> {
                prefs.adoptRemote(remote.favorites, remote.history, remote.updatedAt)
                document to "Favoritos atualizados a partir do Hub"
            }
            PreferencesDecision.PUSH_LOCAL -> {
                val stamp = prefs.updatedAt.value
                val favorites = prefs.favorites.value
                val history = prefs.history.value
                val accepted = withContext(Dispatchers.Default) {
                    val payload = PreferencesDocument.build(document, stamp, favorites, history)
                    PreferencesDocument.parse(client.push(payload).document)
                }
                if (accepted.updatedAt > prefs.updatedAt.value) {
                    prefs.adoptRemote(accepted.favorites, accepted.history, accepted.updatedAt)
                }
                accepted.raw to "Favoritos enviados ao Hub"
            }
            PreferencesDecision.IN_SYNC -> document to "Favoritos em dia com o Hub"
        }
    }

    init {
        // AUD-19: o player relata se cada reprodução abriu, pelo mesmo
        // servidor e token da sincronização de favoritos.
        PlaybackReporter.configure(
            app.filesDir,
            { controlRoomUrl.value },
            { repo.catalogCredentials.bearerToken(it) },
            television = isTelevision(app),
        )
    }

    internal val libraryVisible = MutableStateFlow(false)

    init { observePreferences() }

    @OptIn(ExperimentalCoroutinesApi::class, FlowPreview::class)
    private fun observePreferences() {
        // Mudança local de favoritos/recentes envia ao Hub com debounce; o
        // primeiro valor (estado carregado do disco) não dispara envio.
        viewModelScope.launch {
            kotlinx.coroutines.flow.merge(
                prefs.updatedAt.drop(1).debounce(2_000).map { Unit },
                SharedProgress.requests,
                libraryVisible.flatMapLatest { visible ->
                    kotlinx.coroutines.flow.flow {
                        while (visible) {
                            emit(Unit)
                            kotlinx.coroutines.delay(60_000)
                        }
                    }
                },
            ).conflate().collect { syncPreferences().join() }
        }
    }

    val favorites = prefs.favorites
    val history = prefs.history

    /**
     * ATV-16, "Continue assistindo": um card por canal, do mais recente para o
     * mais antigo. Refeito fora da thread principal quando o histórico ou o
     * catálogo mudam, nunca na composição, com uma passada pelo catálogo e sem
     * guardar índice: o que fica é só a lista de até 20 cards. Até a primeira
     * conta terminar, vale a lista crua de antes.
     */
    val continueWatching: StateFlow<LibraryCards> =
        combine(snapshot, prefs.history, indexLibrary.answer) { snap, entries, answer ->
            // CAT-02: o que o índice já respondeu vem dele; o resto, do catálogo.
            libraryCards(entries, answer, snap?.let(::catalogScan))
        }
            .flowOn(Dispatchers.Default)
            .stateIn(
                viewModelScope,
                SharingStarted.WhileSubscribed(5_000),
                libraryCards(prefs.history.value, null, null),
            )

    /**
     * CAT-02, "Favoritos": com a resposta do índice, o card atual do canal e
     * um card só para as fontes favoritadas do mesmo canal. Sem ela, a cópia
     * guardada de cada favorito, como sempre foi.
     */
    val favoriteCards: StateFlow<LibraryCards> =
        combine(prefs.favorites, indexLibrary.answer) { entries, answer ->
            libraryCards(entries, answer, catalog = null, keepSavedSource = true)
        }
            .flowOn(Dispatchers.Default)
            .stateIn(
                viewModelScope,
                SharingStarted.WhileSubscribed(5_000),
                libraryCards(prefs.favorites.value, null, null),
            )

    private data class LibraryRequest(
        val keys: Set<String>,
        val indexAvailable: Boolean,
        val catalogRun: String,
        val country: String,
    )

    init {
        // CAT-02: a cada mudança do histórico, dos favoritos, do estado do
        // índice ou do run do catálogo, o IndexLibrary decide o que pedir.
        // As chaves são calculadas fora da thread principal.
        viewModelScope.launch {
            combine(indexCatalog.capability, prefs.history, prefs.favorites, snapshot) { capability, watched, saved, snap ->
                val available = capability is IndexCapability.Available
                LibraryRequest(
                    keys = if (available) libraryLookupKeys(watched + saved) else emptySet(),
                    indexAvailable = available,
                    catalogRun = snap?.runId.orEmpty(),
                    country = deliveredCatalogScope(snap),
                )
            }
                .distinctUntilChanged()
                .flowOn(Dispatchers.Default)
                .collect { indexLibrary.update(it.keys, it.indexAvailable, it.catalogRun, it.country) }
        }
    }
    val searchHistory = prefs.searchHistory
    val reportedUrls = prefs.reportedUrls
    private val _remoteDestination = MutableStateFlow<String?>(null)
    val remoteDestination = _remoteDestination.asStateFlow()
    fun openRemote(destination: String) {
        _remoteDestination.value = destination
        if (searchOpen.value) closeSearch()
    }
    var searchSeries: VodTitle? = null
        private set

    fun openSearchSeries(title: VodTitle) {
        searchSeries = title
        _remoteDestination.value = "series"
    }

    fun closeRemote() {
        _remoteDestination.value = null
        searchSeries = null
    }

    private val filterOverride = MutableStateFlow<IndexFilters?>(null)

    fun filterCategory(filters: IndexFilters?) {
        if (filters == null || filters.category == _selectedCategory.value) filterOverride.value = filters
    }

    fun retryCategory() = categoryPager.retry()

    private val _selectedCategory = MutableStateFlow<String?>(null)
    val selectedCategory: StateFlow<String?> = _selectedCategory.asStateFlow()

    init {
        // CAT-02: a categoria aberta, o estado do índice, o recorte por país
        // ou o run do catálogo mudaram: o pager decide o que pedir. Declarado
        // depois de `_selectedCategory`, que o bloco lê.
        viewModelScope.launch {
            combine(_selectedCategory, indexCatalog.capability, indexCatalog.categories, snapshot, filterOverride) { slug, capability, tabs, snap, chosen ->
                if (slug == null || !indexCategoryEligible(slug, capability, tabs)) {
                    null
                } else {
                    val defaults = categoryFilters(slug, deliveredCatalogScope(snap))
                    val filters = chosen?.takeIf { it.category == slug } ?: defaults
                    IndexCategoryPager.Request(slug, filters, snap?.runId.orEmpty(), custom = filters != defaults)
                }
            }
                .distinctUntilChanged()
                .collect { categoryPager.open(it) }
        }
    }

    private val _selectedSection = MutableStateFlow<String?>(null)
    val selectedSection: StateFlow<String?> = _selectedSection.asStateFlow()

    private val _homeFocus = MutableStateFlow<HomeFocus?>(null)
    val homeFocus: StateFlow<HomeFocus?> = _homeFocus.asStateFlow()

    private val _query = MutableStateFlow("")
    val query: StateFlow<String> = _query.asStateFlow()

    private val _qualityFilter = MutableStateFlow<String?>(null)
    val qualityFilter: StateFlow<String?> = _qualityFilter.asStateFlow()

    fun setQualityFilter(q: String?) {
        _qualityFilter.value = q
        DiagnosticsLogger.log("ui", "quality_filter_changed", mapOf("quality" to (q ?: "all")))
    }

    /**
     * Índice reconstruído só quando o catálogo muda, nunca por tecla digitada.
     *
     * Normalizar o texto de cada grupo por consulta custava ~20 s no moto g7.
     */
    private val searchIndex: StateFlow<SearchIndex?> =
        snapshot
            .map { snap -> snap?.let { SearchIndex(it) } }
            .flowOn(Dispatchers.Default)
            .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), null)

    /**
     * Resultados da busca calculados fora da thread principal.
     *
     * [searchGroups] varre todos os grupos do catálogo — dezenas de milhares — e
     * era chamada de dentro da composição da lista, então cada tecla digitada
     * bloqueava a UI. O debounce absorve a rajada de teclas e o [mapLatest]
     * descarta o resultado de uma consulta já superada.
     */
    @OptIn(ExperimentalCoroutinesApi::class, FlowPreview::class)
    val searchResults: StateFlow<SearchResults> =
        combine(searchIndex, _query, _qualityFilter) { index, q, quality -> Triple(index, q, quality) }
            .debounce(SEARCH_DEBOUNCE_MS)
            .mapLatest { (index, q, quality) ->
                val groups = if (index == null || q.isBlank()) emptyList() else searchGroups(index, q, quality)
                SearchResults(query = q, quality = quality, groups = groups)
            }
            .flowOn(Dispatchers.Default)
            .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), SearchResults.EMPTY)

    private val _nowPlaying = MutableStateFlow<PlayerRequest?>(null)
    val nowPlaying: StateFlow<PlayerRequest?> = _nowPlaying.asStateFlow()

    // Episódio seguinte (UX-08). Fica aqui, e não na tela do Cinema, porque ela
    // sai da composição no PiP e o episódio seguinte tem de abrir mesmo assim.
    private val _upNext = MutableStateFlow<UpNext?>(null)
    val upNext: StateFlow<UpNext?> = _upNext.asStateFlow()

    fun setUpNext(next: UpNext) { _upNext.value = next }

    private val _details = MutableStateFlow<ChannelGroup?>(null)
    val details: StateFlow<ChannelGroup?> = _details.asStateFlow()

    private val retryCinema = MutableStateFlow(0)
    fun retryCinemaSearch() { retryCinema.value++ }

    internal val cinemaMatches = combine(controlRoomUrl, _query, retryCinema) { base, term, _ -> base to if (base.isBlank()) "" else term }
        .cinemaSearch { base, kind, term ->
            guideClient(base).titles(kind, term, 0)
        }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), CinemaMatches())

    private val _searchOpen = MutableStateFlow(false)
    val searchOpen: StateFlow<Boolean> = _searchOpen.asStateFlow()

    fun openSearch() {
        _searchOpen.value = true
        DiagnosticsLogger.log("ui", "search_opened")
    }
    // No toque, a seção volta aos mesmos resultados e à mesma posição.
    internal fun hideSearch() {
        _searchOpen.value = false
        DiagnosticsLogger.log("ui", "search_closed")
    }

    fun closeSearch() {
        hideSearch()
        _query.value = ""
    }

    private var homeRailsFor: CatalogSnapshot? = null
    private var homeRailsCache: Map<String, List<ChannelGroup>> = emptyMap()

    /**
     * Fileiras da tela inicial sem os canais já mostrados em "Em Destaque".
     * Guardado por snapshot: filtrar dezenas de milhares de grupos a cada
     * recomposição pesa na caixa de 1 GB.
     */
    fun homeRails(snap: CatalogSnapshot): Map<String, List<ChannelGroup>> {
        if (homeRailsFor !== snap) {
            homeRailsCache = withoutFeaturedRepeats(snap.groupsByCategory)
            homeRailsFor = snap
        }
        return homeRailsCache
    }

    /** Itens do hero = grupos da categoria "destaque". */
    fun heroItems(snap: CatalogSnapshot): List<ChannelGroup> =
        snap.groupsByCategory["destaque"].orEmpty()

    private var syncJob: Job? = null

    init {
        // O catálogo injetado no teste de navegação é fechado e não deve
        // disparar a sincronização de fontes ou consultar o servidor do aparelho.
        if (offline == null) syncJob = viewModelScope.launch {
            // O cache não depende da credencial: lido em paralelo com o
            // Keystore, que no Android 7 da caixa MXQ atrasava a tela inicial.
            val cached = async { repo.loadCached() }
            repo.catalogCredentials.refresh(controlRoomUrl.value)
            cached.await()
            // Mesmo com cache, atualiza em segundo plano para não perpetuar listas obsoletas.
            syncCatalog()
        }
    }

    private val _refresh = MutableStateFlow<CatalogRefresh?>(null)
    internal val refresh = _refresh.asStateFlow()

    internal fun dismissRefresh(request: CatalogRefresh) {
        _refresh.compareAndSet(request, null)
    }

    fun sync() {
        // O servidor pode devolver 304 sem passar por FETCHING. Se já estamos
        // buscando em segundo plano, o botão acompanha o mesmo pedido.
        val before = snapshot.value
        val request = CatalogRefresh()
        _refresh.value = request
        val running = syncJob?.takeIf { it.isActive }
        if (running != null) {
            viewModelScope.launch {
                running.join()
                if (running.isCancelled) dismissRefresh(request)
                else request.finish(before, snapshot.value, progress.value)
            }
            return
        }
        // Sincronização comum: o erro de uma troca de escopo anterior não vale mais.
        _scopeSync.value = ScopeSync.NONE
        DiagnosticsLogger.log("ui", "sync_requested")
        syncJob = viewModelScope.launch {
            try {
                syncCatalog()
                request.finish(before, snapshot.value, progress.value)
                syncPreferences()
            } finally {
                if (!request.result.isCompleted) dismissRefresh(request)
            }
        }
    }

    internal val touchNavigation by lazy { TouchNavigation(this) }

    internal fun openShortcut(startup: String?, formFactor: FormFactor) {
        if (startup == null) return
        if (formFactor != FormFactor.TV) {
            closeRemote()
            closeDetails()
            if (searchOpen.value) closeSearch()
            touchNavigation.settings = false
            touchNavigation.detailState.value = null
        }
        when {
            startup.startsWith("cat:") -> selectCategory(startup.removePrefix("cat:"))
            startup == "favorites" -> showFavorites()
            startup == "recents" -> showRecents()
            startup == "addons" -> openRemote("addons")
        }
        if (formFactor != FormFactor.TV) {
            val section = touchSection(selectedCategory.value, homeFocus.value, false, null)
            touchNavigation.reset(section)
        }
    }

    fun selectCategory(slug: String?) {
        _selectedCategory.value = slug
        filterOverride.value = null
        _selectedSection.value = null
        _homeFocus.value = null
    }

    fun selectSection(title: String?) { _selectedSection.value = title }
    fun showLive() {
        selectCategory(null)
        _homeFocus.value = HomeFocus.LIVE
    }

    internal fun liveRows(base: String) = kotlinx.coroutines.flow.flow {
        if (base.isBlank()) return@flow
        while (true) {
            val rows = try {
                guideClient(base).guideNow()
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                // Servidor antigo, offline ou guia indisponível: ficam as categorias locais.
                emptyList()
            }
            emit(rows)
            kotlinx.coroutines.delay(30_000)
        }
    }.flowOn(Dispatchers.IO)

    fun showFavorites() {
        filterOverride.value = null
        _selectedCategory.value = null
        _selectedSection.value = null
        _homeFocus.value = HomeFocus.FAVORITES
    }
    fun showRecents() {
        filterOverride.value = null
        _selectedCategory.value = null
        _selectedSection.value = null
        _homeFocus.value = HomeFocus.RECENTS
    }
    fun setQuery(q: String) { _query.value = q }
    fun submitSearch() {
        prefs.pushSearch(_query.value)
        DiagnosticsLogger.log("ui", "search_submitted", mapOf("length" to _query.value.length.toString()))
    }
    fun clearSearchHistory() {
        prefs.clearSearchHistory()
        DiagnosticsLogger.log("ui", "search_history_cleared")
    }
    fun reportBadSource(url: String) {
        prefs.reportBadSource(url)
        DiagnosticsLogger.log("player", "source_reported", mapOf("url_hash" to url.hashCode().toString()))
    }
    fun exportDiagnostics() {
        DiagnosticsShare.share(getApplication())
    }

    fun play(group: ChannelGroup) {
        pendingTitle?.cancel()
        val base = controlRoomUrl.value
        if (base.isBlank() || !SourceChoice.isTitle(group) || group.variants.size > 1) {
            startPlayback(vodHistory.ordered(group))
            return
        }

        val saved = savedTitle(group)
        val ids = (listOf(group.key) + saved?.source_ids.orEmpty() + listOfNotNull(saved?.progress_key))
            .distinct().map { it.removePrefix(VOD_ID_PREFIX) }
        // No caso comum, a fonte salva já é a boa: abrir sem esperar a rede.
        val waitForSources = vodHistory.needsRefresh(group)
        if (!waitForSources) startPlayback(group)
        pendingTitle = viewModelScope.launch {
            val current = try {
                kotlinx.coroutines.withTimeoutOrNull(2500L) {
                    RemoteHubClient(base) { repo.catalogCredentials.bearerToken(base) }.sourcesOfAny(ids)
                }.orEmpty()
            } catch (error: kotlinx.coroutines.CancellationException) {
                throw error
            } catch (error: Exception) {
                DiagnosticsLogger.log("player", "title_sources_unavailable", mapOf("reason" to error.javaClass.simpleName))
                emptyList()
            }
            val updated = vodHistory.ordered(group.withCurrentSources(current))
            if (waitForSources) {
                startPlayback(updated)
            } else {
                // A reprodução já começou. Mesmo que tenha falhado durante a consulta,
                // a fonte aberta precisa ficar antes das reservas para a troca avançar.
                _nowPlaying.value?.takeIf { it.group === group }?.let { request ->
                    val variants = listOf(request.variant) + updated.variants.filter { it.url != request.variant.url }
                    _nowPlaying.value = request.copy(group = updated.copy(primary = request.variant, variants = variants))
                }
            }
        }
    }

    private fun startPlayback(group: ChannelGroup) {
        // Só fontes tocáveis (ATV-16): nunca uma URL vazia. Com todas
        // denunciadas, vale a primeira da lista.
        val best = firstSourceToPlay(group, prefs.reportedUrls.value)
        _nowPlaying.value = PlayerRequest(group = group, variant = best)
        remember(group, best)
        DiagnosticsLogger.log(
            "player",
            "play_requested",
            mapOf(
                "channel" to group.display_name,
                "variants" to SourceChoice.playableCount(group).toString(),
                "quality" to best.quality,
                "source" to best.source,
            ),
        )
    }

    fun playVariant(group: ChannelGroup, variantUrl: String) {
        pendingTitle?.cancel()
        val v = group.variants.firstOrNull { it.url == variantUrl } ?: group.primary
        _nowPlaying.value = PlayerRequest(group = group, variant = v)
        remember(group, v)
        DiagnosticsLogger.log(
            "player",
            "variant_selected",
            mapOf(
                "channel" to group.display_name,
                "quality" to v.quality,
                "source" to v.source,
                "url_hash" to v.url.hashCode().toString(),
            ),
        )
    }

    /** Num filme ou título de addon, o histórico guarda o título: trocar de fonte não cria outro cartão. */
    private fun remember(group: ChannelGroup, variant: ChannelVariant) {
        if (SourceChoice.isTitle(group)) {
            prefs.pushHistory(titleEntry(group, variant, savedTitle(group)), replaces = group.variants.mapTo(HashSet()) { it.id })
        } else if (group.key.startsWith(ADDON_ID_PREFIX)) {
            val entry = addonEntry(group, variant)
            prefs.pushHistory(entry, replaces = prefs.history.value.map { it.id }.filterTo(HashSet()) { addonTitleId(it) == entry.id })
        } else prefs.pushHistory(variant.toChannel())
    }

    private fun savedTitle(group: ChannelGroup): Channel? = prefs.history.value.firstOrNull { it.id == group.key }

    fun retryPlayer() {
        val current = _nowPlaying.value ?: return
        _nowPlaying.value = current.copy(reloadToken = current.reloadToken + 1)
        DiagnosticsLogger.log("player", "retry_requested", mapOf("url_hash" to current.variant.url.hashCode().toString()))
    }

    fun closePlayer() {
        pendingTitle?.cancel()
        _nowPlaying.value = null
        _upNext.value = null
        DiagnosticsLogger.log("player", "closed")
    }

    fun openDetails(group: ChannelGroup) { _details.value = group }
    fun closeDetails() { _details.value = null }
    fun playFromDetails(group: ChannelGroup) { _details.value = null; play(group) }

    fun toggleFavorite(channel: Channel) {
        prefs.toggleFavorite(channel)
        DiagnosticsLogger.log(
            "ui",
            "favorite_toggled",
            mapOf("channel" to channel.title, "source" to channel.source),
        )
    }
    fun isFavorite(id: String) = prefs.isFavorite(id)

    /** Coração do card pela regra de [isCardFavorite]: qualquer fonte dele conta. */
    fun toggleCardFavorite(card: ChannelGroup) = toggleCardFavorite(card, emptySet())

    /** [known]: ids de favoritos que a ficha guardou ao abrir (ver [cardFavorites]). */
    fun toggleCardFavorite(card: ChannelGroup, known: Set<String>) {
        cardFavoriteToggles(card, prefs.favorites.value, favoriteCards.value, known).forEach(::toggleFavorite)
    }

    private val results = CatalogResults()
    fun searchGroups(index: SearchIndex, q: String, quality: String?) = results.searchGroups(index, q, quality)
    fun sectionsFor(slug: String, groups: List<ChannelGroup>) = results.sectionsFor(slug, groups)

    val isSyncing: Boolean
        get() = progress.value.phase == SyncPhase.FETCHING || progress.value.phase == SyncPhase.BUILDING
}

/** Curto para não parecer atraso, longo para absorver a rajada de teclas. */
private const val SEARCH_DEBOUNCE_MS = 120L
private const val PREFERENCE_ATTEMPTS = 3

/** Busca e seções do ViewModel, independentes da Application e do ciclo de vida. */
internal class CatalogResults {
    fun searchGroups(index: SearchIndex, q: String, quality: String?): List<ChannelGroup> {
        val needle = normalizeText(q)
        if (needle.isBlank()) return emptyList()
        // A categoria publicada pode não ter o mesmo nome do grupo da playlist.
        val categoryKeys = index.categoryKeys(needle)
        val scored = ArrayList<Pair<ChannelGroup, Int>>()
        for (entry in index.entries) {
            if (quality != null && quality !in entry.group.qualities) continue
            val score = maxOf(fuzzyScore(entry, needle), if (categoryKeys?.contains(entry.group.key) == true) 25 else 0)
            if (score > 0) scored.add(entry.group to score)
        }
        return scored.sortedByDescending { it.second }.map { it.first }
    }

    private fun fuzzyScore(entry: SearchIndex.Entry, needle: String): Int {
        val exact = searchScore(entry, needle)
        if (exact > 0) return exact
        if (needle.length < 3) return 0
        return if (subsequenceMatch(entry.name, needle)) 5 else 0
    }

    private fun subsequenceMatch(haystack: String, needle: String): Boolean {
        var i = 0
        for (c in haystack) {
            if (i < needle.length && c == needle[i]) i++
            if (i == needle.length) return true
        }
        return i == needle.length
    }

    private fun searchScore(entry: SearchIndex.Entry, needle: String): Int {
        if (needle.isBlank()) return 0
        return when {
            entry.name == needle -> 100
            entry.name.startsWith(needle) -> 80
            entry.brand.startsWith(needle) -> 70
            entry.name.contains(needle) -> 50
            entry.brand.contains(needle) -> 40
            entry.groupName.contains(needle) -> 25
            entry.sources.any { it.contains(needle) } -> 10
            else -> 0
        }
    }

    /**
     * Chamada de dentro da composição da lista: sem cache, cada recomposição
     * reclassificava todos os grupos da categoria. A lista só muda quando o
     * snapshot muda, então a identidade dela serve de chave.
     */
    private var sectionsCache: Pair<Pair<String, List<ChannelGroup>>, List<Pair<String, List<ChannelGroup>>>>? = null

    fun sectionsFor(slug: String, groups: List<ChannelGroup>): List<Pair<String, List<ChannelGroup>>> {
        sectionsCache?.let { (key, cached) ->
            if (key.first == slug && key.second === groups) return cached
        }
        val sections = computeSections(slug, groups)
        sectionsCache = (slug to groups) to sections
        return sections
    }

    private fun computeSections(slug: String, groups: List<ChannelGroup>): List<Pair<String, List<ChannelGroup>>> {
        val rules = SECTION_RULES[slug] ?: return listOf("" to groups)
        val buckets = LinkedHashMap<String, MutableList<ChannelGroup>>()
        rules.forEach { buckets[it.title] = ArrayList() }
        val others = ArrayList<ChannelGroup>()
        for (g in groups) {
            val hay = normalizeText("${g.display_name} ${g.brand} ${g.group}")
            val rule = rules.firstOrNull { r -> r.keywords.any { it in hay } }
            if (rule != null) buckets[rule.title]!!.add(g) else others.add(g)
        }
        val out = ArrayList<Pair<String, List<ChannelGroup>>>()
        for (r in rules) {
            val items = buckets[r.title]!!
            if (items.isNotEmpty()) out.add(r.title to items)
        }
        // Nenhuma emissora reconhecida: "Outros" sozinho não diz nada, e o
        // título em branco faz a tela usar o nome da categoria.
        if (out.isEmpty()) return listOf("" to groups)
        if (others.isNotEmpty()) out.add("Outros" to others)
        return out
    }

    private data class SectionRule(val title: String, val keywords: List<String>)

    private companion object {
        val SECTION_RULES: Map<String, List<SectionRule>> = mapOf(
            "esportes" to listOf(
                SectionRule("ESPN", listOf("espn")),
                SectionRule("SporTV", listOf("sportv", "sport tv")),
                SectionRule("Premiere", listOf("premiere")),
                SectionRule("Combate", listOf("combate")),
                SectionRule("UFC", listOf("ufc", "fight pass")),
                SectionRule("Band Sports", listOf("bandsport", "band sport")),
                SectionRule("Canal Off", listOf("canal off", "off")),
                SectionRule("TNT Sports", listOf("tnt sport", "tnt sports", "esporte interativo")),
                SectionRule("DAZN", listOf("dazn")),
                SectionRule("NBA / Basquete", listOf("nba", "basquete", "basketball")),
                SectionRule("Futebol", listOf("futebol", "football", "soccer", "liga", "league", "champions", "copa", "cup")),
                SectionRule("Fórmula / Motor", listOf("f1", "formula", "motor", "moto", "nascar", "wec")),
                SectionRule("Luta", listOf("wwe", "boxing", "boxe", "mma", "wrestling")),
            ),
            "noticias" to listOf(
                SectionRule("GloboNews", listOf("globonews", "globo news")),
                SectionRule("CNN", listOf("cnn")),
                SectionRule("Band News", listOf("bandnews", "band news")),
                SectionRule("Record News", listOf("record news")),
                SectionRule("Jovem Pan", listOf("jovem pan", "jp news")),
                SectionRule("Internacional", listOf("bbc", "euronews", "france 24", "al jazeera", "sky news", "dw")),
            ),
            "infantil" to listOf(
                SectionRule("Cartoon / Boomerang", listOf("cartoon", "boomerang")),
                SectionRule("Disney", listOf("disney")),
                SectionRule("Nickelodeon", listOf("nick", "nickelodeon")),
                SectionRule("Discovery Kids", listOf("discovery kids", "discoverykids")),
                SectionRule("Gloob", listOf("gloob")),
            ),
            "filmes-series" to listOf(
                SectionRule("Telecine", listOf("telecine")),
                SectionRule("HBO / Max", listOf("hbo", "max")),
                SectionRule("Megapix", listOf("megapix")),
                SectionRule("Universal / Studio", listOf("universal", "studio", "warner", "sony", "paramount", "fox", "axn", "tnt")),
                SectionRule("Space / TBS", listOf("space", "tbs")),
            ),
        )
    }

    private fun normalizeText(s: String): String = normalizeForSearch(s)
}

/** Compilada uma vez: recompilar por chamada dominava o custo da busca. */
private val COMBINING_MARKS = Regex("\\p{Mn}+")

fun normalizeForSearch(s: String): String =
    Normalizer.normalize(s.lowercase(Locale.ROOT), Normalizer.Form.NFKD)
        .replace(COMBINING_MARKS, "")
        .trim()

/**
 * Texto de cada grupo já normalizado, montado uma vez por snapshot.
 *
 * A normalização (minúsculas + NFKD + remoção de acentos) custa muito mais que
 * a comparação, e o texto dos canais não muda entre consultas. Refazê-la a cada
 * tecla levava ~20 s por consulta no catálogo de 22 mil grupos.
 */
class SearchIndex(snapshot: CatalogSnapshot) {
    // Guarda as listas existentes. Só materializa as chaves da categoria consultada.
    private val byTitle = snapshot.categories.associate { normalizeForSearch(it.title) to snapshot.groupsByCategory[it.slug].orEmpty() }
    fun categoryKeys(title: String) = byTitle[title]?.mapTo(HashSet()) { it.key }

    class Entry(
        val group: ChannelGroup,
        val name: String,
        val brand: String,
        val groupName: String,
        val sources: List<String>,
    )

    /** Um grupo aparece em várias categorias; a busca o considera uma vez só. */
    val entries: List<Entry> = buildList {
        val seen = HashSet<String>()
        for (groups in snapshot.groupsByCategory.values) {
            for (g in groups) {
                if (!seen.add(g.key)) continue
                add(
                    Entry(
                        group = g,
                        name = normalizeForSearch(g.display_name),
                        brand = normalizeForSearch(g.brand),
                        groupName = normalizeForSearch(g.group),
                        sources = g.variants.map { normalizeForSearch(it.source) }.distinct(),
                    ),
                )
            }
        }
    }
}

/**
 * Resultado da busca junto do termo que o gerou, para a UI distinguir "ainda
 * calculando" de "não encontrei nada" enquanto o debounce está pendente.
 */
data class SearchResults(
    val query: String,
    val quality: String?,
    val groups: List<ChannelGroup>,
) {
    fun matches(currentQuery: String, currentQuality: String?): Boolean =
        query == currentQuery && quality == currentQuality

    companion object {
        val EMPTY = SearchResults(query = "", quality = null, groups = emptyList())
    }
}

data class PlayerRequest(
    val group: ChannelGroup,
    val variant: com.streamworks.android.catalog.ChannelVariant,
    val reloadToken: Long = 0,
)

enum class HomeFocus { FAVORITES, RECENTS, LIVE }

/** Só o pedido explícito mostra aviso. Uma consulta automática não cobre a tela. */
internal class CatalogRefresh {
    val result = kotlinx.coroutines.CompletableDeferred<String>()

    fun finish(before: CatalogSnapshot?, after: CatalogSnapshot?, progress: SyncProgress) {
        val message = when {
            progress.phase == SyncPhase.ERROR -> when {
                progress.serverUnavailable -> progress.error ?: "Servidor indisponível."
                progress.error?.startsWith("Nenhuma fonte") == true -> "Nenhuma fonte respondeu com canais."
                progress.error?.startsWith("Nenhum canal") == true -> "Nenhum canal compatível foi encontrado."
                else -> "Não foi possível carregar o catálogo. Confira a conexão."
            }
            after == null -> "Não foi possível carregar o catálogo."
            before === after || (before != null && !before.partial && before.scope == after.scope &&
                before.origin == after.origin && before.runId == after.runId &&
                (after.runId.isNotBlank() || before.builtAt == after.builtAt)) -> "Nada mudou"
            else -> "Atualizado agora"
        }
        result.complete(message)
    }
}
