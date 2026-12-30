package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.imePadding
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.ui.draw.drawBehind
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.player.PipState
import com.streamworks.android.player.rememberPlaybackController
import kotlinx.coroutines.launch

@Composable
fun StreamworksRoot(vm: CatalogViewModel, isInPip: Boolean = false) {
    val snapshot by vm.snapshot.collectAsStateWithLifecycle()
    // Abertura a frio medida pelo sistema ("Fully drawn" no logcat e nas
    // métricas do Play): conta até a tela inicial ter canais, não só a activity.
    val fullyDrawnActivity = androidx.activity.compose.LocalActivity.current
    androidx.compose.runtime.LaunchedEffect(snapshot != null) {
        if (snapshot != null) runCatching { fullyDrawnActivity?.reportFullyDrawn() }
    }
    val progress by vm.progress.collectAsStateWithLifecycle()
    val nowPlaying by vm.nowPlaying.collectAsStateWithLifecycle()
    val upNext by vm.upNext.collectAsStateWithLifecycle()
    val details by vm.details.collectAsStateWithLifecycle()
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val detailFavoriteCards by vm.favoriteCards.collectAsStateWithLifecycle()
    val controlRoomUrl by vm.controlRoomUrl.collectAsStateWithLifecycle()
    val catalogTokenConfigured by vm.catalogTokenConfigured.collectAsStateWithLifecycle()
    val endpointError by vm.endpointError.collectAsStateWithLifecycle()
    val remoteDestination by vm.remoteDestination.collectAsStateWithLifecycle()
    val playback = rememberPlaybackController()
    androidx.lifecycle.compose.LifecycleStartEffect(vm) {
        vm.libraryVisible.value = true
        onStopOrDispose {
            vm.libraryVisible.value = false
            playback.current?.saveProgress()
        }
    }
    val activity = LocalActivity.current
    val tvRoot = LocalFormFactor.current == FormFactor.TV
    BackHandler(enabled = !isInPip && nowPlaying != null) {
        playback.stopAndClear()
        vm.closePlayer()
    }
    BackHandler(enabled = !isInPip && nowPlaying == null && details != null) {
        vm.closeDetails()
    }

    // Aberta a partir da busca, a ficha (ou o player) ficava com o teclado por
    // cima: o campo continuava com o foco na tela de baixo. Na TV o texto vem do
    // teclado do app, e limpar o foco tiraria o D-pad do lugar.
    val covered = details != null || nowPlaying != null
    val focusManager = androidx.compose.ui.platform.LocalFocusManager.current
    if (!tvRoot) LaunchedEffect(covered) { if (covered) focusManager.clearFocus() }

    val pipEligible = nowPlaying != null && playback.current?.isCasting != true
    LaunchedEffect(pipEligible) {
        PipState.eligible = pipEligible
        updatePipEligibility(activity, pipEligible)
    }
    DisposableEffect(activity) {
        onDispose {
            PipState.eligible = false
            updatePipEligibility(activity, false)
        }
    }

    // A superfície permanece no mesmo ponto da composição durante a animação
    // do PiP, em vez de desmontar/reconstruir a árvore inteira do player.
    Box(
        Modifier
            .fillMaxSize()
            .appBackground()
            .then(if (tvRoot) Modifier.tvBackToHandlers() else Modifier),
    ) {
        val snap = snapshot
        val navigation = if (tvRoot) null else vm.touchNavigation
        val section = if (navigation == null) TouchSection.HOME else {
            val category by vm.selectedCategory.collectAsStateWithLifecycle()
            val focus by vm.homeFocus.collectAsStateWithLifecycle()
            val search by vm.searchOpen.collectAsStateWithLifecycle()
            touchSection(category, focus, search, remoteDestination)
        }
        // Quem está digitando o endereço não perde o texto quando o catálogo fica pronto.
        var connecting by remember { mutableStateOf(false) }
        val catalog: @Composable () -> Unit = {
            // Ficha ou player abertos por cima: ao fechar, o foco volta ao cartão.
            if (!isInPip) OverlayFocusHost(
                overlayOpen = details != null || nowPlaying != null || (tvRoot && remoteDestination != null),
                modifier = Modifier.behindOverlay(details != null || nowPlaying != null || remoteDestination != null),
            ) { when (snap.takeUnless { connecting }) {
                null -> SyncScreen(
                    progress,
                    onRetry = vm::sync,
                    controlRoomUrl = controlRoomUrl,
                    tokenConfigured = catalogTokenConfigured,
                    endpointError = endpointError,
                    onSaveEndpoint = vm::saveControlRoomUrl,
                    onClearEndpoint = vm::clearControlRoomUrl,
                    ready = snap != null,
                    onFormOpen = { connecting = it },
                )
                else -> CatalogScreen(
                    vm,
                    snap!!,
                    controlRoomUrl,
                    catalogTokenConfigured,
                    endpointError,
                    navigation = navigation,
                    overlayOpen = details != null || nowPlaying != null || remoteDestination != null,
                )
            } }

            if (!isInPip) remoteDestination?.let { destination ->
                val history by vm.continueWatching.collectAsStateWithLifecycle()
                RemoteHubScreen(
                    controlRoomUrl, destination, onClose = {
                        if (navigation != null && section == TouchSection.CINEMA) {
                            navigation.select(section, TouchSection.HOME)
                        } else vm.closeRemote()
                    }, onPlay = vm::play, navigation = navigation, onUpNext = vm::setUpNext,
                    active = nowPlaying == null && details == null,
                    searchSeries = vm.searchSeries,
                    recent = remember(history) { history.recentTitles(cinema = true) },
                )
            }
        }
        if (navigation == null) catalog() else TouchFrame(
            section,
            visible = snap != null && !connecting && !isInPip && nowPlaying == null && details == null &&
                navigation.detail == null && !navigation.settings &&
                (remoteDestination == null || section == TouchSection.CINEMA),
            navigate = { navigation.select(section, it) },
            content = catalog,
        )

        if (!isInPip) details?.let { g ->
            // Lido só com a ficha aberta: a tela inicial não observa as denúncias.
            val reported by vm.reportedUrls.collectAsStateWithLifecycle()
            // Os favoritos que o card junta, guardados na abertura: valem
            // enquanto a ficha está aberta, mesmo que os cards do índice saiam.
            val knownFavorites = remember(g.key) {
                cardFavorites(g, favorites, detailFavoriteCards).mapTo(HashSet()) { it.id }
            }
            val pages by vm.categoryPages.collectAsStateWithLifecycle()
            // Fora da thread principal: sem o índice, a busca passa pelo catálogo inteiro.
            val similar by androidx.compose.runtime.produceState(emptyList<ChannelGroup>(), g.key, snap) {
                val cards = pages?.cards?.takeIf { cards -> cards.any { it.key == g.key } }
                value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Default) { similarChannels(g, cards, snap) }
            }
            ChannelDetailsPage(
                group = g,
                // ATV-16: na TV o coração é o da ficha; ele segue a regra do
                // card de "Continue assistindo" (qualquer fonte do card conta).
                // CAT-02: conta também o favorito cuja fonte não está no
                // card do servidor (parou de funcionar, ou só o nome casou).
                isFavorite = isCardFavorite(g, favorites, detailFavoriteCards, knownFavorites),
                onPlay = { vm.playFromDetails(g) },
                onPlayVariant = { url -> vm.closeDetails(); vm.playVariant(g, url) },
                onToggleFavorite = { vm.toggleCardFavorite(g, knownFavorites) },
                onClose = vm::closeDetails,
                reportedUrls = reported,
                loadGuide = vm::guideFor,
                similar = similar,
                onOpenSimilar = vm::openDetails,
                isSimilarFavorite = { card -> favorites.any { it.id == card.primary.id } },
                onToggleSimilar = { card -> vm.toggleFavorite(card.primary.toChannel()) },
            )
        }

        nowPlaying?.let { req ->
            val pages by vm.categoryPages.collectAsStateWithLifecycle()
            val indexed = remember(req.group.key, pages?.cards) {
                pages?.cards?.takeIf { cards -> cards.any { it.key == req.group.key } }
            }
            val related = remember(req.group.key, snap, indexed) {
                similarChannels(req.group, indexed, snap)
            }
            // Zapping (ATV-06): cima/baixo e CH+/CH- andam pela categoria do canal.
            val zapList = remember(req.group.key, snap, indexed) {
                zapCandidates(indexed?.let { mapOf("index" to it) } ?: snap?.groupsByCategory, req.group)
            }
            val zapIndex = zapIndex(zapList, req.group)
            LaunchedEffect(zapIndex, indexed?.size) {
                if (indexed != null && zapIndex >= 0) vm.onCategoryCardShown(zapIndex)
            }
            PlayerOverlay(
                controller = playback.require(),
                isInPip = isInPip,
                group = req.group,
                currentUrl = req.variant.url,
                reloadToken = req.reloadToken,
                onPickVariant = { url -> vm.playVariant(req.group, url) },
                onRetry = vm::retryPlayer,
                onReportBadSource = vm::reportBadSource,
                onClose = { playback.stopAndClear(); vm.closePlayer() },
                relatedGroups = related,
                isRelatedFavorite = { g -> favorites.any { it.id == g.primary.id } },
                onToggleRelatedFavorite = { g -> vm.toggleFavorite(g.primary.toChannel()) },
                onPlayRelated = { g -> vm.play(g) },
                onZap = if (zapList.isEmpty()) null else ({ delta ->
                    zapTarget(zapList, req.group, delta)?.let(vm::play)
                }),
                zapPosition = if (zapIndex >= 0) zapIndex to zapList.size else null,
                loadGuide = vm::guideFor,
                channels = zapList,
                onChannelShown = { if (indexed != null) vm.onCategoryCardShown(it) },
                upNext = upNext?.takeIf { it.after == req.group.key },
            )
        }
    }
}

