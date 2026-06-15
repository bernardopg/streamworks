package com.streamworks.android.ui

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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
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
import com.streamworks.android.catalog.CatalogSnapshot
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

@Composable
fun StreamworksRoot(vm: CatalogViewModel, isInPip: Boolean = false) {
    val snapshot by vm.snapshot.collectAsStateWithLifecycle()
    val progress by vm.progress.collectAsStateWithLifecycle()
    val nowPlaying by vm.nowPlaying.collectAsStateWithLifecycle()
    val details by vm.details.collectAsStateWithLifecycle()
    val playback = rememberPlaybackController()

    DisposableEffect(nowPlaying) {
        PipState.eligible = nowPlaying != null
        onDispose { PipState.eligible = false }
    }

    if (isInPip && nowPlaying != null) {
        val req = nowPlaying!!
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            StreamPlayer(
                controller = playback,
                url = req.variant.url,
                title = req.group.display_name,
                subtitle = req.group.group.ifBlank { req.group.brand },
                onState = {},
                onError = {},
                showController = false,
                modifier = Modifier.fillMaxSize(),
            )
        }
        return
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(SW.appBackground),
    ) {
        val snap = snapshot
        when (snap) {
            null -> SyncScreen(progress, onRetry = vm::sync)
            else -> CatalogScreen(vm, snap)
        }

        details?.let { g ->
            ChannelDetailSheet(
                group = g,
                isFavorite = vm.isFavorite(g.primary.id),
                onPlay = { vm.playFromDetails(g) },
                onPlayVariant = { url -> vm.closeDetails(); vm.playVariant(g, url) },
                onToggleFavorite = { vm.toggleFavorite(g.primary.toChannel()) },
                onClose = vm::closeDetails,
            )
        }

        nowPlaying?.let { req ->
            PlayerOverlay(
                controller = playback,
                group = req.group,
                currentUrl = req.variant.url,
                onPickVariant = { url -> vm.playVariant(req.group, url) },
                onReportBadSource = vm::reportBadSource,
                onClose = vm::closePlayer,
            )
        }
    }
}

// ---- Sync / boot screen --------------------------------------------------

