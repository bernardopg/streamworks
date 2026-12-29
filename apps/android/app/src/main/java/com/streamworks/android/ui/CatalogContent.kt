package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import android.app.Activity
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.BugReport
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.media3.exoplayer.ExoPlayer
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.CategoryPages
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.data.CATALOG_SCOPE_ALL
import com.streamworks.android.data.SearchScopeAction
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.player.PipState
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.PlayerState
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController

// ---- Home content (LazyColumn scope) -------------------------------------

internal fun LazyListScope.homeContent(
    vm: CatalogViewModel,
    snap: CatalogSnapshot,
    selectedCategory: String?,
    selectedSection: String?,
    homeFocus: HomeFocus?,
    favorites: List<Channel>,
    /** "Continue assistindo": um card por canal, montado no ViewModel (ATV-16). */
    recents: LibraryCards,
    /** Favoritos como cards: o canal atual quando o índice do servidor respondeu (CAT-02). */
    favoriteCards: LibraryCards,
    /** Categoria aberta pelo índice do servidor, em páginas (CAT-02); nulo no caminho de sempre. */
    categoryPages: CategoryPages?,
    syncing: Boolean,
    columns: Int,
    phoneHome: PhoneHome?,
    savedProgress: Map<String, Float>,
    onCategory: (String) -> Unit,
    tv: Boolean = false,
    liveRows: List<com.streamworks.android.data.LiveRow> = emptyList(),
    onLive: () -> Unit,
    /** Alcança o chip da categoria aberta, para o voltar da TV devolver o foco a ele. */
    openChip: FocusRequester? = null,
    covered: Boolean = false,
) {
    if (phoneHome != null) {
        if (phoneHome.hero.isNotEmpty()) item(key = "hero") {
            HeroCarousel(
                phoneHome.hero, vm::isFavorite, vm::play, vm::toggleCardFavorite,
                programmes = phoneHome.guide,
                cardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
            )
        }
        for (row in phoneHome.rows) {
            val library = when (row.library) {
                HomeFocus.RECENTS -> recents
                HomeFocus.FAVORITES -> favoriteCards
                else -> null
            }
            item(key = "home-${row.library}-${row.live}-${row.category}") {
                CategoryRail(
                    title = row.title, groups = row.groups,
                    isFavorite = vm::isFavorite, isCardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
                    onClick = vm::openDetails, onToggleFavorite = vm::toggleCardFavorite,
                    itemKey = { library?.itemKey(it) ?: it.key },
                    programmes = phoneHome.guide,
                    savedProgress = if (row.library == HomeFocus.RECENTS) savedProgress else emptyMap(),
                    categoryTitle = row.title.takeIf { row.category != null && !row.live },
                    onSeeAll = row.category?.let { slug -> { onCategory(slug) } },
                )
            }
        }
        if (snap.channelCount == 0) {
            if (syncing) items(3, key = { "shimmer-$it" }) { ShimmerRail("") }
            else item(key = "empty-catalog") {
                StateMessage("Nenhum canal disponível.", "Atualizar catálogo", vm::sync, requestFocus = false)
            }
        }
        return
    }
    val hero = vm.heroItems(snap)
    val live = homeFocus == HomeFocus.LIVE
    // Os chips abrem a tela: quando o guia chega, as fileiras entram abaixo
    // deles e nem o foco nem a rolagem mudam de lugar.
    if (live || selectedCategory != null) item(key = "chips") {
        val indexed by vm.indexCategories.collectAsStateWithLifecycle()
        CategoryChips(snap, indexed, categoryPages, selectedCategory, tv, covered, openChip, onLive, vm::selectCategory)
    }

    val libraryOnly = homeFocus == HomeFocus.FAVORITES || homeFocus == HomeFocus.RECENTS
    if (tv && libraryOnly) {
        val title: String
        val library: LibraryCards
        val accent: Color
        val emptyMessage: String
        if (homeFocus == HomeFocus.FAVORITES) {
            title = "Favoritos"
            library = favoriteCards
            accent = SW.Rose
            emptyMessage = "Nenhum favorito salvo."
        } else {
            title = "Assistidos recentemente"
            library = recents
            accent = SW.Emerald
            emptyMessage = "Nenhum canal reproduzido ainda."
        }
        item(key = "focus-$homeFocus") {
            if (library.cards.isEmpty()) {
                Column(Modifier.padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(Space.dp12)) {
                    Text(emptyMessage, color = SW.TextSecondary)
                    CategoryChip("Ao vivo", 0, true, onClick = onLive)
                }
            } else {
                CategoryRail(
                    loadGuide = if (LocalFormFactor.current == FormFactor.TV) vm::railGuide else null,
                    title = title,
                    groups = library.cards,
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    onToggleFavorite = vm::toggleCardFavorite,
                    accent = accent,
                    isCardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
                    itemKey = library::itemKey,
                )
            }
        }
        return
    }

    if (selectedCategory == null && !live) {
        if (libraryOnly) item(key = "library") {
            Text("Minha lista", Modifier.padding(horizontal = 18.dp), color = SW.TextPrimary, style = MaterialTheme.typography.headlineSmall)
        }
        if (favoriteCards.cards.isNotEmpty()) {
            item(key = "favs") {
                CategoryRail(
                    loadGuide = if (LocalFormFactor.current == FormFactor.TV) vm::railGuide else null,
                    title = "Favoritos",
                    groups = favoriteCards.cards,
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    // O coração tira os favoritos que o card junta (um por fonte guardada).
                    onToggleFavorite = vm::toggleCardFavorite,
                    accent = SW.Rose,
                    isCardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
                    itemKey = favoriteCards::itemKey,
                )
            }
        }
        if (recents.cards.isNotEmpty()) {
            item(key = "recent") {
                CategoryRail(
                    loadGuide = if (LocalFormFactor.current == FormFactor.TV) vm::railGuide else null,
                    title = "Assistidos recentemente",
                    groups = recents.cards,
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    onToggleFavorite = vm::toggleCardFavorite,
                    accent = SW.Emerald,
                    isCardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
                    itemKey = recents::itemKey,
                )
            }
        }
        if (libraryOnly && (favoriteCards.cards.isNotEmpty() || recents.cards.isNotEmpty())) return
        item(key = "explore") {
            Column(Modifier.padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(Space.dp12)) {
                if (favoriteCards.cards.isEmpty() && recents.cards.isEmpty()) {
                    Text("Seus favoritos e canais recentes aparecerão aqui.", color = SW.TextSecondary)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(Space.dp12)) {
                    CategoryChip("Ao vivo", 0, true, onClick = onLive)
                    CategoryChip("Cinema", 0, false) { vm.openRemote("cinema") }
                }
            }
        }
        return
    }

    // Com guia, os chips ainda dão acesso à categoria inteira e à paginação do índice.
    if (liveRows.isNotEmpty() && live) {
        for (row in liveRows) {
            item(key = "now-${row.key}") {
                CategoryRail(
                    title = row.title, groups = row.groups,
                    programmes = row.guide, guideTime = row.now,
                    isFavorite = vm::isFavorite,
                    onClick = vm::openDetails,
                    onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                )
            }
        }
        return
    }
    if (tv && live && hero.isNotEmpty()) {
        item(key = "hero-tv") {
            HeroTv(
                requestInitialFocus = remember { mutableStateOf(false) },
                items = hero,
                isFavorite = vm::isFavorite,
                onPlay = vm::play,
                onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                modifier = Modifier.padding(horizontal = 18.dp),
            )
        }
    }
    // Skeleton enquanto sincroniza sem dados ainda nas categorias.
    if (syncing && snap.channelCount == 0) {
        items(3, key = { "shimmer-$it" }) { ShimmerRail("") }
        return
    }

    if (snap.channelCount == 0 && !syncing && selectedCategory == null) {
        item(key = "empty-catalog") {
            StateMessage("Nenhum canal disponível.", if (tv) "Atualizar catálogo" else null, vm::sync, requestFocus = false)
        }
        return
    }
    val cats = if (selectedCategory == null) snap.categories
    else snap.categories.filter { it.slug == selectedCategory }
    val homeRails = if (selectedCategory == null) vm.homeRails(snap) else snap.groupsByCategory
    for (cat in cats) {
        val groups = homeRails[cat.slug].orEmpty()
        // Na tela inicial, a fileira que ficou vazia sem os destaques some.
        if (selectedCategory == null && groups.isEmpty()) continue
        // CAT-02: com a categoria vindo do índice em páginas, uma grade só,
        // na ordem do servidor. As seções dependem da categoria inteira em
        // memória; voltam como filtros do servidor.
        val view = if (selectedCategory != null) categoryView(cat.slug, groups, categoryPages) else null
        if (view != null && view.paged) {
            if (categoryPages != null) {
                item(key = "filters-${cat.slug}") {
                    CategoryFilterBar(categoryPages, vm::filterCategory, vm::retryCategory)
                }
            }
            pagedCategory(vm, cat, view, columns, favorites, favoriteCards)
            continue
        }
        if (groups.isEmpty() && selectedCategory != null) {
            item(key = "empty-category") {
                StateMessage("Nenhum canal nesta categoria.", "Ver todos", onLive, requestFocus = false)
            }
            continue
        }
        val allSections = if (selectedCategory != null) vm.sectionsFor(cat.slug, groups) else listOf(cat.title to groups)

        if (selectedCategory != null && allSections.size > 1) {
            item(key = "sectionchips-${cat.slug}") {
                SectionChipRow(
                    sections = allSections,
                    selected = selectedSection,
                    onSelect = vm::selectSection,
                )
            }
        }

        val sections = if (selectedSection != null) allSections.filter { it.first == selectedSection } else allSections
        for (section in sections) {
            val title = section.first.ifBlank { cat.title }
            val sectionGroups = section.second
            val sectionKey = "cat-${cat.slug}-${section.first}"
            if (columns > 1 && selectedCategory != null) {
                posterGrid(
                    keyPrefix = sectionKey,
                    title = title,
                    groups = sectionGroups,
                    columns = columns,
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                )
            } else {
                item(key = sectionKey) {
                    CategoryRail(
                        loadGuide = if (tv && !live) vm::railGuide else null,
                        title = title,
                        groups = sectionGroups,
                        isFavorite = { vm.isFavorite(it) },
                        onClick = vm::openDetails,
                        onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                    )
                }
            }
        }
    }
}

