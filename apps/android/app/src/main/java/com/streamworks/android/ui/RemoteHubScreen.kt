package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.focus.focusProperties
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.clickable
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import coil3.compose.AsyncImage
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.addonRef
import com.streamworks.android.data.isAddonSeries

/**
 * Cinema e Estatísticas, as duas telas que leem o servidor além do catálogo.
 * Só leitura: o app não dispara operações do pipeline.
 */
@Composable
internal fun RemoteHubScreen(
    base: String,
    destination: String,
    onClose: () -> Unit,
    onPlay: (ChannelGroup) -> Unit,
    active: Boolean = true,
    recent: LibraryCards = LibraryCards.EMPTY,
    searchSeries: VodTitle? = null,
    onUpNext: (UpNext) -> Unit = {},
    navigation: TouchNavigation? = null,
) {
    val vm: RemoteHubViewModel = viewModel()
    val state by vm.state.collectAsStateWithLifecycle()
    val operation = destination == "stats" || destination == "addons"
    val keepCinema = navigation != null && !operation && searchSeries == null
    LaunchedEffect(base, destination, searchSeries) {
        if (keepCinema) vm.resumeCinema(base, destination) else vm.connect(base, destination, searchSeries)
    }
    DisposableEffect(vm, keepCinema) { onDispose { if (!keepCinema) vm.disconnect() } }
    // Com o player por cima, esta tela fica parada embaixo: não toma o voltar
    // nem prende o foco. Antes o voltar do player fechava o Cinema inteiro.
    // Estatísticas: o foco começa no "Voltar", que existe desde o primeiro
    // quadro; os blocos só aparecem depois de ~1 MB de resposta.
    val statsBack = remember { FocusRequester() }
    CompositionLocalProvider(LocalRemoteActive provides active) {
        FocusTrap(
            Modifier.fillMaxSize().appBackground().behindOverlay(!active),
            trap = navigation == null || operation || navigation.detail != null,
            initial = if (operation) statsBack else null,
        ) {
            if (destination == "stats") {
                BackHandler(enabled = active, onBack = onClose)
                StatsScreen(state, onRetry = vm::loadStats, onClose = onClose, backFocus = statsBack)
            } else if (destination == "addons") {
                BackHandler(enabled = active, onBack = onClose)
                AddonsScreen(state, vm, onClose = onClose, backFocus = statsBack)
            } else {
                CinemaScreen(state, vm, onClose, onPlay, recent, fromSearch = searchSeries != null, onUpNext = onUpNext, navigation = navigation)
            }
        }
    }
}

/** Falso enquanto o player está aberto por cima do Cinema ou das Estatísticas. */
internal val LocalRemoteActive = staticCompositionLocalOf { true }

/**
 * Tela desenhada por cima do catálogo: prende o foco e o traz para dentro.
 * Sem isto, na TV as setas andavam pelos cartões escondidos da tela inicial
 * (caixa MXQ, 2026-12-05), como na tela de Conexões (ATV-11). O pedido de foco
 * se repete por alguns quadros porque os itens de listas lazy ainda não
 * existem no primeiro quadro.
 */
