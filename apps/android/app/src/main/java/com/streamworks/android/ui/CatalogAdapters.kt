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
import com.streamworks.android.player.PipState
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.PlayerState
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController
// ---- Helpers de adaptação favoritos/histórico → ChannelGroup -------------

fun relativeAge(builtAt: Long, now: Long = System.currentTimeMillis()): String {
    val minutes = ((now - builtAt).coerceAtLeast(0) / 60_000).toInt()
    return when {
        minutes < 5 -> " · atualizado agora"
        minutes < 60 -> " · ${minutes}min"
        minutes < 1440 -> " · ${minutes / 60}h"
        else -> " · ${minutes / 1440}d"
    }
}

/**
 * Contagem e idade do catálogo: "47255 canais · 61 fontes · 14h". Sem data de
 * montagem (`builtAt` 0) a idade não aparece: seria "desde 1970".
 */
internal fun catalogSummary(snap: CatalogSnapshot, now: Long = System.currentTimeMillis()): String {
    val channels = if (snap.channelCount == 1) "1 canal" else "${snap.channelCount} canais"
    val age = if (snap.builtAt > 0) relativeAge(snap.builtAt, now) else ""
    return "$channels · ${sourcesLabel(snap.sourceCount)}$age"
}

/**
 * Segunda linha do cabeçalho. Na TV não há (ATV-16): contagem e idade do
 * catálogo são dado de operação e ficam em "Conexões"; a tela do sofá mostra
 * só a marca e as ações. No celular continua como era.
 */
internal fun topBarSubtitle(tv: Boolean, snap: CatalogSnapshot, now: Long = System.currentTimeMillis()): String? =
    if (tv) null else catalogSummary(snap, now)

fun Channel.asGroup(): ChannelGroup {
    val v = ChannelVariant(
        id = id, title = title, url = url, logo = logo, group = group,
        source = source, quality = quality, tvg_id = tvg_id,
        label = "$quality · ${source.ifBlank { "fonte" }}",
        headers = headers,
    )
    return ChannelGroup(
        key = id,
        display_name = title,
        // O histórico e os favoritos não guardam a marca; o id da fonte
        // ("br-xkzin-vod-01") aparecia como subtítulo na ficha e no cartão.
        brand = "",
        logo = logo,
        group = group,
        quality = quality,
        qualities = listOf(quality),
        variant_count = 1,
        primary = v,
        variants = listOf(v),
    )
}

fun ChannelVariant.toChannel() = Channel(
    id = id, title = title, url = url, logo = logo, group = group,
    source = source, quality = quality, tvg_id = tvg_id, headers = headers,
)

/** ATV-16: o card conta como favorito se qualquer fonte dele foi favoritada. */
internal fun isCardFavorite(card: ChannelGroup, favorites: List<Channel>): Boolean {
    if (favorites.isEmpty()) return false
    for (variant in card.variants) {
        for (favorite in favorites) if (favorite.id == variant.id) return true
    }
    return false
}

/**
 * O que o coração do card grava: sem fonte favoritada, entra a principal; com
 * alguma, saem todas as do card. Cada item é passado ao `toggleFavorite` de
 * sempre, então o formato gravado (uma fonte por favorito) não muda.
 */
internal fun cardFavoriteToggles(card: ChannelGroup, favorites: List<Channel>): List<Channel> {
    val saved = favorites.filter { favorite -> card.variants.any { it.id == favorite.id } }
    return saved.ifEmpty { listOf(card.primary.toChannel()) }
}