/** Categoria paginada: uma grade (ou uma fileira, no celular) com os cards carregados até agora. */
private fun LazyListScope.pagedCategory(
    vm: CatalogViewModel,
    cat: com.streamworks.android.catalog.Category,
    view: CategoryView,
    columns: Int,
    favorites: List<Channel>,
    favoriteCards: LibraryCards,
) {
    val sectionKey = "cat-${cat.slug}-paged"
    if (columns > 1) {
        posterGrid(
            keyPrefix = sectionKey,
            title = cat.title,
            groups = view.cards,
            columns = columns,
            isFavorite = { vm.isFavorite(it) },
            onClick = vm::openDetails,
            onToggleFavorite = vm::toggleCardFavorite,
            isCardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
            onCardShown = vm::onCategoryCardShown,
            loadingMore = view.loadingMore,
        )
    } else {
        item(key = sectionKey) {
            CategoryRail(
                loadGuide = if (LocalFormFactor.current == FormFactor.TV) vm::railGuide else null,
                title = cat.title,
                groups = view.cards,
                isFavorite = { vm.isFavorite(it) },
                onClick = vm::openDetails,
                onToggleFavorite = vm::toggleCardFavorite,
                isCardFavorite = { isCardFavorite(it, favorites, favoriteCards) },
                onCardShown = vm::onCategoryCardShown,
                loadingMore = view.loadingMore,
            )
        }
    }
    view.notice?.let { notice ->
        item(key = "$sectionKey-notice") {
            Text(
                notice,
                color = SW.TextMuted,
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(horizontal = 18.dp, vertical = Space.dp8),
            )
        }
    }
}