@Composable
internal fun FocusTrap(modifier: Modifier = Modifier, initial: FocusRequester? = null, trap: Boolean = true, content: @Composable () -> Unit) {
    val root = remember { FocusRequester() }
    val keyboard = wantsInitialFocus()
    val active = LocalRemoteActive.current
    // Também ao voltar do player: o foco retorna para cá.
    LaunchedEffect(active) {
        // No toque o foco inicial só desenharia o contorno sem motivo.
        if (!keyboard || !active) return@LaunchedEffect
        repeat(FOCUS_TRAP_FRAMES) {
            withFrameNanos { }
            if (initial != null && runCatching { initial.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
            if (initial == null && runCatching { root.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
        }
        runCatching { root.requestFocus() }
    }
    Box(
        modifier
            .focusRequester(root)
            .recoversFocus(active && trap, root)
            // Sem `canFocus`: o próprio contêiner não pode ficar com o foco, que
            // de lá não entra nos itens com as setas.
            .focusProperties { onExit = { if (active && trap) cancelFocusChange() } }
            .focusGroup(),
    ) { content() }
}

/**
 * Tela que prende o foco e o perdeu: o item focado sumiu, ou o teclado do app
 * fechou com a lista rolada. O Compose não acha sozinho por onde recomeçar, e
 * as setas paravam de responder até sair da tela (TV, 2026-12-27). A espera
 * deixa passar quem já devolve o foco ao lugar certo. Só com D-pad ou teclado.
 */
@Composable
internal fun Modifier.recoversFocus(enabled: Boolean, target: FocusRequester): Modifier {
    var focused by remember { mutableStateOf(false) }
    val mode = androidx.compose.ui.platform.LocalInputModeManager.current.inputMode
    LaunchedEffect(focused, enabled, mode) {
        if (focused || !enabled || mode != androidx.compose.ui.input.InputMode.Keyboard) return@LaunchedEffect
        repeat(FOCUS_RECOVERY_TRIES) {
            kotlinx.coroutines.delay(FOCUS_RECOVERY_MS)
            if (runCatching { target.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
        }
    }
    return onFocusChanged { focused = it.hasFocus }
}

private const val FOCUS_RECOVERY_MS = 500L
private const val FOCUS_RECOVERY_TRIES = 20

/**
 * TV: o BACK vai sempre para os BackHandlers, em ordem. Sem isto o Compose
 * transforma o BACK em "sair do foco" (FocusDirection.Exit) quando há item
 * focado: o primeiro voltar sumia sem efeito visível, na raiz eram precisos
 * três para sair e, no player, o foco saía do botão em vez de esconder os
 * controles (visto na caixa em 2026-12-04). Fica na raiz da tela.
 */
@Composable
internal fun Modifier.tvBackToHandlers(): Modifier {
    val dispatcher = androidx.activity.compose.LocalOnBackPressedDispatcherOwner.current?.onBackPressedDispatcher
    return onPreviewKeyEvent { event ->
        if (event.key != androidx.compose.ui.input.key.Key.Back) return@onPreviewKeyEvent false
        if (event.type == androidx.compose.ui.input.key.KeyEventType.KeyUp) dispatcher?.onBackPressed()
        true
    }
}

/** Foco inicial só na TV ou com teclado/D-pad em uso, como na tela de Conexões. */
@Composable
internal fun wantsInitialFocus(): Boolean =
    LocalFormFactor.current == FormFactor.TV ||
        androidx.compose.ui.platform.LocalInputModeManager.current.inputMode == androidx.compose.ui.input.InputMode.Keyboard

/** Quadros de tentativa para o foco inicial (~0,5 s a 60 Hz). */
internal const val FOCUS_TRAP_FRAMES = 30

/** Pausa entre a última tecla do teclado da TV e a busca no servidor. */
internal const val TV_SEARCH_DEBOUNCE_MS = 700L

/** Cabeçalho das telas de servidor: voltar, título e subtítulo. */
@Composable
internal fun ScreenHeader(title: String, subtitle: String, onBack: () -> Unit, backFocus: FocusRequester? = null, trailing: @Composable () -> Unit = {}) {
    Row(
        Modifier.fillMaxWidth().padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        RoundAction(Icons.AutoMirrored.Filled.ArrowBack, "Voltar", onBack, modifier = backFocus?.let { Modifier.focusRequester(it) } ?: Modifier)
        Column(Modifier.weight(1f)) {
            Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.headlineMedium, maxLines = titleLines(), overflow = TextOverflow.Ellipsis)
            Text(subtitle, color = SW.TextMuted, style = MaterialTheme.typography.bodyMedium, maxLines = titleLines(), overflow = TextOverflow.Ellipsis)
        }
        trailing()
    }
}

@Composable
internal fun RoundAction(icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Box(
        modifier
            .phoneTarget().size(44.dp)
            .background(SW.GlassFillStrong, RoundedCornerShape(22.dp))
            .focusHalo(22)
            .clickable(interactionSource = null, indication = null, onClickLabel = label, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { Icon(icon, contentDescription = label, tint = SW.TextPrimary, modifier = Modifier.size(22.dp)) }
}

/** Chip de seleção (abas do Cinema, temporadas): mesma linguagem dos chips de categoria. */
@Composable
internal fun SelectChip(label: String, selected: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Box(
        modifier
            .background(if (selected) SW.Violet else SW.GlassFill, RoundedCornerShape(Radius.Chip.dp))
            .focusHalo(Radius.Chip)
            .semantics { this.selected = selected }
            .clickable(interactionSource = null, indication = null, onClick = onClick)
            .phoneTextTarget()
            .padding(horizontal = Space.dp16, vertical = 9.dp),
    ) {
        Text(label, color = if (selected) Color.White else SW.TextSecondary, style = MaterialTheme.typography.labelLarge, fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium)
    }
}

@Composable
internal fun StateMessage(text: String, actionLabel: String?, onAction: () -> Unit, color: Color = SW.TextSecondary, requestFocus: Boolean = true) {
    val focus = remember { FocusRequester() }
    Column(Modifier.fillMaxWidth().padding(vertical = 40.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(Space.dp16)) {
        Text(text, color = color, style = MaterialTheme.typography.bodyLarge)
        if (actionLabel != null) {
            Box(
                Modifier
                    .focusRequester(focus)
                    .background(SW.Violet, RoundedCornerShape(Radius.Poster.dp))
                    .focusHalo(Radius.Poster)
                    .clickable(interactionSource = null, indication = null, onClick = onAction)
                    .phoneTextTarget()
                    .padding(horizontal = 22.dp, vertical = 11.dp),
            ) { Text(actionLabel, color = Color.White, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold) }
            // Na TV o foco precisa cair no botão, ou o D-pad fica sem alvo.
            LaunchedEffect(requestFocus) { if (requestFocus) focus.requestFocus() }
        }
    }
}

internal fun tmdbImage(path: String, size: String): String? =
    path.takeIf { it.startsWith('/') }?.let { "https://image.tmdb.org/t/p/$size$it" }

internal fun VodTitle.displayTitle(): String = meta?.title?.ifBlank { title } ?: title

/** "2021 · Ação, Drama · 1h 58min · 14": os dados do título na página dele. */
internal fun titleFacts(item: VodTitle): String = listOfNotNull(
    item.subtitleLine().ifBlank { null }, runtimeLabel(item.meta?.runtime), item.meta?.certification?.ifBlank { null },
).joinToString(" · ")

/** "2021 · Ação, Drama" (ou o gênero da fonte quando não há metadados). */
internal fun VodTitle.subtitleLine(): String {
    val year = year ?: meta?.year
    val genres = genres.ifEmpty { meta?.genres.orEmpty() }.take(2).joinToString(", ").ifBlank { genre }
    return listOfNotNull(year?.toString(), genres.ifBlank { null }).joinToString(" · ")
}

private val CINEMA_TABS = listOf("movies" to "Filmes", "series" to "Séries", "recordings" to "Programas")
private val ADDONS_TAB = "addons" to "Addons"

@Composable
internal fun CinemaScreen(state: RemoteHubState, vm: RemoteHubViewModel, onClose: () -> Unit, onPlay: (ChannelGroup) -> Unit) =
    CinemaScreen(state, vm, onClose, onPlay, LibraryCards.EMPTY)

@Composable
internal fun CinemaScreen(
    state: RemoteHubState, vm: RemoteHubViewModel, onClose: () -> Unit,
    onPlay: (ChannelGroup) -> Unit, recent: LibraryCards, fromSearch: Boolean = false,
    onUpNext: (UpNext) -> Unit = {},
    navigation: TouchNavigation? = null,
) {
    var detail by navigation?.detailState ?: remember { mutableStateOf<VodTitle?>(null) }
    androidx.compose.runtime.SideEffect { navigation?.showingEpisodes = state.series != null }
    // Ao fechar a ficha, o foco volta ao pôster que a abriu (senão a grade
    // fica sem nada focado e o controle "some" na TV).
    var returnId by remember { mutableStateOf<String?>(null) }
    val returnFocus = remember { FocusRequester() }
    val firstTab = remember { FocusRequester() }
    // A grade continua na mesma linha quando a série sai da tela.
    val posters = navigation?.posters ?: androidx.compose.runtime.key(state.kind, state.query) { rememberLazyGridState() }
    if (navigation != null) {
        LaunchedEffect(state.kind, state.query, state.section) {
            navigation.posterFilter(state.kind, state.query, state.section)
        }
    }
    val keyboardFocus = wantsInitialFocus()
    // A aba Addons só existe quando o servidor tem addons com catálogo.
    // Standalone: sem servidor não há VOD publicado; só os addons e as listas do aparelho.
    val tabs = if (state.standalone) listOf(ADDONS_TAB) else if (state.hasAddons) CINEMA_TABS + ADDONS_TAB else CINEMA_TABS
    val tabTitle = (tabs.firstOrNull { it.first == state.kind } ?: CINEMA_TABS.first()).second.lowercase()
    LaunchedEffect(detail == null, state.series == null, state.items.isNotEmpty()) {
        if (!keyboardFocus || detail != null || returnId == null || state.items.isEmpty()) return@LaunchedEffect
        if (state.items.none { it.id == returnId }) return@LaunchedEffect
        repeat(FOCUS_TRAP_FRAMES) {
            withFrameNanos { }
            if (runCatching { returnFocus.requestFocus() }.getOrDefault(false)) {
                returnId = null
                return@LaunchedEffect
            }
        }
        returnId = null
        // O pôster saiu da tela (lista recarregada): o foco vai para a primeira aba.
        runCatching { firstTab.requestFocus() }
    }
    var searchOpen by remember { mutableStateOf(navigation != null && state.query.isNotEmpty()) }
    val tvSearch = LocalFormFactor.current == FormFactor.TV
    val searchButton = remember { FocusRequester() }
    // O campo de busca focado sai da tela ao fechar: o foco volta ao botão.
    var searchWasOpen by remember { mutableStateOf(false) }
    LaunchedEffect(searchOpen) {
        if (searchOpen) { searchWasOpen = true; return@LaunchedEffect }
        if (!searchWasOpen || !keyboardFocus) return@LaunchedEffect
        repeat(FOCUS_TRAP_FRAMES) {
            withFrameNanos { }
            if (runCatching { searchButton.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
        }
    }
    var query by remember { mutableStateOf(state.query) }
    var confirmed by remember { mutableStateOf<String?>(null) }
    val firstPoster = remember { FocusRequester() }
    val keyboard = remember { FocusRequester() }
    fun edit(value: String) {
        confirmed = null
        query = value
    }
    fun confirm() {
        confirmed = query.takeIf { it.isNotBlank() }
    }
    LaunchedEffect(confirmed, state.query, state.loading, state.items.firstOrNull()?.id) {
        if (confirmed != state.query || state.loading) return@LaunchedEffect
        if (state.items.isEmpty()) requestFocusSoon(keyboard) else {
            posters.scrollToItem(0)
            requestFocusSoon(firstPoster)
        }
        confirmed = null
    }
    // "Tentar de novo" some quando o addon responde: o foco segue para o catálogo
    // que chegou, e não para a seta de voltar.
    var retried by remember { mutableStateOf(false) }
    LaunchedEffect(state.loading, state.missingRows.isEmpty()) {
        if (state.loading || !retried) return@LaunchedEffect
        retried = false
        if (keyboardFocus && state.missingRows.isEmpty() && state.items.isNotEmpty()) requestFocusSoon(firstPoster)
    }
    fun closeSearch() {
        confirmed = null
        query = ""
        searchOpen = false
        returnId = null
        if (state.query.isNotEmpty()) vm.load(query = "")
    }
    fun closeSeries() {
        if (fromSearch) return onClose()
        returnId = state.series?.id
        vm.backToPosters()
    }
    fun retry() {
        val series = state.series
        when {
            series != null -> vm.episodes(series, state.season)
            state.items.isNotEmpty() && state.canLoadMore() -> vm.loadMore()
            else -> vm.load()
        }
    }
    BackHandler(enabled = LocalRemoteActive.current) {
        when {
            detail != null -> { vm.clearNotice(); detail = null }
            state.series != null -> closeSeries()
            searchOpen -> closeSearch()
            else -> onClose()
        }
    }
    // No acesso direto a Séries, focar Filmes faria OK trocar de aba.
    val entryTab = if (tvSearch && tabs.any { it.first == state.kind }) state.kind else tabs.first().first
    LaunchedEffect(state.standalone, entryTab) {
        if (!keyboardFocus) return@LaunchedEffect
        repeat(FOCUS_TRAP_FRAMES) {
            withFrameNanos { }
            if (runCatching { firstTab.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
        }
    }

    val input = if (tvSearch && searchOpen && state.series == null && detail == null) {
        Modifier.tvSearchKeys({ query }, ::edit, ::confirm)
    } else Modifier
    Column(Modifier.fillMaxSize().then(input).safeAreaPadding().imePadding().padding(horizontal = 18.dp).behindOverlay(detail != null)) {
        val series = state.series
        if (series == null) {
            ScreenHeader(
                "Cinema",
                cinemaSubtitle(tabTitle, state.shownTotal(), state.query),
                onClose,
            ) { RoundAction(if (searchOpen) Icons.Filled.Close else Icons.Filled.Search, if (searchOpen) "Fechar busca" else "Buscar", {
                if (searchOpen) closeSearch() else searchOpen = true
            }, Modifier.focusRequester(searchButton)) }
            if (searchOpen && tvSearch) {
                // Na TV: teclado do app (o do sistema pode não ter D-pad) e
                // resultados durante a digitação. Buscar só transfere o foco.
                Text(
                    query.ifEmpty { "Buscar em $tabTitle" },
                    color = if (query.isEmpty()) SW.TextMuted else SW.TextPrimary,
                    style = MaterialTheme.typography.titleMedium,
                    maxLines = 1,
                    modifier = Modifier.fillMaxWidth().padding(bottom = Space.dp8).background(SW.GlassFill, RoundedCornerShape(Radius.Poster.dp)).padding(horizontal = 14.dp, vertical = 10.dp),
                )
                TvKeyboard(
                    query, ::edit, Modifier.fillMaxWidth().focusRequester(keyboard).padding(bottom = 10.dp),
                    requestInitialFocus = remember { returnId == null }, onSubmit = ::confirm,
                )
                LaunchedEffect(query) {
                    if (query == state.query) return@LaunchedEffect
                    kotlinx.coroutines.delay(TV_SEARCH_DEBOUNCE_MS)
                    vm.load(query = query)
                }
            } else if (searchOpen) {
                val field = remember { FocusRequester() }
                OutlinedTextField(
                    query, { query = it },
                    label = { Text("Buscar em $tabTitle") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { vm.load(query = query) }),
                    modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp).focusRequester(field),
                )
                LaunchedEffect(Unit) { runCatching { field.requestFocus() } }
            }
            val sort: @Composable () -> Unit = {
                fun order(alphabetical: Boolean) {
                    if (state.alphabetical == alphabetical) return
                    posters.requestScrollToItem(0)
                    vm.sortTitles(alphabetical)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    SelectChip("Destaques", !state.alphabetical, { order(false) })
                    SelectChip("A–Z", state.alphabetical, { order(true) })
                }
            }
            val sortable = state.canSort && state.kind != "addons"
            Row(verticalAlignment = Alignment.CenterVertically) {
                LazyRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(vertical = 6.dp)) {
                    items(tabs, key = { it.first }) { (kind, title) ->
                        SelectChip(title, kind == state.kind, { vm.load(kind, query) }, if (kind == entryTab) Modifier.focusRequester(firstTab) else Modifier)
                    }
                }
                // Na TV a ordem divide a linha das abas: numa linha só dela, o título
                // do cartão em foco saía cortado embaixo da tela.
                if (sortable && tvSearch) sort()
            }
            if (sortable && !tvSearch) sort()
            // ADD-23: a seção filtra as fileiras; a busca já olha todos os addons.
            if (state.kind == ADDONS_TAB.first && state.sections.isNotEmpty() && state.query.isBlank()) {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(vertical = 6.dp)) {
                    item(key = "all") { SelectChip("Tudo", state.section.isEmpty(), { if (state.section.isNotEmpty()) vm.selectSection("") }) }
                    items(state.sections, key = { it.id }) { section ->
                        SelectChip(section.label, state.section == section.id, { vm.selectSection(section.id) })
                    }
                }
            }
        } else {
            ScreenHeader(series.displayTitle(), titleFacts(series).ifBlank { "Série" }, ::closeSeries) {
                val poster = detailPoster(series, null)
                val width = if (LocalFormFactor.current == FormFactor.TV) 72.dp else 52.dp
                Box(Modifier.width(width).aspectRatio(2f / 3f).semantics {
                    contentDescription = if (poster == null) "Iniciais de ${series.displayTitle()}" else "Capa de ${series.displayTitle()}"
                }) {
                    ChannelLogo(
                        poster.orEmpty(), series.displayTitle(), series.id,
                        modifier = Modifier.fillMaxSize().clip(RoundedCornerShape(Radius.Small.dp)),
                        fallbackLogos = listOf(series.logo), imagePadding = PaddingValues(0.dp),
                    )
                }
            }
            series.meta?.overview?.takeIf { it.isNotBlank() }?.let {
                Text(
                    it, Modifier.widthIn(max = 720.dp).padding(bottom = 6.dp), color = SW.TextSecondary,
                    style = MaterialTheme.typography.bodyMedium, maxLines = titleLines(3), overflow = TextOverflow.Ellipsis,
                )
            }
            if (state.seasons.size > 1) LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(vertical = 6.dp)) {
                items(state.seasons) { season ->
                    SelectChip("Temporada ${season.season}", state.season == season.season, { vm.episodes(series, season.season) })
                }
            }
        }
        if (series == null && !searchOpen && state.query.isBlank() && recent.cards.isNotEmpty()) {
            Text("Continue assistindo", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(Space.dp8), contentPadding = PaddingValues(vertical = Space.dp8)) {
                items(recent.cards, key = recent::itemKey) { title ->
                    SelectChip(title.display_name, false, { onPlay(title) })
                }
            }
        }
        if (state.loading && state.items.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = Space.dp8), color = SW.Violet)
        state.error?.let { StateMessage(it, "Tentar novamente", ::retry, SW.Rose, !searchOpen || series != null) }
        val showMissing = series == null && state.kind == "addons" && state.missingRows.isNotEmpty()
        if (showMissing) AddonRetry(state.missingRows, state.loading) { onlyPending ->
            if (!onlyPending) retried = true
            vm.retryAddon(onlyPending)
        }
        if (!showMissing && state.error == null && !state.loading && state.items.isEmpty()) {
            StateMessage(state.message ?: if (state.query.isNotBlank()) "Nada encontrado para \"${state.query}\"." else "Nenhum título disponível aqui.", "Tentar novamente", ::retry, requestFocus = !searchOpen || series != null)
        }
        val firstEpisode = remember { FocusRequester() }
        // Ao abrir a série, o pôster some e o foco iria junto: vai para o 1º episódio.
        LaunchedEffect(series?.id, state.season, state.items.isNotEmpty()) {
            if (!keyboardFocus || series == null || state.items.isEmpty() || detail != null) return@LaunchedEffect
            repeat(FOCUS_TRAP_FRAMES) {
                withFrameNanos { }
                if (runCatching { firstEpisode.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
            }
        }
        val firstId = state.items.firstOrNull()?.id
        val focusFor: (VodTitle) -> Modifier = {
            when {
                it.id == returnId -> Modifier.focusRequester(returnFocus)
                series != null && it.id == firstId -> Modifier.focusRequester(firstEpisode)
                it.id == firstId -> Modifier.focusRequester(firstPoster)
                else -> Modifier
            }
        }
        if (series != null) EpisodeGrid(state, focusFor, navigation?.episodes ?: rememberLazyGridState(), onOpen = { returnId = it.id; detail = it }) else PosterGrid(state, vm, posters, focusFor, onOpen = { item ->
            if (state.kind == "series" || item.isAddonSeries()) {
                returnId = null
                vm.episodes(item)
            } else {
                returnId = item.id
                detail = item
            }
        })
    }
    // A ficha fica aberta durante a reprodução: ao sair do player, volta-se a ela.
    detail?.let { item ->
        val addon = item.addonRef() != null
        // O player passou sozinho para o episódio seguinte: a ficha acompanha.
        // Só o que muda com ela aberta: o título tocado antes não a troca.
        val before = remember { state.playing }
        LaunchedEffect(state.playing) {
            val playing = state.playing?.takeIf { it !== before && item.episode != null && it.id != item.id } ?: return@LaunchedEffect
            detail = playing
            returnId = playing.id
            state.series?.takeIf { playing.season != state.season }?.let { vm.episodes(it, playing.season) }
        }
        // Outro título é outra página: rolagem e foco recomeçam do topo. Ao
        // fechar, o foco volta ao pôster que abriu a primeira.
        androidx.compose.runtime.key(item.id) {
            VodDetail(
                item, series = state.series,
                onPlay = { vm.playTitle(item, state.series, onPlay, onUpNext) },
                onClose = { vm.clearNotice(); detail = null },
                addon = addon, busy = state.resolving, notice = state.notice,
                onPlaySource = { vm.playTitle(item.startingAt(it), state.series, onPlay, onUpNext) },
                similar = remember(state.items) { similarTitles(item, state.items) },
                onOpen = { vm.clearNotice(); detail = it },
            )
        }
    }
}

/** "8,2 mil" para o subtítulo; o número exato não ajuda a 3 metros. */
internal fun formatCountShort(value: Int): String = when {
    value >= 1000 -> "%.1f mil".format(value / 1000.0).replace('.', ',').replace(",0 mil", " mil")
    else -> value.toString()
}

@Composable
private fun androidx.compose.foundation.layout.ColumnScope.PosterGrid(state: RemoteHubState, vm: RemoteHubViewModel, grid: androidx.compose.foundation.lazy.grid.LazyGridState, focusFor: (VodTitle) -> Modifier, onOpen: (VodTitle) -> Unit) {
    val tv = LocalFormFactor.current == FormFactor.TV
    // Rolagem contínua: perto do fim da grade, pede a próxima página.
    LaunchedEffect(grid, state.offset, state.error) {
        if (state.error != null) return@LaunchedEffect
        snapshotFlow { grid.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0 }
            .collect { last -> if (last >= grid.layoutInfo.totalItemsCount - 12) vm.loadMore() }
    }
    // Segurando uma seta do controle, a rolagem do Compose perde o passo: o
    // pedido de trazer o item para a tela é interrompido pelo foco seguinte e
    // o pôster em foco ficava fora da área visível, sem contorno na tela
    // (visto na caixa em 2026-12-15). Depois de o foco assentar, a grade rola
    // até ele, sem animação.
    var focusedId by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(focusedId) {
        val id = focusedId ?: return@LaunchedEffect
        repeat(2) { withFrameNanos { } }
        val index = state.items.indexOfFirst { it.id == id }
        val info = grid.layoutInfo
        val item = info.visibleItemsInfo.firstOrNull { it.index == index }
        val reveal = posterReveal(
            index = index,
            top = item?.offset?.y,
            height = item?.size?.height ?: 0,
            viewportStart = info.viewportStartOffset + info.beforeContentPadding,
            viewportEnd = info.viewportEndOffset - info.afterContentPadding,
        ) ?: return@LaunchedEffect
        grid.scrollToItem(reveal.first, reveal.second)
    }
    LazyVerticalGrid(
        GridCells.Adaptive(if (tv) 150.dp else 108.dp),
        state = grid,
        modifier = Modifier.weight(1f),
        contentPadding = PaddingValues(top = Space.dp12, bottom = Space.dp24),
        horizontalArrangement = Arrangement.spacedBy(if (tv) 18.dp else 12.dp),
        verticalArrangement = Arrangement.spacedBy(if (tv) 20.dp else 16.dp),
    ) {
        items(state.items, key = { it.id }) { item ->
            VodPoster(item, onOpen, focusFor(item).onFocusChanged { if (it.isFocused) focusedId = item.id })
        }
        if (state.loading && state.items.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) {
            LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = Space.dp8), color = SW.Violet)
        }
    }
}

@Composable
private fun VodPoster(item: VodTitle, onOpen: (VodTitle) -> Unit, modifier: Modifier = Modifier) {
    val shape = RoundedCornerShape(Radius.Poster.dp)
    val badge = when (item.source) {
        "own" -> "No catálogo"
        "none" -> "Sem fonte"
        else -> null
    }?.takeIf { item.addonRef() != null }
    val unavailable = badge != null && item.source == "none"
    val textInset = if (LocalFormFactor.current == FormFactor.TV) TV_CARD_TEXT_INSET else 0.dp
    Column(
        modifier
            .then(if (badge == null) Modifier else Modifier.semantics { stateDescription = badge })
            .focusHalo(Radius.Card)
            // Só o contorno, como no cartão da tela inicial: o véu do foco
            // deixava o título embaixo do pôster turvo na TV.
            .clickable(interactionSource = null, indication = null) { onOpen(item) }
            // Mais que isso embaixo e, com "Continue assistindo" na tela, o cartão passa
            // da área visível da TV: a grade não rola e o contorno do foco sai cortado.
            .padding(Space.dp4),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Box(
            Modifier.fillMaxWidth().aspectRatio(2f / 3f).background(SW.Elevated, shape),
            contentAlignment = Alignment.Center,
        ) {
            val poster = tmdbImage(item.meta?.poster_path.orEmpty(), "w342") ?: item.logo.takeIf { it.startsWith("http") }
            // A inicial fica sempre por baixo: capa que não carrega (URL morta)
            // deixava a caixa vazia, diferente do título que não tem capa.
            Text((item.displayTitle().firstOrNull { it.isLetterOrDigit() } ?: '?').uppercase(), modifier = Modifier.clearAndSetSemantics { }, color = SW.TextFaint, style = MaterialTheme.typography.displayMedium, fontWeight = FontWeight.Bold)
            if (poster != null) {
                AsyncImage(poster, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize().clip(shape))
            }
            if (unavailable) Box(Modifier.fillMaxSize().background(SW.Ink.copy(alpha = 0.55f), shape))
            if (badge != null) Text(
                badge,
                modifier = Modifier.align(Alignment.BottomStart).padding(6.dp)
                    .background(if (unavailable) SW.Ink else SW.Emerald, RoundedCornerShape(Radius.Badge.dp))
                    .padding(horizontal = 6.dp, vertical = 3.dp).clearAndSetSemantics { },
                color = if (unavailable) Color.White else SW.Ink,
                style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold,
            )
            if (item.season_count > 0) Box(
                Modifier.align(Alignment.BottomStart).padding(6.dp).background(SW.Ink.copy(alpha = 0.82f), RoundedCornerShape(Radius.Badge.dp)).padding(horizontal = 6.dp, vertical = 3.dp),
            ) { Text(if (item.season_count == 1) "1 temporada" else "${item.season_count} temporadas", color = SW.TextSecondary, style = MaterialTheme.typography.labelSmall) }
        }
        Text(item.displayTitle(), color = SW.TextPrimary, style = MaterialTheme.typography.titleSmall, minLines = 2, maxLines = titleLines(2), overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = textInset))
        item.subtitleLine().takeIf { it.isNotBlank() }?.let { Text(it, color = SW.TextMuted, style = MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = textInset)) }
    }
}

@Composable
private fun androidx.compose.foundation.layout.ColumnScope.EpisodeGrid(state: RemoteHubState, focusFor: (VodTitle) -> Modifier, grid: androidx.compose.foundation.lazy.grid.LazyGridState, onOpen: (VodTitle) -> Unit) {
    val tv = LocalFormFactor.current == FormFactor.TV
    LazyVerticalGrid(
        GridCells.Adaptive(if (tv) 300.dp else 260.dp),
        state = grid,
        modifier = Modifier.weight(1f),
        contentPadding = PaddingValues(top = Space.dp12, bottom = Space.dp24),
        horizontalArrangement = Arrangement.spacedBy(Space.dp12),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        items(state.items, key = { it.id }) { ep ->
            Row(
                focusFor(ep)
                    .fillMaxWidth()
                    .background(SW.Elevated, RoundedCornerShape(Radius.Poster.dp))
                    .focusHalo(Radius.Poster)
                    .clickable(interactionSource = null, indication = null) { onOpen(ep) }
                    .padding(horizontal = 14.dp, vertical = Space.dp12),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(Space.dp12),
            ) {
                val label = episodeLabel(ep, state.series?.displayTitle().orEmpty())
                if (ep.episode != null && label != "Episódio ${ep.episode}") {
                    Text("E%02d".format(ep.episode), color = SW.VioletSoft, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                }
                Text(label, color = SW.TextPrimary, style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = SW.TextMuted, modifier = Modifier.size(20.dp))
            }
        }
    }
}

/** Página do título: fundo, pôster, sinopse, fontes e "Assistir" já focado no controle. */
@Composable
internal fun VodDetail(
    item: VodTitle, onPlay: () -> Unit, onClose: () -> Unit,
    series: VodTitle?, addon: Boolean = false, busy: Boolean = false, notice: String? = null,
    onPlaySource: (String) -> Unit = {}, similar: List<VodTitle> = emptyList(), onOpen: (VodTitle) -> Unit = {},
) {
    // Streams de addon só existem depois do pedido: não há fontes a listar antes.
    val sources = remember(item) { if (addon) emptyList() else SourceChoice.sourceRows(item.toPlaybackGroup()) }
    val tv = LocalFormFactor.current == FormFactor.TV
    val playFocus = remember { FocusRequester() }
    val closeFocus = remember { FocusRequester() }
    // Título de addon não traz URL: os streams são pedidos ao servidor ao tocar.
    val playable = addon || (listOf(item.url) + item.sources.map { it.url }).any { it.startsWith("http://") || it.startsWith("https://") }
    // Botão desabilitado não aceita foco: sem URL tocável a ficha abria sem
    // nada focado e o controle ficava sem dono. O foco vai para "Voltar".
    FocusTrap(Modifier.fillMaxSize().background(SW.Ink).clickable(enabled = false) {}, initial = if (playable) playFocus else closeFocus) {
        val backdrop = tmdbImage(item.meta?.backdrop_path.orEmpty().ifBlank { series?.meta?.backdrop_path.orEmpty() }, "w780")
        if (backdrop != null) {
            // Tela parada: uma imagem e um véu custam pouco até na Mali-400. No
            // LOW o véu é sólido (sem degradê), como no resto do app.
            AsyncImage(backdrop, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
            Box(
                Modifier.fillMaxSize().then(
                    if (LocalDeviceProfile.current.richBackdrop) Modifier.background(Brush.horizontalGradient(0f to SW.Ink, 0.55f to SW.Ink.copy(alpha = 0.88f), 1f to SW.Ink.copy(alpha = 0.35f)))
                    else Modifier.background(SW.Ink.copy(alpha = 0.82f)),
                ),
            )
        }
        val poster = detailPoster(item, series)
        val heading: @Composable () -> Unit = {
            Column(verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
                Text(if (item.episode != null && series != null) series.displayTitle() else item.displayTitle(), color = SW.TextPrimary, style = if (tv) MaterialTheme.typography.headlineLarge else MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                titleFacts(item).takeIf { it.isNotBlank() }?.let { Text(it, color = SW.TextSecondary, style = MaterialTheme.typography.titleSmall) }
                item.episode?.let { Text(episodeHeading(item, series), color = SW.TextMuted, style = MaterialTheme.typography.labelLarge) }
            }
        }
        val actions: @Composable (Modifier) -> Unit = { mod ->
            Row(mod, horizontalArrangement = Arrangement.spacedBy(Space.dp12), verticalAlignment = Alignment.CenterVertically) {
                // Enquanto busca os streams o botão segue habilitado e só ignora
                // o clique: desabilitado, ele largava o foco.
                PlayButton(
                    if (busy) "Buscando streams…" else if (playable) "Assistir" else "Indisponível",
                    Modifier.weight(1f, fill = !tv).focusRequester(playFocus),
                    enabled = playable,
                ) { if (!busy) onPlay() }
                Box(
                    Modifier
                        .focusRequester(closeFocus)
                        .heightIn(min = 48.dp)
                        .background(SW.GlassFill, RoundedCornerShape(Radius.Card.dp))
                        .focusHalo(Radius.Card)
                        .clickable(interactionSource = null, indication = null, onClick = onClose)
                        .padding(horizontal = 22.dp, vertical = Space.dp12),
                    contentAlignment = Alignment.Center,
                ) { Text("Voltar", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge) }
            }
        }
        val overview: @Composable () -> Unit = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                notice?.let { Text(it, color = SW.Rose, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.widthIn(max = 640.dp)) }
                Text(
                    item.meta?.overview.orEmpty().ifBlank { series?.meta?.overview.orEmpty() }.ifBlank { "Sem sinopse." },
                    color = SW.TextSecondary, style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.widthIn(max = 640.dp),
                )
            }
        }
        // Fileiras de ponta a ponta: fora da margem do texto.
        val extras: @Composable () -> Unit = {
            if (sources.isNotEmpty()) SourceCards(sources, onPick = { onPlaySource(it.url) })
            if (similar.isNotEmpty()) Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                RailTitle("Mais como este")
                TvFocusMargin(18.dp) {
                    CardRow(tv, androidx.compose.foundation.lazy.rememberLazyListState()) {
                        items(similar, key = { it.id }) { VodPoster(it, onOpen, Modifier.width(if (tv) 150.dp else 116.dp)) }
                    }
                }
            }
        }
        val posterImage: @Composable (Modifier) -> Unit = { mod ->
            if (poster != null) AsyncImage(
                poster, contentDescription = null, contentScale = ContentScale.Crop,
                modifier = mod.aspectRatio(2f / 3f).background(SW.Elevated, RoundedCornerShape(Radius.Card.dp)),
            )
        }
        if (tv) {
            Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState()).safeAreaPadding().padding(vertical = Space.dp12),
                verticalArrangement = Arrangement.spacedBy(Space.dp20),
            ) {
                Row(Modifier.padding(horizontal = 18.dp), horizontalArrangement = Arrangement.spacedBy(Space.dp32)) {
                    posterImage(Modifier.width(220.dp))
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Space.dp12)) {
                        heading()
                        actions(Modifier.padding(vertical = 6.dp))
                        overview()
                    }
                }
                extras()
            }
        } else {
            // Celular: em coluna, com botões e sinopse na largura toda. Lado a
            // lado a sinopse ficava numa faixa estreita e sobrava meia tela.
            Column(
                Modifier.fillMaxSize().safeAreaPadding().verticalScroll(rememberScrollState()).padding(vertical = Space.dp12),
                verticalArrangement = Arrangement.spacedBy(Space.dp20),
            ) {
                Column(Modifier.padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(Space.dp16)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(Space.dp16), verticalAlignment = Alignment.Bottom) {
                        posterImage(Modifier.width(128.dp))
                        Box(Modifier.weight(1f)) { heading() }
                    }
                    actions(Modifier.fillMaxWidth())
                    overview()
                }
                extras()
                Spacer(Modifier.height(12.dp))
            }
        }
    }
}
