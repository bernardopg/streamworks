package com.streamworks.android.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import coil3.compose.AsyncImagePainter
import com.streamworks.android.catalog.ChannelGroup

// ---- Logo / fallback -----------------------------------------------------

private fun initials(name: String): String {
    val words = name.trim().split(Regex("\\s+")).filter { it.isNotBlank() }
    return words.take(2).joinToString("") { it.first().uppercase() }.ifBlank { "SW" }
}

internal fun orderedLogoCandidates(primary: String, fallbacks: List<String>): List<String> =
    (listOf(primary) + fallbacks)
        .filter { it.startsWith("http://") || it.startsWith("https://") }
        .distinct()

@Composable
fun ChannelLogo(
    logo: String,
    name: String,
    fallbackKey: String,
    modifier: Modifier = Modifier,
    fallbackLogos: List<String> = emptyList(),
) {
    val colors = SW.brandColors(fallbackKey)
    val logos = remember(logo, fallbackLogos) { orderedLogoCandidates(logo, fallbackLogos) }
    var activeIndex by remember(logos) { androidx.compose.runtime.mutableIntStateOf(0) }
    val activeLogo = logos.getOrNull(activeIndex)
    val hasLogo = activeLogo != null
    var logoLoaded by remember(activeLogo) { mutableStateOf(false) }
    Box(modifier, contentAlignment = Alignment.Center) {
        // Camada de fallback: gradiente de marca + iniciais — some assim que a logo real carrega.
        if (!hasLogo || !logoLoaded) {
            Box(
                Modifier
                    .fillMaxSize()
                    .background(Brush.linearGradient(colors)),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    initials(name),
                    color = Color.White.copy(alpha = 0.92f),
                    style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
        if (activeLogo != null) {
            AsyncImage(
                model = activeLogo,
                contentDescription = name,
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .fillMaxSize()
                    .padding(10.dp),
                onState = { state ->
                    logoLoaded = state is AsyncImagePainter.State.Success
                    if (state is AsyncImagePainter.State.Error) activeIndex += 1
                },
            )
        }
    }
}

// ---- Badges --------------------------------------------------------------

@Composable
fun QualityBadge(quality: String, modifier: Modifier = Modifier) {
    Box(
        modifier
            .clip(RoundedCornerShape(6.dp))
            .background(SW.Emerald.copy(alpha = 0.16f))
            .padding(horizontal = 7.dp, vertical = 3.dp),
    ) {
        Text(quality, color = SW.Emerald, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
    }
}

// ---- Poster card ---------------------------------------------------------

private val POSTER_W = 132.dp

@Composable
fun PosterCard(
    group: ChannelGroup,
    isFavorite: Boolean,
    onClick: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    modifier: Modifier = Modifier,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val haptic = rememberHaptics()
    val multi = group.variant_count > 1

    Column(
        modifier
            .width(POSTER_W)
            .pressableScale(interaction)
            .focusHalo(16)
            .clickable(interactionSource = interaction, indication = null) { haptic(); onClick(group) },
        verticalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Box(
            Modifier
                .fillMaxWidth()
                .aspectRatio(16f / 10f)
                .clip(RoundedCornerShape(14.dp))
                .then(if (pressed) Modifier.neonGlow(SW.Violet, 14, 0.5f) else Modifier)
                .background(SW.Elevated),
        ) {
            ChannelLogo(
                group.logo,
                group.display_name,
                group.key,
                Modifier.fillMaxSize(),
                fallbackLogos = group.variants.map { it.logo },
            )
            // Véu inferior para legibilidade dos badges.
            Box(
                Modifier
                    .fillMaxSize()
                    .background(
                        Brush.verticalGradient(
                            0.55f to Color.Transparent,
                            1f to Color(0xCC06060B),
                        ),
                    ),
            )
            QualityBadge(
                group.quality,
                Modifier.align(Alignment.BottomStart).padding(7.dp),
            )
            if (multi) {
                Box(
                    Modifier
                        .align(Alignment.BottomEnd)
                        .padding(7.dp)
                        .clip(RoundedCornerShape(6.dp))
                        .glassSurface(6)
                        .padding(horizontal = 6.dp, vertical = 3.dp),
                ) {
                    Text("${group.variant_count} fontes", color = SW.TextSecondary, style = MaterialTheme.typography.labelSmall)
                }
            }
            // Favorito (ação secundária, canto superior).
            Box(
                Modifier
                    .align(Alignment.TopEnd)
                    .padding(6.dp)
                    .size(28.dp)
                    .clip(CircleShape)
                    .background(Color(0x6606060B))
                    .focusHalo(14)
                    .clickable { haptic(); onToggleFavorite(group) },
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    if (isFavorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                    contentDescription = "Favorito",
                    tint = if (isFavorite) SW.Rose else Color.White,
                    modifier = Modifier.size(15.dp),
                )
            }
        }
        Text(
            group.display_name,
            color = SW.TextPrimary,
            style = MaterialTheme.typography.titleMedium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            group.brand.ifBlank { group.primary.source.ifBlank { "StreamWorks" } },
            color = SW.TextMuted,
            style = MaterialTheme.typography.labelMedium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun SearchResultRow(
    group: ChannelGroup,
    isFavorite: Boolean,
    onClick: () -> Unit,
    onToggleFavorite: () -> Unit,
) {
    val haptic = rememberHaptics()
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 18.dp, vertical = 5.dp)
            .clip(RoundedCornerShape(18.dp))
            .glassSurface(18, strong = true)
            .focusHalo(18)
            .clickable { haptic(); onClick() }
            .padding(10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ChannelLogo(
            logo = group.logo,
            name = group.display_name,
            fallbackKey = group.key,
            modifier = Modifier.size(64.dp).clip(RoundedCornerShape(14.dp)),
            fallbackLogos = group.variants.map { it.logo },
        )
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                group.display_name,
                color = SW.TextPrimary,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                listOf(group.brand, group.group, "${group.variant_count} fonte(s)")
                    .filter { it.isNotBlank() }
                    .joinToString("  ·  "),
                color = SW.TextMuted,
                style = MaterialTheme.typography.labelMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
                QualityBadge(group.quality)
                if (group.qualities.size > 1) {
                    Text(group.qualities.joinToString("/"), color = SW.TextFaint, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
        Box(
            Modifier
                .size(38.dp)
                .clip(CircleShape)
                .background(Color(0x3306060B))
                .focusHalo(19)
                .clickable { haptic(); onToggleFavorite() },
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                if (isFavorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                contentDescription = "Favorito",
                tint = if (isFavorite) SW.Rose else SW.TextSecondary,
                modifier = Modifier.size(18.dp),
            )
        }
        Box(
            Modifier
                .size(42.dp)
                .clip(CircleShape)
                .neonGlow(SW.Violet, 21, 0.35f)
                .background(SW.Violet)
                .focusHalo(21)
                .clickable { haptic(); onClick() },
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.PlayArrow, contentDescription = "Assistir", tint = Color.White, modifier = Modifier.size(22.dp))
        }
    }
}

// ---- Category rail -------------------------------------------------------

@Composable
fun CategoryRail(
    title: String,
    groups: List<ChannelGroup>,
    isFavorite: (String) -> Boolean,
    onClick: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    accent: Color = SW.VioletSoft,
) {
    if (groups.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(11.dp)) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            Box(Modifier.size(4.dp, 17.dp).clip(RoundedCornerShape(2.dp)).background(accent))
            Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
        }
        LazyRow(
            contentPadding = PaddingValues(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            items(groups, key = { it.key }) { g ->
                PosterCard(
                    group = g,
                    isFavorite = isFavorite(g.primary.id),
                    onClick = onClick,
                    onToggleFavorite = onToggleFavorite,
                )
            }
        }
    }
}

fun LazyListScope.posterGrid(
    keyPrefix: String,
    title: String,
    groups: List<ChannelGroup>,
    columns: Int,
    isFavorite: (String) -> Boolean,
    onClick: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    accent: Color = SW.VioletSoft,
) {
    if (groups.isEmpty()) return
    item(key = "$keyPrefix-title") {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            Box(Modifier.size(4.dp, 17.dp).clip(RoundedCornerShape(2.dp)).background(accent))
            Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
        }
    }
    items(
        groups.chunked(columns),
        key = { rowItems -> "$keyPrefix-row-${rowItems.first().key}" },
    ) { rowItems ->
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            rowItems.forEach { g ->
                Box(Modifier.weight(1f), contentAlignment = Alignment.TopCenter) {
                    PosterCard(
                        group = g,
                        isFavorite = isFavorite(g.primary.id),
                        onClick = onClick,
                        onToggleFavorite = onToggleFavorite,
                    )
                }
            }
            repeat(columns - rowItems.size) { Spacer(Modifier.weight(1f)) }
        }
    }
}

@Composable
fun EmptyState(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    title: String,
    subtitle: String,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier
            .fillMaxWidth()
            .padding(horizontal = 32.dp, vertical = 56.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Box(
            Modifier
                .size(64.dp)
                .clip(CircleShape)
                .glassSurface(32),
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, contentDescription = null, tint = SW.VioletSoft, modifier = Modifier.size(28.dp))
        }
        Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
        Text(
            subtitle,
            color = SW.TextMuted,
            style = MaterialTheme.typography.bodyMedium,
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
    }
}

// ---- Category chips ------------------------------------------------------

@Composable
fun CategoryChip(label: String, count: Int, selected: Boolean, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    val bg = if (selected) SW.Violet else SW.GlassFill
    Box(
        Modifier
            .clip(RoundedCornerShape(10.dp))
            .then(if (selected) Modifier.neonGlow(SW.Violet, 10, 0.35f) else Modifier)
            .background(bg, RoundedCornerShape(10.dp))
            .then(if (selected) Modifier else Modifier.glassSurface(10))
            .focusHalo(10)
            .clickable { haptic(); onClick() }
            .padding(horizontal = 12.dp, vertical = 7.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                label,
                color = if (selected) Color.White else SW.TextSecondary,
                style = MaterialTheme.typography.labelLarge,
            )
            if (count > 0) {
                Text(
                    "$count",
                    color = if (selected) Color.White.copy(alpha = 0.7f) else SW.TextFaint,
                    style = MaterialTheme.typography.labelMedium,
                )
            }
        }
    }
}

// ---- Shimmer skeleton ----------------------------------------------------

@Composable
fun ShimmerRail(label: String) {
    Column(verticalArrangement = Arrangement.spacedBy(11.dp)) {
        Box(
            Modifier
                .padding(horizontal = 18.dp)
                .width(140.dp)
                .height(18.dp)
                .clip(RoundedCornerShape(5.dp))
                .shimmer(),
        )
        LazyRow(
            contentPadding = PaddingValues(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            userScrollEnabled = false,
        ) {
            items(5) {
                Column(Modifier.width(POSTER_W), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                    Box(Modifier.fillMaxWidth().aspectRatio(16f / 10f).clip(RoundedCornerShape(14.dp)).shimmer())
                    Box(Modifier.fillMaxWidth(0.8f).height(13.dp).clip(RoundedCornerShape(4.dp)).shimmer())
                    Box(Modifier.fillMaxWidth(0.5f).height(11.dp).clip(RoundedCornerShape(4.dp)).shimmer())
                }
            }
        }
    }
}