@Composable
private fun SuggestionChip(label: String, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    Text(
        label,
        color = SW.TextSecondary,
        style = MaterialTheme.typography.labelLarge,
        modifier = Modifier
            .clip(RoundedCornerShape(Radius.Poster.dp))
            .glassSurface(Radius.Poster)
            .focusHalo(Radius.Poster)
            .clickable { haptic(); onClick() }
            .phoneTextTarget()
            .padding(horizontal = 14.dp, vertical = 9.dp),
    )
}

@Composable
private fun SectionChipRow(
    sections: List<Pair<String, List<ChannelGroup>>>,
    selected: String?,
    onSelect: (String?) -> Unit,
) {
    LazyRow(
        contentPadding = PaddingValues(horizontal = 18.dp),
        horizontalArrangement = Arrangement.spacedBy(9.dp),
    ) {
        item(key = "section-all") {
            CategoryChip("Tudo", sections.sumOf { it.second.size }, selected == null) { onSelect(null) }
        }
        items(sections, key = { "section-" + it.first }) { s ->
            CategoryChip(s.first, s.second.size, selected == s.first) { onSelect(s.first) }
        }
    }
}

// ---- Search content (LazyColumn scope) -----------------------------------

internal fun LazyListScope.searchContent(
    vm: CatalogViewModel,
    query: String,
    qualityFilter: String?,
    searchHistory: List<String>,
    search: SearchResults,
    categories: List<Category>,
    cinema: CinemaMatches?,
    tv: Boolean = false,
    /** ATV-14: o que a busca mostra sobre o escopo do catálogo na tela. */
    scopeAction: SearchScopeAction = SearchScopeAction.HIDDEN,
    scopeFocus: SearchScopeFocus? = null,
    tvSearch: SearchScreenFocus? = null,
) {
    fun choose(term: String) {
        vm.setQuery(term)
        tvSearch?.confirm(term)
    }
    // Na TV a busca digita pelo teclado do app: o do sistema pode não ter D-pad.
    if (tv) item(key = "search-tv-keyboard") {
        // A barra de busca cobre os primeiros dp da lista; sem a folga ela corta a 1ª fileira.
        TvKeyboard(
            query,
            { tvSearch?.cancel(); vm.setQuery(it) },
            Modifier
                .fillMaxWidth()
                .padding(start = 18.dp, end = 18.dp, top = 14.dp)
                // Pedir foco aqui leva à primeira tecla do teclado.
                .then(if (scopeFocus != null) Modifier.focusRequester(scopeFocus.keyboard) else Modifier),
            requestInitialFocus = remember { tvSearch?.initial ?: true },
            onSubmit = tvSearch?.let { focus -> { vm.submitSearch(); focus.confirm(query) } },
        )
        androidx.compose.runtime.SideEffect { tvSearch?.initial = false }
    }
    if (query.isBlank()) {
        if (searchHistory.isNotEmpty()) {
            item(key = "search-recent-head") {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = Space.dp4),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Buscas recentes", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
                    Text(
                        "Limpar",
                        color = SW.VioletSoft,
                        style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.tvFocusHalo(Radius.Small).clickable { vm.clearSearchHistory() }.phoneTextTarget().padding(6.dp),
                    )
                }
            }
            item(key = "search-recent-chips") {
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 18.dp),
                    horizontalArrangement = Arrangement.spacedBy(9.dp),
                ) {
                    items(searchHistory, key = { "rec-$it" }) { term ->
                        SuggestionChip(term) { choose(term) }
                    }
                }
            }
        }
        item(key = "search-hint") {
            Column(
                Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 18.dp, vertical = 18.dp)
                    .clip(RoundedCornerShape(22.dp))
                    .glassSurface(22, strong = true)
                    .padding(22.dp),
                verticalArrangement = Arrangement.spacedBy(Space.dp12),
            ) {
                SearchSuggestions(categories) { vm.setQualityFilter(null); choose(it) }
            }
        }
        return
    }
    item(key = "search-filters") {
        LazyRow(
            contentPadding = PaddingValues(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            item(key = "qf-all") { CategoryChip("Tudo", 0, qualityFilter == null) { vm.setQualityFilter(null) } }
            items(listOf("4K", "FHD", "HD", "SD"), key = { "qf-$it" }) { q ->
                CategoryChip(q, 0, qualityFilter == q) { vm.setQualityFilter(if (qualityFilter == q) null else q) }
            }
        }
    }
    // Enquanto o resultado ainda é de um termo anterior, mostra o esqueleto: dizer
    // "nada encontrado" antes de a busca rodar piscaria a cada tecla.
    if (!search.matches(query, qualityFilter)) {
        items(3, key = { "search-shimmer-$it" }) { ShimmerRail("") }
        return
    }
    val results = search.groups
    val current = cinema?.takeIf { it.query == query }
    if (cinema != null && current == null) {
        item(key = "cinema-pending") { Text("Buscando no Cinema…", Modifier.padding(18.dp), color = SW.TextSecondary) }
    }
    if (current?.failed == true) {
        item(key = "cinema-retry") {
            StateMessage("Parte do Cinema está indisponível.", "Tentar novamente", vm::retryCinemaSearch, requestFocus = false)
        }
    }
    cinemaRow("Filmes", current?.movies.orEmpty(), tvSearch?.cinema) { vm.submitSearch(); vm.play(it.toPlaybackGroup()) }
    cinemaRow("Séries", current?.series.orEmpty(), tvSearch?.cinema?.takeIf { current?.movies.isNullOrEmpty() }) { vm.submitSearch(); vm.openSearchSeries(it) }
    if (results.isEmpty()) {
        if (cinema == null || (current != null && !current.failed && current.movies.isEmpty() && current.series.isEmpty())) {
            item(key = "search-empty") {
                // A mensagem precisa caber junto com o teclado em uma TV de 540 dp.
                if (tv) Text(
                    "Nenhum resultado",
                    modifier = Modifier.padding(horizontal = 18.dp),
                    color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium,
                ) else EmptyState(
                    icon = Icons.Filled.Search,
                    title = "Nenhum resultado",
                    subtitle = "Tente só uma palavra do título ou escolha uma categoria.",
                )
                Column(Modifier.padding(horizontal = 18.dp)) {
                    SearchSuggestions(categories) { vm.setQualityFilter(null); choose(it) }
                    SuggestionChip("Limpar busca") { vm.setQualityFilter(null); vm.setQuery("") }
                }
            }
        }
        searchAllCountriesItem(vm, scopeAction, scopeFocus)
        return
    }
    item(key = "search-count") {
        Text(
            "Canais · ${results.size}",
            color = SW.TextMuted,
            modifier = Modifier.semantics { heading() }.padding(horizontal = 18.dp, vertical = 2.dp),
            style = MaterialTheme.typography.labelMedium,
        )
    }
    // Logo abaixo da contagem: com centenas de resultados, no fim da lista
    // ninguém chegaria nela pelo controle.
    searchAllCountriesItem(vm, scopeAction, scopeFocus)
    val firstKey = results.first().key
    items(results, key = { "sr-" + it.key }) { g ->
        // O primeiro resultado recebe o foco quando a ação acima some.
        val rowModifier = if (scopeFocus != null && g.key == firstKey) {
            Modifier.focusRequester(scopeFocus.firstResult)
        } else {
            Modifier
        }
        Box(rowModifier) {
            SearchResultRow(
                group = g,
                isFavorite = vm.isFavorite(g.primary.id),
                onClick = { vm.submitSearch(); vm.openDetails(g) },
                onToggleFavorite = { vm.toggleFavorite(g.primary.toChannel()) },
            )
        }
    }
}