// ---- Catalog (home) ------------------------------------------------------

@OptIn(ExperimentalMaterial3Api::class)
/**
 * Painel de conexões com o estado do índice de canais (CAT-02). O estado é
 * coletado aqui, e não na raiz da tela: cada sonda muda três valores, e lá
 * isso recompunha a tela inteira mesmo com o painel fechado.
 */
@Composable
private fun ConnectionSection(
    vm: CatalogViewModel,
    controlRoomUrl: String,
    snap: CatalogSnapshot,
    progress: SyncProgress,
    preferencesSync: String?,
    onCinema: () -> Unit,
) {
    val indexCapability by vm.indexCapability.collectAsStateWithLifecycle()
    val indexCategories by vm.indexCategories.collectAsStateWithLifecycle()
    val indexProbing by vm.indexProbing.collectAsStateWithLifecycle()
    ConnectionPanel(
        controlRoomUrl, snap, progress, preferencesSync, vm::syncPreferences,
        indexCapability = indexCapability,
        indexCategories = indexCategories.size,
        indexProbing = indexProbing,
        onRetryIndex = vm::retryIndexProbe,
        onCinema = onCinema,
    )
}

@Composable
internal fun CatalogScreen(
    vm: CatalogViewModel,
    snap: CatalogSnapshot,
    controlRoomUrl: String,
    catalogTokenConfigured: Boolean,
    endpointError: String?,
    overlayOpen: Boolean = false,
    navigation: TouchNavigation? = null,
) {
    val selectedCategory by vm.selectedCategory.collectAsStateWithLifecycle()
    val selectedSection by vm.selectedSection.collectAsStateWithLifecycle()
    val homeFocus by vm.homeFocus.collectAsStateWithLifecycle()
    val query by vm.query.collectAsStateWithLifecycle()
    val qualityFilter by vm.qualityFilter.collectAsStateWithLifecycle()
    val searchHistory by vm.searchHistory.collectAsStateWithLifecycle()
    val searchOpen by vm.searchOpen.collectAsStateWithLifecycle()
    val cinema by vm.cinemaMatches.collectAsStateWithLifecycle()
    val searchResults by vm.searchResults.collectAsStateWithLifecycle()
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    // ATV-16: um card por canal, já resolvido contra o catálogo fora daqui.
    val recents by vm.continueWatching.collectAsStateWithLifecycle()
    val favoriteCards by vm.favoriteCards.collectAsStateWithLifecycle()
    val categoryPages by vm.categoryPages.collectAsStateWithLifecycle()
    val progress by vm.progress.collectAsStateWithLifecycle()
    val preferencesSync by vm.preferencesSync.collectAsStateWithLifecycle()
    val catalogScope by vm.catalogScope.collectAsStateWithLifecycle()
    val scopeFallback by vm.scopeFallback.collectAsStateWithLifecycle()
    val scopeSync by vm.scopeSync.collectAsStateWithLifecycle()
    // O escopo em uso é o do catálogo na tela (gravado no snapshot), não a escolha.
    val deliveredScope = com.streamworks.android.data.deliveredCatalogScope(snap)
    // Só no modo conectado: sem servidor não há recorte para desfazer.
    val searchScope = com.streamworks.android.data.searchScopeAction(
        if (controlRoomUrl.isBlank()) "" else deliveredScope, query, scopeSync,
    )
    val searchScopeFocus = remember { SearchScopeFocus() }
    val searchInput = androidx.compose.ui.platform.LocalInputModeManager.current
    LaunchedEffect(searchScope) {
        // A ação deixou de ser clicável (virou andamento ou sumiu): com o
        // controle, o foco vai ao primeiro resultado ou, sem resultado, ao teclado.
        if (searchScope == com.streamworks.android.data.SearchScopeAction.OFFER || !searchScopeFocus.takeFocus) {
            return@LaunchedEffect
        }
        searchScopeFocus.takeFocus = false
        if (searchInput.inputMode != androidx.compose.ui.input.InputMode.Keyboard) return@LaunchedEffect
        androidx.compose.runtime.withFrameNanos { }
        if (runCatching { searchScopeFocus.firstResult.requestFocus() }.getOrDefault(false) != true) {
            runCatching { searchScopeFocus.keyboard.requestFocus() }
        }
    }
    var tvSettings by remember { mutableStateOf(false) }
    val settingsOpen = navigation?.settings ?: tvSettings
    fun settings(open: Boolean) {
        if (navigation == null) tvSettings = open else navigation.settings = open
    }
    val section = touchSection(selectedCategory, homeFocus, searchOpen, null)
    fun home() {
        if (navigation == null) vm.closeSearch() else navigation.select(section, TouchSection.HOME)
    }

    val syncing = progress.phase == SyncPhase.FETCHING || progress.phase == SyncPhase.BUILDING
    val columns = if (LocalFormFactor.current == FormFactor.TV) 1 else LocalDeviceProfile.current.posterColumns
    val tv = LocalFormFactor.current == FormFactor.TV
    val recentChannels = remember(recents) { recents.recentTitles(cinema = false) }
    // Congela o recorte sob a ficha para devolver o foco ao mesmo cartão.
    val showcase = !tv && section == TouchSection.HOME
    val liveRows = if (showcase || (homeFocus == HomeFocus.LIVE && !searchOpen)) {
        androidx.compose.runtime.key(controlRoomUrl) {
            remember(vm, controlRoomUrl, overlayOpen) {
                if (overlayOpen) kotlinx.coroutines.flow.emptyFlow() else vm.liveRows(controlRoomUrl)
            }
                .collectAsStateWithLifecycle(initialValue = emptyList()).value
        }
    } else emptyList()

    val home = if (showcase) remember(snap, recents, favoriteCards, liveRows) {
        phoneHome(vm.heroItems(snap), snap.categories, vm.homeRails(snap), recents.cards, favoriteCards.cards, liveRows)
    } else null
    val savedProgress = if (showcase && !overlayOpen) {
        val context = androidx.compose.ui.platform.LocalContext.current
        val version by com.streamworks.android.player.SharedProgress.changes.collectAsStateWithLifecycle()
        androidx.compose.runtime.produceState(emptyMap<String, Float>(), recents, version) {
            value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                val store = com.streamworks.android.player.PlaybackProgress(context)
                recents.recentTitles(cinema = true).cards.mapNotNull { card ->
                    val aliases = card.variants.flatMap { listOf(it.id, it.url) }
                    store.fraction(card.key, aliases)?.let { card.key to it }
                }.toMap()
            }
        }.value
    } else emptyMap()

    // Raiz da TV (ATV-05): voltar com uma categoria aberta volta a "Todos";
    // sem nada aberto, pede um segundo voltar antes de sair do app. Os
    // handlers deste nível são registrados depois dos do player e da ficha,
    // então todos exigem que nenhum overlay esteja aberto, senão o voltar
    // agiria no catálogo escondido atrás do player.
    var exitArmed by remember { mutableStateOf(false) }
    LaunchedEffect(exitArmed) {
        if (exitArmed) {
            kotlinx.coroutines.delay(TV_EXIT_CONFIRM_MS)
            exitArmed = false
        }
    }
    val rail = remember { TvRailFocus() }
    val selection = tvSelection(selectedCategory, homeFocus)
    val homeList = androidx.compose.foundation.lazy.rememberLazyListState()
    val openChip = remember { androidx.compose.ui.focus.FocusRequester() }
    val backScope = androidx.compose.runtime.rememberCoroutineScope()
    BackHandler(enabled = tv && !overlayOpen && !exitArmed) {
        when {
            selectedSection != null -> vm.selectSection(null)
            // As fileiras da categoria saem da lista levando o cartão focado, e
            // o Android punha o foco no trilho. Por isso ele vai antes para o
            // chip, que continua na tela quando a categoria fecha.
            selectedCategory != null -> backScope.launch {
                homeList.scrollToItem(0)
                androidx.compose.runtime.withFrameNanos { }
                if (runCatching { openChip.requestFocus() }.getOrDefault(false) != true) rail.content.requestFocus()
                vm.showLive()
            }
            else -> exitArmed = true
        }
    }
    val searchList = androidx.compose.foundation.lazy.rememberLazyListState()
    var pending by remember { mutableStateOf<TvAction?>(null) }
    fun openLive() {
        if (navigation == null) homeList.requestScrollToItem(0) else navigation.reset(TouchSection.LIVE)
        vm.showLive()
        if (tv) pending = TvAction.LIVE
    }
    LaunchedEffect(tv, selection) {
        if (tv && !overlayOpen && !searchOpen && pending == null) {
            androidx.compose.runtime.withFrameNanos { }
            searchInput.requestInputMode(androidx.compose.ui.input.InputMode.Keyboard)
            rail.content.requestFocus()
        }
    }
    LaunchedEffect(pending, settingsOpen, searchOpen, selectedCategory, homeFocus, overlayOpen) {
        if (tv && searchOpen) {
            pending = TvAction.SEARCH
            return@LaunchedEffect
        }
        val action = pending ?: return@LaunchedEffect
        if (settingsOpen || searchOpen || overlayOpen) return@LaunchedEffect
        when (action) {
            TvAction.SEARCH, TvAction.SETTINGS -> {
                androidx.compose.runtime.withFrameNanos { }
                rail.targets.getValue(action).requestFocus()
            }
            else -> {
                if (selectedCategory != null || selection != action) return@LaunchedEffect
                homeList.scrollToItem(0)
                androidx.compose.runtime.withFrameNanos { }
                rail.content.requestFocus()
            }
        }
        pending = null
    }
    Box(Modifier.fillMaxSize()) {
        BackHandler(enabled = !overlayOpen && !settingsOpen && !searchOpen &&
            (if (tv) homeFocus != null else section.backDestination() != null)) {
            if (tv) {
                vm.selectCategory(null)
                pending = TvAction.HOME
            } else home()
        }
        val sections = androidx.compose.runtime.saveable.rememberSaveableStateHolder()
        Box(Modifier.behindOverlay(settingsOpen)) {
            val list = navigation?.lists?.getValue(section) ?: if (searchOpen) searchList else homeList
            val tvSearch = if (tv && searchOpen) remember { SearchScreenFocus() } else null
            val searchCinema = if (controlRoomUrl.isBlank()) null else cinema
            if (tvSearch != null && !overlayOpen && !settingsOpen) {
                tvSearch.Follow(query, qualityFilter, searchResults, searchCinema, list, searchScopeFocus)
            }
            RefreshBox(syncing, vm::sync, tv, showIndicator = !showcase) {
                // Cada seção mantém as fileiras horizontais e a posição vertical.
                // A TV reutiliza a lista ao trocar o foco pelo controle.
                sections.SaveableStateProvider(if (tv) "tv" else section.name) {
                    if (navigation != null) LaunchedEffect(section) { navigation.restore(section) }
                    // Antes: a altura do título da fileira mais o espaço até os cartões.
                    // Na busca a barra fica por cima da lista, e o foco precisa parar abaixo dela.
                    TvFocusMargin(before = if (searchOpen) 120.dp else 52.dp, after = 18.dp) { CatalogList(tv,
                        Modifier.fillMaxSize()
                            .then(if (tvSearch == null || overlayOpen || settingsOpen) Modifier else
                                Modifier.tvSearchKeys({ vm.query.value }, { tvSearch.cancel(); vm.setQuery(it) }, {
                                    vm.submitSearch()
                                    tvSearch.confirm(vm.query.value)
                                }))
                            .then(if (showcase) Modifier else Modifier.safeAreaPadding())
                            .then(if (tv && !searchOpen) Modifier.padding(start = TV_RAIL_ICON).tvCatalogFocus(rail, selection) else Modifier),
                        state = list,
                    ) {
                        // Top bar; com a busca aberta a SearchBar ocupa o mesmo lugar.
                        if (showcase && (home?.hero.isNullOrEmpty() || progress.phase == SyncPhase.ERROR)) item {
                            Spacer(Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top)).height(60.dp))
                        }
                        if (!showcase && (!tv || searchOpen)) item {
                            if (searchOpen) Spacer(Modifier.height(if (tv) 56.dp else 72.dp)) else TopBar(
                                title = "StreamWorks",
                                subtitle = null,
                                onSettings = { settings(true) },
                            )
                        }

                        if (!searchOpen && progress.phase == SyncPhase.ERROR) item(key = "sync-error") {
                            SyncErrorBanner(progress, snap.builtAt, onRetry = vm::sync)
                        }

                        if (!searchOpen) {
                            homeContent(
                                vm, snap, selectedCategory, selectedSection, homeFocus, favorites, if (showcase) recents else recentChannels, favoriteCards, categoryPages, syncing,
                                columns,
                                home, savedProgress,
                                onCategory = { slug ->
                                    navigation?.select(section, TouchSection.LIVE)
                                    navigation?.reset(TouchSection.LIVE)
                                    vm.selectCategory(slug)
                                },
                                tv = tv,
                                liveRows = liveRows,
                                onLive = ::openLive,
                                openChip = openChip,
                                covered = overlayOpen || settingsOpen,
                            )
                        } else {
                            searchContent(
                                vm, query, qualityFilter, searchHistory, searchResults,
                                tv = tv,
                                categories = snap.categories,
                                cinema = searchCinema,
                                tvSearch = tvSearch,
                                scopeAction = searchScope,
                                scopeFocus = searchScopeFocus,
                            )
                        }
                    } }
                }
            }

            if (showcase) Column(
                Modifier.fillMaxWidth().drawBehind {
                    val alpha = if (list.firstVisibleItemIndex > 0) 1f
                        else (list.firstVisibleItemScrollOffset / 64.dp.toPx()).coerceIn(0f, 1f)
                    drawRect(SW.Ink, alpha = alpha)
                }.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top)),
            ) {
                TopBar("StreamWorks", null) { settings(true) }
                if (syncing) androidx.compose.material3.LinearProgressIndicator(
                    Modifier.fillMaxWidth().height(2.dp), color = SW.VioletSoft, trackColor = SW.GlassFill,
                )
            }

            if (tv && !searchOpen) TvRail(rail, selection, active = !overlayOpen && !settingsOpen) { action ->
                exitArmed = false
                when (action) {
                    TvAction.MOVIES -> vm.openRemote("cinema")
                    TvAction.SERIES -> vm.openRemote("series")
                    TvAction.SEARCH -> {
                        searchList.requestScrollToItem(0)
                        vm.openSearch()
                    }
                    TvAction.SETTINGS -> {
                        settings(true)
                        pending = action
                    }
                    TvAction.FAVORITES -> {
                        vm.showFavorites()
                        pending = action
                    }
                    TvAction.LIVE -> openLive()
                    TvAction.HOME -> {
                        vm.selectCategory(null)
                        pending = action
                    }
                }
            }

            // Overlay de busca (cobre o topo quando aberto).
            AnimatedVisibility(
                visible = searchOpen,
                enter = fadeIn() + slideInVertically { -it / 4 },
                exit = if (tv) androidx.compose.animation.ExitTransition.None else fadeOut() + slideOutVertically { -it / 4 },
            ) {
                SearchBar(
                    query = query,
                    onQueryChange = vm::setQuery,
                    onSubmit = vm::submitSearch,
                    onClose = ::home,
                    readOnly = tv,
                )
            }
            BackHandler(enabled = !overlayOpen && searchOpen, onBack = ::home)
        }

        AnimatedVisibility(
            visible = settingsOpen,
            enter = fadeIn() + slideInVertically { it / 4 },
            exit = if (tv) androidx.compose.animation.ExitTransition.None else fadeOut() + slideOutVertically { it / 4 },
        ) {
            // ATV-11: a tela de conexões é desenhada sobre o catálogo. Sem
            // pedir o foco e sem prendê-lo, as setas andavam pelos cartões
            // escondidos e nada aqui era alcançável pelo controle.
            val settingsFocus = remember { androidx.compose.ui.focus.FocusRequester() }
            val settingsInput = androidx.compose.ui.platform.LocalInputModeManager.current
            LaunchedEffect(Unit) {
                if (tv || settingsInput.inputMode == androidx.compose.ui.input.InputMode.Keyboard) {
                    androidx.compose.runtime.withFrameNanos { }
                    runCatching { settingsFocus.requestFocus() }
                }
            }
            Box(
                Modifier
                    .fillMaxSize()
                    .background(SW.Ink)
                    .safeAreaPadding()
                    .imePadding()
                    .recoversFocus(settingsOpen && !overlayOpen, settingsFocus)
                    .focusProperties { onExit = { if (settingsOpen && !overlayOpen) cancelFocusChange() } }
                    .focusGroup()
                    .verticalScroll(rememberScrollState())
                    .padding(Space.dp24),
            ) {
                Column(Modifier.fillMaxWidth()) {
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(
                                if (tv) "Conexões" else "Configurações",
                                color = SW.TextPrimary,
                                style = MaterialTheme.typography.headlineSmall,
                            )
                            Text(
                                "Escolha de onde vem o catálogo e confira a conexão.",
                                color = SW.TextMuted,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        Box(
                            Modifier
                                .size(if (tv) 44.dp else 48.dp)
                                .clip(CircleShape)
                                .background(SW.GlassFill)
                                .focusRequester(settingsFocus)
                                .focusHalo(22)
                                .clickable { settings(false) },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                Icons.Filled.Close,
                                contentDescription = "Fechar configurações",
                                tint = SW.TextPrimary,
                            )
                        }
                    }
                    Spacer(Modifier.height(22.dp))
                    if (!tv) Text("Servidor", color = SW.VioletSoft, style = MaterialTheme.typography.titleMedium)
                    ControlRoomPanel(
                        url = controlRoomUrl,
                        tokenConfigured = catalogTokenConfigured,
                        error = endpointError,
                        onSave = vm::saveControlRoomUrl,
                        onClear = vm::clearControlRoomUrl,
                        initiallyExpanded = true,
                    )
                    Spacer(Modifier.height(22.dp))
                    if (tv) {
                        TvSettingsAction("Compartilhar diagnóstico", vm::exportDiagnostics)
                        TvSettingsAction("Atualizar fontes", vm::sync)
                        TvSettingsAction("Estatísticas") { vm.openRemote("stats") }
                        TvSettingsAction("Addons") { vm.openRemote("addons") }
                        Spacer(Modifier.height(22.dp))
                    }
                    ConnectionSection(vm, controlRoomUrl, snap, progress, preferencesSync, onCinema = {
                        if (!tv) settings(false)
                        vm.openRemote("cinema")
                    })
                    // ATV-14: o escopo só existe no modo conectado.
                    if (controlRoomUrl.isNotBlank()) {
                        Spacer(Modifier.height(22.dp))
                        CatalogScopePanel(
                            preference = catalogScope,
                            delivered = deliveredScope,
                            fallback = scopeFallback,
                            scopeSync = scopeSync,
                            progress = progress,
                            onSelect = vm::setCatalogScope,
                        )
                    }
                    Spacer(Modifier.height(22.dp))
                    if (!tv) {
                        Text("Fontes e sincronização", color = SW.VioletSoft, style = MaterialTheme.typography.titleMedium)
                        TvSettingsAction("Atualizar fontes", vm::sync)
                        TvSettingsAction("Addons") { vm.openRemote("addons") }
                        Text("Estatísticas e diagnóstico", color = SW.VioletSoft, style = MaterialTheme.typography.titleMedium)
                        TvSettingsAction("Estatísticas") { vm.openRemote("stats") }
                        TvSettingsAction("Compartilhar diagnóstico", vm::exportDiagnostics)
                    }
                }
            }
        }
        BackHandler(enabled = !overlayOpen && settingsOpen) { settings(false) }

        val refresh by vm.refresh.collectAsStateWithLifecycle()
        refresh?.let {
            RefreshNotice(it, Modifier.align(Alignment.BottomCenter).safeAreaPadding(), vm::dismissRefresh)
        }

        AnimatedVisibility(
            visible = exitArmed,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.align(Alignment.BottomCenter).safeAreaPadding().padding(bottom = Space.dp12),
        ) {
            Text(
                "Aperte voltar de novo para sair",
                color = SW.TextPrimary,
                style = MaterialTheme.typography.labelLarge,
                modifier = Modifier
                    .clip(RoundedCornerShape(Radius.Poster.dp))
                    .background(SW.Surface90)
                    .padding(horizontal = 18.dp, vertical = 10.dp),
            )
        }
    }
}

@Composable
internal fun RefreshNotice(request: CatalogRefresh, modifier: Modifier = Modifier, dismiss: (CatalogRefresh) -> Unit) {
    var text by remember(request) { mutableStateOf("Atualizando…") }
    LaunchedEffect(request) {
        // Até a resposta imediata do cache deve dar tempo de ler o início.
        kotlinx.coroutines.delay(600)
        text = request.result.await()
        kotlinx.coroutines.delay(4_000)
        dismiss(request)
    }
    Text(
        text, color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge,
        modifier = modifier.padding(Space.dp12).background(SW.Elevated, RoundedCornerShape(Radius.Poster.dp))
            .padding(horizontal = 18.dp, vertical = 10.dp),
    )
}
