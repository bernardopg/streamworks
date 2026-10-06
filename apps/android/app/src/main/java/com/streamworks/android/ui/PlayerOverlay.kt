package com.streamworks.android.ui

import android.app.Activity
import android.content.res.Configuration
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.material.icons.filled.Fullscreen
import androidx.compose.material.icons.filled.FullscreenExit
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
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
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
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
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.player.PipState
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.PlayerState
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController

private const val PLAYBACK_BUFFER_TIMEOUT_MS = 18_000L

internal fun nextVariantUrl(group: ChannelGroup, currentUrl: String): String? {
    val idx = group.variants.indexOfFirst { it.url == currentUrl }
    return if (idx >= 0 && idx + 1 < group.variants.size) {
        group.variants[idx + 1].url
    } else {
        null
    }
}

// ---- Player overlay ------------------------------------------------------

@Composable
fun PlayerOverlay(
    controller: PlaybackController,
    group: ChannelGroup,
    isInPip: Boolean = false,
    currentUrl: String,
    reloadToken: Long,
    onPickVariant: (String) -> Unit,
    onRetry: () -> Unit,
    onReportBadSource: (String) -> Unit,
    onClose: () -> Unit,
    relatedGroups: List<ChannelGroup> = emptyList(),
    isRelatedFavorite: (ChannelGroup) -> Boolean = { false },
    onToggleRelatedFavorite: (ChannelGroup) -> Unit = {},
    onPlayRelated: (ChannelGroup) -> Unit = {},
) {
    var error by remember(currentUrl, reloadToken) { mutableStateOf<String?>(null) }
    var playerState by remember(currentUrl, reloadToken) { mutableStateOf(PlayerState.BUFFERING) }
    var exo by remember { mutableStateOf<ExoPlayer?>(null) }
    var autoTried by remember(currentUrl, reloadToken) { mutableStateOf(false) }
    val landscape = LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE
    var fullscreen by remember(landscape) { mutableStateOf(landscape) }
    val casting = controller.isCasting
    val haptic = rememberHaptics()
    val view = LocalView.current
    val context = LocalContext.current
    val activity = LocalActivity.current
    val expandedVideo = fullscreen || isInPip
    BackHandler(enabled = fullscreen && !isInPip) { fullscreen = false }
    DisposableEffect(activity, fullscreen) {
        val bars = activity?.window?.let { WindowCompat.getInsetsController(it, view) }
        if (fullscreen) {
            bars?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            bars?.hide(WindowInsetsCompat.Type.systemBars())
        }
        onDispose { if (fullscreen) bars?.show(WindowInsetsCompat.Type.systemBars()) }
    }

    val nextUrl: String? = remember(currentUrl, group) {
        nextVariantUrl(group, currentUrl)
    }

    LaunchedEffect(error, currentUrl, reloadToken, casting) {
        if (error != null && !casting && !autoTried && nextUrl != null) {
            autoTried = true
            kotlinx.coroutines.delay(1400)
            error = null
            onPickVariant(nextUrl)
        }
    }

    LaunchedEffect(currentUrl, reloadToken, playerState, casting) {
        if (playerState != PlayerState.BUFFERING || controller.isCasting) return@LaunchedEffect
        kotlinx.coroutines.delay(PLAYBACK_BUFFER_TIMEOUT_MS)
        if (playerState == PlayerState.BUFFERING && error == null && !controller.isCasting) {
            controller.stopCurrent()
            playerState = PlayerState.ERROR
            DiagnosticsLogger.log(
                "player",
                "buffer_timeout",
                mapOf(
                    "timeout_ms" to PLAYBACK_BUFFER_TIMEOUT_MS.toString(),
                    "url_hash" to currentUrl.hashCode().toString(),
                ),
            )
            error = "A fonte não iniciou em 18 segundos. Tente outra fonte."
        }
    }

    Box(Modifier.fillMaxSize().background(SW.Ink)) {
        Column(if (isInPip) Modifier.fillMaxSize() else Modifier.fillMaxSize().systemBarsPadding()) {
            // Barra superior em vidro.
            if (!isInPip) Row(
                Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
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
                CastRouteButton()
                PlayerActionPill(if (fullscreen) Icons.Filled.FullscreenExit else Icons.Filled.Fullscreen, "Alternar tela cheia") { fullscreen = !fullscreen }
                if (!casting) PlayerActionPill(PlayerActionIcons.pip, "Picture-in-picture") { enterPip(activity) }
                PlayerActionPill(Icons.Filled.Close, "Fechar") { onClose() }
            }

            // Vídeo.
            Box(
                (if (expandedVideo) Modifier.fillMaxWidth().weight(1f)
                else Modifier.fillMaxWidth().aspectRatio(16f / 9f))
                    .background(Color.Black),
                contentAlignment = Alignment.Center,
            ) {
                StreamPlayer(
                    controller = controller,
                    url = currentUrl,
                    title = group.display_name,
                    subtitle = group.group.ifBlank { group.brand },
                    reloadToken = reloadToken,
                    headers = (group.variants.firstOrNull { it.url == currentUrl } ?: group.primary).headers,
                    resumePlayback = group.primary.id.startsWith("vod:"),
                    onState = { playerState = it; if (it != PlayerState.ERROR) error = null },
                    onError = { error = it },
                    onPlayerReady = { exo = it },
                    modifier = Modifier.fillMaxSize(),
                    showController = !isInPip && playerState != PlayerState.ERROR,
                )

                if (playerState != PlayerState.ERROR && !controller.isCasting && !isInPip) {
                    PlayerGestureLayer(player = exo, modifier = Modifier.fillMaxWidth().fillMaxHeight(0.65f).align(Alignment.TopCenter))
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
                                    .clickable { haptic(); error = null; onRetry() }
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

            if (!expandedVideo) Column(
                Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState()),
            ) {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text("Fonte atual", color = SW.TextMuted, style = MaterialTheme.typography.labelMedium)
                        val variant = group.variants.firstOrNull { it.url == currentUrl } ?: group.primary
                        Text("${variant.source.ifBlank { "Origem não informada" }} · ${variant.quality}", color = SW.TextPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    PlayerActionPill(PlayerActionIcons.report, "Reportar fonte ruim", tint = SW.Rose) {
                        onReportBadSource(currentUrl)
                        if (nextUrl != null) onPickVariant(nextUrl)
                    }
                }
                controller.castNotice?.let { Text(it, modifier = Modifier.padding(horizontal = 18.dp), color = SW.Rose, style = MaterialTheme.typography.bodySmall) }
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

                // Relacionados: outros canais do mesmo grupo/categoria, preenche o espaço
                // ocioso abaixo do player (padrão "browse enquanto assiste" de Netflix/YouTube).
                if (relatedGroups.isNotEmpty()) {
                    Spacer(Modifier.height(20.dp))
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = 18.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(9.dp),
                    ) {
                        Box(Modifier.size(4.dp, 17.dp).clip(RoundedCornerShape(2.dp)).background(SW.Emerald))
                        Text(
                            "Mais de ${group.group.ifBlank { group.brand }}",
                            color = SW.TextPrimary,
                            style = MaterialTheme.typography.titleMedium,
                        )
                    }
                    Spacer(Modifier.height(11.dp))
                    LazyRow(
                        contentPadding = PaddingValues(horizontal = 18.dp),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(relatedGroups, key = { it.key }) { g: ChannelGroup ->
                            PosterCard(
                                group = g,
                                isFavorite = isRelatedFavorite(g),
                                onClick = onPlayRelated,
                                onToggleFavorite = onToggleRelatedFavorite,
                            )
                        }
                    }
                }
                Spacer(Modifier.height(24.dp))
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
fun ChannelDetailSheet(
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
                    fallbackLogos = group.variants.map { it.logo },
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