/** ATV-14: com um recorte por país em uso, a busca oferece o catálogo inteiro. */
private fun LazyListScope.searchAllCountriesItem(
    vm: CatalogViewModel,
    scopeAction: SearchScopeAction,
    scopeFocus: SearchScopeFocus?,
) {
    if (scopeAction == SearchScopeAction.HIDDEN) return
    item(key = "search-all-countries") {
        SearchAllCountriesAction(
            updating = scopeAction == SearchScopeAction.UPDATING,
            onClick = {
                scopeFocus?.takeFocus = true
                vm.setCatalogScope(CATALOG_SCOPE_ALL)
            },
        )
    }
}

/**
 * Contagem do chip "Todos": a mesma do cabeçalho. Somar as categorias contava
 * várias vezes o canal que está em mais de uma (Destaque, Esportes, país...):
 * na caixa, em 2026-12-05, o chip dizia 83066 com 46006 canais publicados.
 */
internal fun allChannelsCount(snap: CatalogSnapshot): Int =
    if (snap.channelCount > 0) snap.channelCount else snap.categories.sumOf { it.count }

/** Categoria cujos canais abrem a tela inicial (herói e primeira fileira). */
internal const val FEATURED_SLUG = "destaque"

/**
 * Fileiras da tela inicial sem repetir os destaques. "Em Destaque" é montada
 * com o topo de cada categoria, então Esportes, Notícias e Filmes começavam
 * pelos mesmos canais da fileira de cima. A categoria aberta pelo chip
 * continua completa; só a tela inicial tira as repetições.
 */