@Composable
private fun SyncScreen(progress: SyncProgress, onRetry: () -> Unit) {
    Column(
        Modifier.fillMaxSize().systemBarsPadding().padding(32.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // Wordmark com glow neon.
        Box(
            Modifier
                .size(72.dp)
                .clip(RoundedCornerShape(20.dp))
                .neonGlow(SW.Violet, 20, 0.55f)
                .background(Brush.linearGradient(listOf(SW.Violet, SW.VioletDeep)), RoundedCornerShape(20.dp)),
            contentAlignment = Alignment.Center,
        ) {
            Text("S", color = Color.White, style = MaterialTheme.typography.displayMedium)
        }
        Spacer(Modifier.height(20.dp))
        Text("StreamWorks", color = SW.TextPrimary, style = MaterialTheme.typography.headlineLarge)
        Text(
            "Montando catálogo no dispositivo",
            color = SW.VioletSoft,
            style = MaterialTheme.typography.bodyMedium,
        )
        Spacer(Modifier.height(28.dp))

        if (progress.phase == SyncPhase.ERROR) {
            Box(
                Modifier
                    .clip(RoundedCornerShape(14.dp))
                    .background(SW.Rose.copy(alpha = 0.10f), RoundedCornerShape(14.dp))
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                Text(
                    progress.error ?: "Falha ao sincronizar",
                    color = SW.Rose,
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
            Spacer(Modifier.height(16.dp))
            Row(
                Modifier
                    .clip(RoundedCornerShape(13.dp))
                    .neonGlow(SW.Violet, 13, 0.4f)
                    .background(SW.Violet, RoundedCornerShape(13.dp))
                    .clickable(onClick = onRetry)
                    .padding(horizontal = 22.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(Icons.Filled.Refresh, contentDescription = null, tint = Color.White, modifier = Modifier.size(18.dp))
                Text("Tentar de novo", color = Color.White, style = MaterialTheme.typography.labelLarge)
            }
        } else {
            ProgressBar(progress)
        }
    }
}

@Composable
private fun ProgressBar(progress: SyncProgress) {
    if (progress.total > 0) {
        Box(
            Modifier
                .fillMaxWidth()
                .height(8.dp)
                .clip(RoundedCornerShape(5.dp))
                .background(SW.GlassFill),
        ) {
            Box(
                Modifier
                    .fillMaxWidth(progress.fraction.coerceIn(0f, 1f))
                    .height(8.dp)
                    .clip(RoundedCornerShape(5.dp))
                    .background(Brush.horizontalGradient(listOf(SW.Violet, SW.Emerald))),
            )
        }
        Spacer(Modifier.height(12.dp))
        val phaseLabel = if (progress.phase == SyncPhase.BUILDING) "Agrupando canais" else "Baixando fontes"
        Text(
            "$phaseLabel · ${progress.done}/${progress.total}",
            color = SW.TextSecondary,
            style = MaterialTheme.typography.labelLarge,
        )
        Text(
            "ok ${progress.ok}  ·  falhas ${progress.failed}",
            color = SW.TextMuted,
            style = MaterialTheme.typography.labelMedium,
        )
    } else {
        CircularProgressIndicator(color = SW.VioletSoft, strokeWidth = 3.dp, modifier = Modifier.size(34.dp))
        Spacer(Modifier.height(14.dp))
        Text("Preparando…", color = SW.TextMuted, style = MaterialTheme.typography.labelLarge)
    }
}

// ---- Catalog (home) ------------------------------------------------------

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CatalogScreen(vm: CatalogViewModel, snap: CatalogSnapshot) {
    val selectedCategory by vm.selectedCategory.collectAsStateWithLifecycle()
    val selectedSection by vm.selectedSection.collectAsStateWithLifecycle()
    val query by vm.query.collectAsStateWithLifecycle()
    val qualityFilter by vm.qualityFilter.collectAsStateWithLifecycle()
    val searchHistory by vm.searchHistory.collectAsStateWithLifecycle()
    val searchOpen by vm.searchOpen.collectAsStateWithLifecycle()
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val history by vm.history.collectAsStateWithLifecycle()
    val progress by vm.progress.collectAsStateWithLifecycle()

    val syncing = progress.phase == SyncPhase.FETCHING || progress.phase == SyncPhase.BUILDING
    val columns = LocalDeviceProfile.current.posterColumns

    Box(Modifier.fillMaxSize()) {
        PullToRefreshBox(
            isRefreshing = syncing,
            onRefresh = vm::sync,
            modifier = Modifier.fillMaxSize(),
        ) {
        LazyColumn(
            Modifier.fillMaxSize().systemBarsPadding(),
            contentPadding = PaddingValues(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(22.dp),
        ) {
            // Top bar.
            item {
                TopBar(
                    title = "StreamWorks",
                    subtitle = "${snap.channelCount} canais · ${snap.sourceCount} fontes" + relativeAge(snap.builtAt),
                    syncing = syncing,
                    onSearch = vm::openSearch,
                    onSync = vm::sync,
                )
            }

            if (!searchOpen) {
                homeContent(vm, snap, selectedCategory, selectedSection, favorites, history, syncing, columns)
            } else {
                searchContent(vm, snap, query, qualityFilter, searchHistory)
            }
        }
        }

        // Overlay de busca (cobre o topo quando aberto).
        AnimatedVisibility(
            visible = searchOpen,
            enter = fadeIn() + slideInVertically { -it / 4 },
            exit = fadeOut() + slideOutVertically { -it / 4 },
        ) {
            SearchBar(
                query = query,
                onQueryChange = vm::setQuery,
                onSubmit = vm::submitSearch,
                onClose = vm::closeSearch,
            )
        }
    }
}

// ---- Home content (LazyColumn scope) -------------------------------------

private fun LazyListScope.homeContent(
    vm: CatalogViewModel,
    snap: CatalogSnapshot,
    selectedCategory: String?,
    selectedSection: String?,
    favorites: List<Channel>,
    history: List<Channel>,
    syncing: Boolean,
    columns: Int,
) {
    // Hero cinematográfico.
    val hero = vm.heroItems(snap)
    if (hero.isNotEmpty() && selectedCategory == null) {
        item(key = "hero") {
            HeroCarousel(
                items = hero,
                isFavorite = { vm.isFavorite(it) },
                onPlay = vm::play,
                onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
            )
        }
    }

    // Chips de categoria.
    item(key = "chips") {
        LazyRow(
            contentPadding = PaddingValues(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            item(key = "chip-all") {
                CategoryChip("Todos", snap.categories.sumOf { it.count }, selectedCategory == null) {
                    vm.selectCategory(null)
                }
            }
            items(snap.categories, key = { "chip-" + it.slug }) { cat ->
                CategoryChip(cat.title, cat.count, selectedCategory == cat.slug) {
                    vm.selectCategory(cat.slug)
                }
            }
        }
    }

    // Skeleton enquanto sincroniza sem dados ainda nas categorias.
    if (syncing && snap.channelCount == 0) {
        items(3, key = { "shimmer-$it" }) { ShimmerRail("") }
        return
    }

    // Favoritos / Recentes (só sem filtro de categoria).
    if (selectedCategory == null) {
        if (favorites.isNotEmpty()) {
            item(key = "favs") {
                CategoryRail(
                    title = "Favoritos",
                    groups = favorites.map { it.asGroup() },
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                    accent = SW.Rose,
                )
            }
        }
        if (history.isNotEmpty()) {
            item(key = "recent") {
                CategoryRail(
                    title = "Continue assistindo",
                    groups = history.map { it.asGroup() },
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                    accent = SW.Emerald,
                )
            }
        }
    }

    val cats = if (selectedCategory == null) snap.categories
    else snap.categories.filter { it.slug == selectedCategory }
    for (cat in cats) {
        val groups = snap.groupsByCategory[cat.slug].orEmpty()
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
        items(sections, key = { "cat-${cat.slug}-${it.first}" }) { section ->
            val title = section.first.ifBlank { cat.title }
            val sectionGroups = section.second
            if (columns > 1 && selectedCategory != null) {
                PosterGrid(
                    title = title,
                    groups = sectionGroups,
                    columns = columns,
                    isFavorite = { vm.isFavorite(it) },
                    onClick = vm::openDetails,
                    onToggleFavorite = { vm.toggleFavorite(it.primary.toChannel()) },
                )
            } else {
                CategoryRail(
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

@Composable
private fun SuggestionChip(label: String, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    Text(
        label,
        color = SW.TextSecondary,
        style = MaterialTheme.typography.labelLarge,
        modifier = Modifier
            .clip(RoundedCornerShape(12.dp))
            .glassSurface(12)
            .clickable { haptic(); onClick() }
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

private fun LazyListScope.searchContent(
    vm: CatalogViewModel,
    snap: CatalogSnapshot,
    query: String,
    qualityFilter: String?,
    searchHistory: List<String>,
) {
    if (query.isBlank()) {
        if (searchHistory.isNotEmpty()) {
            item(key = "search-recent-head") {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 4.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Buscas recentes", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
                    Text(
                        "Limpar",
                        color = SW.VioletSoft,
                        style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.clickable { vm.clearSearchHistory() }.padding(6.dp),
                    )
                }
            }
            item(key = "search-recent-chips") {
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 18.dp),
                    horizontalArrangement = Arrangement.spacedBy(9.dp),
                ) {
                    items(searchHistory, key = { "rec-$it" }) { term ->
                        SuggestionChip(term) { vm.setQuery(term) }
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
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text("Sugestões", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
                listOf("ESPN", "SporTV", "Premiere", "UFC", "Combate", "GloboNews", "Telecine").let { sugg ->
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
                        items(sugg, key = { "sg-$it" }) { s -> SuggestionChip(s) { vm.setQuery(s) } }
                    }
                }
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
    val results = vm.searchGroups(snap, query)
    if (results.isEmpty()) {
        item(key = "search-empty") {
            EmptyState(
                icon = Icons.Filled.Search,
                title = "Nenhum canal encontrado",
                subtitle = "Tente outro nome, marca, fonte ou categoria.",
            )
        }
        return
    }
    item(key = "search-count") {
        Text(
            "${results.size} ${if (results.size == 1) "resultado" else "resultados"}",
            color = SW.TextMuted,
            modifier = Modifier.padding(horizontal = 18.dp, vertical = 2.dp),
            style = MaterialTheme.typography.labelMedium,
        )
    }
    items(results, key = { "sr-" + it.key }) { g ->
        SearchResultRow(
            group = g,
            isFavorite = vm.isFavorite(g.primary.id),
            onClick = { vm.openDetails(g) },
            onToggleFavorite = { vm.toggleFavorite(g.primary.toChannel()) },
        )
    }
}

// ---- Top bar -------------------------------------------------------------

@Composable
private fun TopBar(
    title: String,
    subtitle: String,
    syncing: Boolean,
    onSearch: () -> Unit,
    onSync: () -> Unit,
) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(11.dp)) {
            Box(
                Modifier
                    .size(38.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(Brush.linearGradient(listOf(SW.Violet, SW.VioletDeep)), RoundedCornerShape(12.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Text("S", color = Color.White, style = MaterialTheme.typography.titleLarge)
            }
            Column {
                Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
                Text(subtitle, color = SW.VioletSoft, style = MaterialTheme.typography.labelMedium)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            IconPill(Icons.Filled.Search, "Buscar", onClick = onSearch)
            IconPill(Icons.Filled.Refresh, "Atualizar", spinning = syncing, onClick = onSync)
        }
    }
}

@Composable
private fun IconPill(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    desc: String,
    spinning: Boolean = false,
    onClick: () -> Unit,
) {
    val transition = rememberInfiniteTransition(label = "spin")
    val spin by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            tween(900, easing = androidx.compose.animation.core.LinearEasing),
        ),
        label = "rot",
    )
    val rotation = if (spinning) spin else 0f
    Box(
        Modifier
            .size(42.dp)
            .clip(CircleShape)
            .glassSurface(21)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = desc, tint = SW.TextPrimary, modifier = Modifier.size(20.dp).rotate(rotation))
    }
}

// ---- Search bar (overlay) ------------------------------------------------

@Composable
private fun SearchBar(
    query: String,
    onQueryChange: (String) -> Unit,
    onSubmit: () -> Unit,
    onClose: () -> Unit,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .systemBarsPadding()
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(
            Modifier
                .weight(1f)
                .clip(RoundedCornerShape(14.dp))
                .glassSurface(14, strong = true)
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(Icons.Filled.Search, contentDescription = null, tint = SW.VioletSoft, modifier = Modifier.size(20.dp))
            androidx.compose.foundation.text.BasicTextField(
                value = query,
                onValueChange = onQueryChange,
                singleLine = true,
                modifier = Modifier.weight(1f),
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = SW.TextPrimary),
                cursorBrush = androidx.compose.ui.graphics.SolidColor(SW.VioletSoft),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { onSubmit() }),
                decorationBox = { inner ->
                    if (query.isEmpty()) {
                        Text("Buscar canal, marca ou fonte", color = SW.TextMuted, style = MaterialTheme.typography.bodyLarge)
                    }
                    inner()
                },
            )
            if (query.isNotEmpty()) {
                Icon(
                    Icons.Filled.Close,
                    contentDescription = "Limpar",
                    tint = SW.TextMuted,
                    modifier = Modifier.size(18.dp).clickable { onQueryChange("") },
                )
            }
        }
        Text(
            "Cancelar",
            color = SW.VioletSoft,
            style = MaterialTheme.typography.labelLarge,
            modifier = Modifier.clickable(onClick = onClose).padding(6.dp),
        )
    }
}

// ---- Helpers de adaptação favoritos/histórico → ChannelGroup -------------

private fun relativeAge(builtAt: Long): String {
    val minutes = ((System.currentTimeMillis() - builtAt).coerceAtLeast(0) / 60_000).toInt()
    return when {
        minutes < 5 -> " · atualizado agora"
        minutes < 60 -> " · ${minutes}min"
        minutes < 1440 -> " · ${minutes / 60}h"
        else -> " · ${minutes / 1440}d"
    }
}

private fun Channel.asGroup(): ChannelGroup {
    val v = ChannelVariant(
        id = id, title = title, url = url, logo = logo, group = group,
        source = source, quality = quality, tvg_id = tvg_id,
        label = "$quality · ${source.ifBlank { "fonte" }}",
    )
    return ChannelGroup(
        key = id,
        display_name = title,
        brand = source.ifBlank { title },
        logo = logo,
        group = group,
        quality = quality,
        qualities = listOf(quality),
        variant_count = 1,
        primary = v,
        variants = listOf(v),
    )
}

private fun ChannelVariant.toChannel() = Channel(
    id = id, title = title, url = url, logo = logo, group = group,
    source = source, quality = quality, tvg_id = tvg_id,
)

// ---- Player overlay ------------------------------------------------------

@Composable
private fun PlayerOverlay(
    controller: PlaybackController,
    group: ChannelGroup,
    currentUrl: String,
    onPickVariant: (String) -> Unit,
    onReportBadSource: (String) -> Unit,
    onClose: () -> Unit,
) {
    var error by remember(currentUrl) { mutableStateOf<String?>(null) }
    var playerState by remember(currentUrl) { mutableStateOf(PlayerState.BUFFERING) }
    var exo by remember { mutableStateOf<ExoPlayer?>(null) }
    var autoTried by remember(currentUrl) { mutableStateOf(false) }
    val haptic = rememberHaptics()
    val view = LocalView.current
    val context = LocalContext.current
    val activity = context as? Activity

    val nextUrl: String? = remember(currentUrl, group) {
        val idx = group.variants.indexOfFirst { it.url == currentUrl }
        if (idx >= 0 && idx + 1 < group.variants.size) group.variants[idx + 1].url else null
    }

    DisposableEffect(Unit) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }

    LaunchedEffect(error) {
        if (error != null && !autoTried && nextUrl != null) {
            autoTried = true
            kotlinx.coroutines.delay(1400)
            error = null
            onPickVariant(nextUrl)
        }
    }

    Box(Modifier.fillMaxSize().background(SW.Ink)) {
        Column(Modifier.fillMaxSize().systemBarsPadding()) {
            // Barra superior em vidro.
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        group.display_name,
                        color = SW.TextPrimary,
                        style = MaterialTheme.typography.titleLarge,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        group.group.ifBlank { group.brand },
                        color = SW.TextMuted,
                        style = MaterialTheme.typography.labelMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    CastRouteButton(modifier = Modifier.size(38.dp))
                    PlayerActionPill(PlayerActionIcons.pip, "PiP") { enterPip(activity) }
                    PlayerActionPill(PlayerActionIcons.report, "Ruim") {
                        onReportBadSource(currentUrl)
                        if (nextUrl != null) onPickVariant(nextUrl)
                    }
                }
                Box(
                    Modifier
                        .size(42.dp)
                        .clip(CircleShape)
                        .glassSurface(21)
                        .clickable(onClick = onClose),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Filled.Close, contentDescription = "Fechar", tint = SW.TextPrimary, modifier = Modifier.size(20.dp))
                }
            }

            // Vídeo.
            Box(
                Modifier
                    .fillMaxWidth()
                    .aspectRatio(16f / 9f)
                    .background(Color.Black),
                contentAlignment = Alignment.Center,
            ) {
                StreamPlayer(
                    controller = controller,
                    url = currentUrl,
                    title = group.display_name,
                    subtitle = group.group.ifBlank { group.brand },
                    onState = { playerState = it; if (it != PlayerState.ERROR) error = null },
                    onError = { error = it },
                    onPlayerReady = { exo = it },
                    modifier = Modifier.fillMaxSize(),
                )

                if (playerState != PlayerState.ERROR && !controller.isCasting) {
                    PlayerGestureLayer(player = exo, modifier = Modifier.fillMaxSize())
                }

                if (controller.isCasting) {
                    Box(
                        Modifier
                            .align(Alignment.TopCenter)
                            .padding(top = 12.dp)
                            .clip(RoundedCornerShape(14.dp))
                            .glassSurface(14, strong = true)
                            .padding(horizontal = 14.dp, vertical = 8.dp),
                    ) {
                        Text("Transmitindo na TV", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge)
                    }
                }

                if (playerState == PlayerState.BUFFERING && error == null && !controller.isCasting) {
                    Column(
                        Modifier.fillMaxSize().background(Color(0x99000000)),
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        CircularProgressIndicator(color = SW.VioletSoft, strokeWidth = 3.dp, modifier = Modifier.size(40.dp))
                        Spacer(Modifier.height(12.dp))
                        Text("Carregando sinal…", color = SW.TextSecondary, style = MaterialTheme.typography.labelLarge)
                    }
                }

                error?.let { msg ->
                    Column(
                        Modifier
                            .fillMaxSize()
                            .background(Color(0xE6000000))
                            .padding(24.dp),
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("Não foi possível reproduzir", color = SW.Rose, style = MaterialTheme.typography.titleMedium)
                        Spacer(Modifier.height(6.dp))
                        Text(msg, color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                        Spacer(Modifier.height(16.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Row(
                                Modifier
                                    .clip(RoundedCornerShape(12.dp))
                                    .glassSurface(12)
                                    .clickable { haptic(); error = null; onPickVariant(currentUrl) }
                                    .padding(horizontal = 18.dp, vertical = 11.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(7.dp),
                            ) {
                                Icon(Icons.Filled.Refresh, contentDescription = null, tint = SW.TextPrimary, modifier = Modifier.size(17.dp))
                                Text("Tentar de novo", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge)
                            }
                            if (nextUrl != null) {
                                Row(
                                    Modifier
                                        .clip(RoundedCornerShape(12.dp))
                                        .neonGlow(SW.Violet, 12, 0.4f)
                                        .background(SW.Violet, RoundedCornerShape(12.dp))
                                        .clickable { haptic(); error = null; onPickVariant(nextUrl) }
                                        .padding(horizontal = 18.dp, vertical = 11.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(7.dp),
                                ) {
                                    Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = Color.White, modifier = Modifier.size(17.dp))
                                    Text("Próxima fonte", color = Color.White, style = MaterialTheme.typography.labelLarge)
                                }
                            }
                        }
                    }
                }
            }

            // Seletor de fontes.
            if (group.variant_count > 1) {
                Spacer(Modifier.height(18.dp))
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 18.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(9.dp),
                ) {
                    Box(Modifier.size(4.dp, 17.dp).clip(RoundedCornerShape(2.dp)).background(SW.VioletSoft))
                    Text("Fontes disponíveis", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
                }
                Spacer(Modifier.height(11.dp))
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 18.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    items(group.variants, key = { it.id + it.url }) { v: ChannelVariant ->
                        VariantChip(v, active = v.url == currentUrl) { onPickVariant(v.url) }
                    }
                }
            }
        }
    }
}

@Composable
private fun VariantChip(v: ChannelVariant, active: Boolean, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    Column(
        Modifier
            .clip(RoundedCornerShape(13.dp))
            .then(if (active) Modifier.neonGlow(SW.Violet, 13, 0.4f) else Modifier)
            .then(if (active) Modifier.background(SW.Violet, RoundedCornerShape(13.dp)) else Modifier.glassSurface(13))
            .clickable { haptic(); onClick() }
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Text(
            v.source.ifBlank { "fonte" },
            color = if (active) Color.White else SW.TextSecondary,
            style = MaterialTheme.typography.labelLarge,
            maxLines = 1,
        )
        Text(
            v.quality,
            color = if (active) Color.White.copy(alpha = 0.85f) else SW.Emerald,
            style = MaterialTheme.typography.labelSmall,
        )
    }
}

// ---- Channel detail sheet ------------------------------------------------

@Composable
private fun ChannelDetailSheet(
    group: ChannelGroup,
    isFavorite: Boolean,
    onPlay: () -> Unit,
    onPlayVariant: (String) -> Unit,
    onToggleFavorite: () -> Unit,
    onClose: () -> Unit,
) {
    val haptic = rememberHaptics()
    Box(
        Modifier
            .fillMaxSize()
            .background(Color(0xCC04040A))
            .clickable(
                interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() },
                indication = null,
                onClick = onClose,
            ),
        contentAlignment = Alignment.BottomCenter,
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(topStart = 26.dp, topEnd = 26.dp))
                .background(SW.Surface)
                .systemBarsPadding()
                .padding(20.dp)
                .clickable(
                    interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() },
                    indication = null,
                    onClick = {},
                ),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Box(
                Modifier
                    .size(38.dp, 4.dp)
                    .clip(RoundedCornerShape(2.dp))
                    .background(SW.GlassFillStrong)
                    .align(Alignment.CenterHorizontally),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                ChannelLogo(
                    logo = group.logo,
                    name = group.display_name,
                    fallbackKey = group.key,
                    modifier = Modifier.size(76.dp).clip(RoundedCornerShape(16.dp)),
                )
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(
                        group.display_name,
                        color = SW.TextPrimary,
                        style = MaterialTheme.typography.headlineMedium,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        listOf(group.brand, group.group)
                            .filter { it.isNotBlank() }
                            .joinToString("  ·  "),
                        color = SW.TextMuted,
                        style = MaterialTheme.typography.labelMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
                        QualityBadge(group.quality)
                        Text("${group.variant_count} fonte(s)", color = SW.TextFaint, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                Row(
                    Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(14.dp))
                        .neonGlow(SW.Violet, 14, 0.4f)
                        .background(SW.Violet, RoundedCornerShape(14.dp))
                        .clickable { haptic(); onPlay() }
                        .padding(vertical = 14.dp),
                    horizontalArrangement = Arrangement.Center,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = Color.White, modifier = Modifier.size(22.dp))
                    Spacer(Modifier.size(7.dp))
                    Text("Assistir agora", color = Color.White, style = MaterialTheme.typography.labelLarge)
                }
                Box(
                    Modifier
                        .size(52.dp)
                        .clip(CircleShape)
                        .glassSurface(26)
                        .clickable { haptic(); onToggleFavorite() },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        if (isFavorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                        contentDescription = "Favorito",
                        tint = if (isFavorite) SW.Rose else SW.TextSecondary,
                        modifier = Modifier.size(22.dp),
                    )
                }
            }
            if (group.variant_count > 1) {
                Text("Fontes disponíveis", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(group.variants, key = { it.id + it.url }) { v ->
                        VariantChip(v, active = false) { onPlayVariant(v.url) }
                    }
                }
            }
        }
    }
}
