package com.streamworks.android.ui

import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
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
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val controlRoomUrl by vm.controlRoomUrl.collectAsStateWithLifecycle()
    val catalogTokenConfigured by vm.catalogTokenConfigured.collectAsStateWithLifecycle()
    val endpointError by vm.endpointError.collectAsStateWithLifecycle()
    val playback = rememberPlaybackController()
    val activity = LocalActivity.current

    BackHandler(enabled = !isInPip && nowPlaying != null) {
        playback.stopAndClear()
        vm.closePlayer()
    }
    BackHandler(enabled = !isInPip && nowPlaying == null && details != null) {
        vm.closeDetails()
    }

    LaunchedEffect(nowPlaying != null) {
        PipState.eligible = nowPlaying != null
        updatePipEligibility(activity, nowPlaying != null)
    }
    DisposableEffect(activity) {
        onDispose {
            PipState.eligible = false
            updatePipEligibility(activity, false)
        }
    }

    if (isInPip && nowPlaying != null) {
        val req = nowPlaying!!
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            StreamPlayer(
                controller = playback.require(),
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
            null -> SyncScreen(
                progress,
                onRetry = vm::sync,
                controlRoomUrl = controlRoomUrl,
                tokenConfigured = catalogTokenConfigured,
                endpointError = endpointError,
                onSaveEndpoint = vm::saveControlRoomUrl,
                onClearEndpoint = vm::clearControlRoomUrl,
            )
            else -> CatalogScreen(
                vm,
                snap,
                controlRoomUrl,
                catalogTokenConfigured,
                endpointError,
            )
        }

        details?.let { g ->
            ChannelDetailSheet(
                group = g,
                isFavorite = favorites.any { it.id == g.primary.id },
                onPlay = { vm.playFromDetails(g) },
                onPlayVariant = { url -> vm.closeDetails(); vm.playVariant(g, url) },
                onToggleFavorite = { vm.toggleFavorite(g.primary.toChannel()) },
                onClose = vm::closeDetails,
            )
        }

        nowPlaying?.let { req ->
            val related = remember(req.group.key, snap) {
                snap?.groupsByCategory?.values?.flatten()
                    ?.filter { it.key != req.group.key && req.group.group.isNotBlank() && it.group == req.group.group }
                    ?.distinctBy { it.key }
                    ?.take(20)
                    ?: emptyList()
            }
            PlayerOverlay(
                controller = playback.require(),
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
            )
        }
    }
}

// ---- Catalog (home) ------------------------------------------------------

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CatalogScreen(
    vm: CatalogViewModel,
    snap: CatalogSnapshot,
    controlRoomUrl: String,
    catalogTokenConfigured: Boolean,
    endpointError: String?,
) {
    val selectedCategory by vm.selectedCategory.collectAsStateWithLifecycle()
    val selectedSection by vm.selectedSection.collectAsStateWithLifecycle()
    val homeFocus by vm.homeFocus.collectAsStateWithLifecycle()
    val query by vm.query.collectAsStateWithLifecycle()
    val qualityFilter by vm.qualityFilter.collectAsStateWithLifecycle()
    val searchHistory by vm.searchHistory.collectAsStateWithLifecycle()
    val searchOpen by vm.searchOpen.collectAsStateWithLifecycle()
    val searchResults by vm.searchResults.collectAsStateWithLifecycle()
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val history by vm.history.collectAsStateWithLifecycle()
    val progress by vm.progress.collectAsStateWithLifecycle()
    var settingsOpen by remember { mutableStateOf(false) }

    val syncing = progress.phase == SyncPhase.FETCHING || progress.phase == SyncPhase.BUILDING
    val columns = LocalDeviceProfile.current.posterColumns
    val profile = LocalDeviceProfile.current
    Box(Modifier.fillMaxSize()) {
        BackHandler(enabled = homeFocus != null) { vm.selectCategory(null) }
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
                onSettings = {
                    vm.closeSearch()
                    settingsOpen = true
                },
                onExportDiagnostics = vm::exportDiagnostics,
            )
            }

            if (!searchOpen) {
                homeContent(vm, snap, selectedCategory, selectedSection, homeFocus, favorites, history, syncing, columns, profile)
            } else {
                searchContent(vm, query, qualityFilter, searchHistory, searchResults)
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
        BackHandler(enabled = searchOpen, onBack = vm::closeSearch)

        AnimatedVisibility(
            visible = settingsOpen,
            enter = fadeIn() + slideInVertically { it / 4 },
            exit = fadeOut() + slideOutVertically { it / 4 },
        ) {
            Box(
                Modifier
                    .fillMaxSize()
                    .background(SW.Ink)
                    .systemBarsPadding()
                    .padding(24.dp),
            ) {
                Column(Modifier.fillMaxWidth()) {
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column {
                            Text(
                                "Catálogo remoto",
                                color = SW.TextPrimary,
                                style = MaterialTheme.typography.headlineSmall,
                            )
                            Text(
                                "Endpoint HTTPS e credencial protegida",
                                color = SW.TextMuted,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        Box(
                            Modifier
                                .size(44.dp)
                                .clip(CircleShape)
                                .background(SW.GlassFill)
                                .clickable { settingsOpen = false },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                Icons.Filled.Close,
                                contentDescription = "Fechar configuracoes",
                                tint = SW.TextPrimary,
                            )
                        }
                    }
                    Spacer(Modifier.height(22.dp))
                    ControlRoomPanel(
                        url = controlRoomUrl,
                        tokenConfigured = catalogTokenConfigured,
                        error = endpointError,
                        onSave = vm::saveControlRoomUrl,
                        onClear = vm::clearControlRoomUrl,
                        initiallyExpanded = true,
                    )
                }
            }
        }
        BackHandler(enabled = settingsOpen) { settingsOpen = false }
    }
}