internal fun withoutFeaturedRepeats(groupsByCategory: Map<String, List<ChannelGroup>>): Map<String, List<ChannelGroup>> {
    val featured = groupsByCategory[FEATURED_SLUG].orEmpty().mapTo(HashSet()) { it.key }
    if (featured.isEmpty()) return groupsByCategory
    return groupsByCategory.mapValues { (slug, groups) ->
        if (slug == FEATURED_SLUG) groups else groups.filter { it.key !in featured }
    }
}


@Composable
internal fun SearchSuggestions(categories: List<Category>, choose: (String) -> Unit) {
    val terms = remember(categories) {
        categories.filter { it.count > 0 && it.title.isNotBlank() }.map { it.title }.distinct()
    }
    if (terms.isEmpty()) return
    Text("Sugestões por categoria", Modifier.semantics { heading() }, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
    LazyRow(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
        items(terms, key = { it }) { term -> SuggestionChip(term) { choose(term) } }
    }
}

internal fun LazyListScope.cinemaRow(
    label: String,
    titles: List<com.streamworks.android.data.VodTitle>,
    first: androidx.compose.ui.focus.FocusRequester? = null,
    open: (com.streamworks.android.data.VodTitle) -> Unit,
) {
    if (titles.isEmpty()) return
    item(key = "cinema-$label") {
        Column(Modifier.padding(horizontal = 18.dp)) {
            Text(label, Modifier.semantics { heading() }, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
            LazyRow(
                modifier = if (first == null) Modifier else Modifier.focusRequester(first),
                horizontalArrangement = Arrangement.spacedBy(9.dp),
            ) {
                items(titles, key = { it.id }) { title ->
                    SuggestionChip(listOfNotNull(title.displayTitle(), title.year).joinToString(" · ")) { open(title) }
                }
            }
        }
    }
}

@Composable
internal fun CategoryChips(
    snap: CatalogSnapshot, indexed: List<Category>, categoryPages: CategoryPages?, selectedCategory: String?,
    tv: Boolean, covered: Boolean, openChip: FocusRequester?, onLive: () -> Unit, select: (String) -> Unit,
) {
    val live = selectedCategory == null
    // O estado salvo da fileira pode apontar para outra categoria ao voltar.
    val totals = remember(indexed) { indexed.associate { it.slug to it.count } }
    val active = snap.categories.indexOfFirst { it.slug == selectedCategory } + 1
    val chips = androidx.compose.foundation.lazy.rememberLazyListState(active)
    // Ao fechar a categoria na TV, o foco fica no chip que a abriu.
    LaunchedEffect(active, covered) {
        if (!covered && (active > 0 || !tv)) chips.scrollToItem(active)
    }
    LazyRow(
        state = chips,
        contentPadding = PaddingValues(horizontal = 18.dp),
        horizontalArrangement = Arrangement.spacedBy(9.dp),
    ) {
        item(key = "chip-all") {
            CategoryChip("Todos", if (tv) allChannelsCount(snap) else 0, live) {
                onLive()
            }
        }
        items(snap.categories, key = { "chip-" + it.slug }) { cat ->
            val count = categoryPages?.takeIf { it.slug == cat.slug && it.loaded }?.total
                ?: totals[cat.slug] ?: cat.count
            val open = selectedCategory == cat.slug
            CategoryChip(
                cat.title, if (tv) count else 0, open,
                if (open && openChip != null) Modifier.focusRequester(openChip) else Modifier,
            ) {
                select(cat.slug)
            }
        }
    }
}
