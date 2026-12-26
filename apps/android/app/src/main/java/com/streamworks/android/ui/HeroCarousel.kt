package com.streamworks.android.ui

import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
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
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.streamworks.android.catalog.ChannelGroup
import kotlinx.coroutines.delay

/**
 * Hero cinematográfico: destaque rotativo no topo. Backdrop = logo borrado e
 * tingido como textura, gradiente do Ink subindo, nome em display, CTA assistir.
 */
@Composable
fun HeroCarousel(
    items: List<ChannelGroup>,
    isFavorite: (String) -> Boolean,
    onPlay: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (items.isEmpty()) return
    val profile = LocalDeviceProfile.current
    val haptic = rememberHaptics()
    val pool = remember(items) { items.take(6) }
    var index by remember(pool) { mutableIntStateOf(0) }
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    // Com o D-pad, o foco dentro do herói (Assistir, favorito) congela o
    // carrossel: sem isso o canal troca sob o foco e o OK abre outro canal.
    var focusInside by remember { mutableStateOf(false) }

    LaunchedEffect(pool, pressed, focusInside) {
        if (pressed || focusInside || pool.size <= 1) return@LaunchedEffect
        while (true) {
            delay(5200)
            index = (index + 1) % pool.size
        }
    }

    val current = pool[index]
    val brand = SW.brandColors(current.key)

    Box(
        modifier
            .fillMaxWidth()
            .aspectRatio(16f / 13f)
            .clip(RoundedCornerShape(bottomStart = 26.dp, bottomEnd = 26.dp))
            .onFocusChanged { focusInside = it.hasFocus }
            // Pausa ao tocar sem ser focável: um clickable vazio aqui virava
            // alvo de foco invisível no D-pad, que o OK não acionava.
            .pressTracking(interaction),
    ) {
        Crossfade(targetState = current, animationSpec = tween(700), label = "hero") { g ->
            Box(Modifier.fillMaxSize()) {
                // Backdrop tingido pela marca.
                Box(Modifier.fillMaxSize().background(Brush.verticalGradient(brand)))
                if (profile.richBackdrop && g.logo.isNotBlank() && g.logo.startsWith("http")) {
                    AsyncImage(
                        model = g.logo,
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize().blur(profile.heroBlurRadius.dp).clip(RoundedCornerShape(0.dp)),
                    )
                }
                // Escurecimento + foco inferior.
                Box(
                    Modifier.fillMaxSize().background(
                        Brush.verticalGradient(
                            0f to Color(0x3306060B),
                            0.5f to Color(0x9906060B),
                            1f to SW.Ink,
                        ),
                    ),
                )
            }
        }

        // Logo nítido sobreposto (cartaz central).
        Box(
            Modifier
                .align(Alignment.TopCenter)
                .padding(top = 38.dp)
                .size(150.dp)
                .clip(RoundedCornerShape(20.dp)),
            contentAlignment = Alignment.Center,
        ) {
            ChannelLogo(
                current.logo,
                current.display_name,
                current.key,
                Modifier.fillMaxSize(),
                fallbackLogos = current.variants.map { it.logo },
            )
        }

        // Conteúdo inferior.
        Column(
            Modifier.align(Alignment.BottomStart).fillMaxWidth().padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                "EM DESTAQUE",
                color = SW.VioletSoft,
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.Bold,
            )
            Text(
                current.display_name,
                color = SW.TextPrimary,
                style = MaterialTheme.typography.displayMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CountryBadge(current.country)
                QualityBadge(current.quality)
                Text(
                    listOf(current.brand, sourcesLabel(remember(current) { SourceChoice.playableCount(current) }))
                        .filter { it.isNotBlank() }.joinToString("  ·  "),
                    color = SW.TextSecondary,
                    style = MaterialTheme.typography.bodyMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                // CTA assistir.
                Row(
                    Modifier
                        .clip(RoundedCornerShape(12.dp))
                        .neonGlow(SW.Violet, 12, 0.4f)
                        .background(SW.Violet)
                        .focusHalo(12)
                        .clickable { haptic(); onPlay(current) }
                        .padding(horizontal = 22.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(7.dp),
                ) {
                    Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = Color.White, modifier = Modifier.size(20.dp))
                    Text("Assistir", color = Color.White, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                }
                // Favorito.
                Box(
                    Modifier
                        .size(44.dp)
                        .clip(CircleShape)
                        .glassSurface(22)
                        .focusHalo(22)
                        .clickable { haptic(); onToggleFavorite(current) },
                    contentAlignment = Alignment.Center,
                ) {
                    val fav = isFavorite(current.primary.id)
                    Icon(
                        if (fav) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                        contentDescription = "Favorito",
                        tint = if (fav) SW.Rose else SW.TextPrimary,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
            // Indicadores.
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                pool.forEachIndexed { i, _ ->
                    val active = i == index
                    val w by animateDpAsState(if (active) 22.dp else 7.dp, tween(320), label = "dot")
                    Box(
                        Modifier
                            .height(3.dp)
                            .width(w)
                            .clip(RoundedCornerShape(2.dp))
                            .background(if (active) SW.VioletSoft else SW.TextFaint),
                    )
                }
            }
        }
    }
}

// ---- Hero Compacto (operacional) ------------------------------------------

@Composable
fun HeroCompact(
    items: List<ChannelGroup>,
    isFavorite: (String) -> Boolean,
    onPlay: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (items.isEmpty()) return
    val profile = LocalDeviceProfile.current
    val haptic = rememberHaptics()
    val pool = remember(items) { items.take(4) }
    var index by remember(pool) { mutableIntStateOf(0) }
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    // Com o D-pad, o foco dentro do herói (Assistir, favorito) congela o
    // carrossel: sem isso o canal troca sob o foco e o OK abre outro canal.
    var focusInside by remember { mutableStateOf(false) }

    LaunchedEffect(pool, pressed, focusInside) {
        if (pressed || focusInside || pool.size <= 1) return@LaunchedEffect
        while (true) {
            delay(6000)
            index = (index + 1) % pool.size
        }
    }

    val current = pool[index]
    val brand = SW.brandColors(current.key)

    Box(
        modifier
            .fillMaxWidth()
            .aspectRatio(16f / 6.5f)
            .clip(RoundedCornerShape(bottomStart = 20.dp, bottomEnd = 20.dp))
            .onFocusChanged { focusInside = it.hasFocus }
            // Pausa ao tocar sem ser focável: um clickable vazio aqui virava
            // alvo de foco invisível no D-pad, que o OK não acionava.
            .pressTracking(interaction),
    ) {
        Crossfade(targetState = current, animationSpec = tween(500), label = "heroCompact") { g ->
            Box(Modifier.fillMaxSize()) {
                Box(Modifier.fillMaxSize().background(Brush.verticalGradient(brand)))
                if (profile.richBackdrop && g.logo.isNotBlank() && g.logo.startsWith("http")) {
                    AsyncImage(
                        model = g.logo,
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize().blur(profile.heroBlurRadius.dp).clip(RoundedCornerShape(0.dp)),
                    )
                }
                Box(
                    Modifier.fillMaxSize().background(
                        Brush.verticalGradient(
                            0f to Color(0x3306060B),
                            0.4f to Color(0x9906060B),
                            1f to SW.Ink,
                        ),
                    ),
                )
            }
        }

        Row(
            Modifier.fillMaxSize().padding(horizontal = 18.dp, vertical = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Box(
                Modifier.size(80.dp).clip(RoundedCornerShape(14.dp)),
                contentAlignment = Alignment.Center,
            ) {
                ChannelLogo(
                    current.logo,
                    current.display_name,
                    current.key,
                    Modifier.fillMaxSize(),
                    fallbackLogos = current.variants.map { it.logo },
                )
            }

            Column(
                Modifier
                    .weight(1f, fill = false),
                verticalArrangement = Arrangement.spacedBy(6.dp),
                horizontalAlignment = Alignment.End,
            ) {
                Text(
                    "EM DESTAQUE",
                    color = SW.VioletSoft,
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.Bold,
                )
                Text(
                    current.display_name,
                    color = SW.TextPrimary,
                    style = MaterialTheme.typography.headlineMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    CountryBadge(current.country)
                    QualityBadge(current.quality)
                    Text(
                        listOf(current.brand, sourcesLabel(remember(current) { SourceChoice.playableCount(current) }))
                            .filter { it.isNotBlank() }.joinToString("  ·  "),
                        color = SW.TextSecondary,
                        style = MaterialTheme.typography.labelMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Row(
                        Modifier
                            .clip(RoundedCornerShape(10.dp))
                            .neonGlow(SW.Violet, 10, 0.35f)
                            .background(SW.Violet)
                            .focusHalo(10)
                            .clickable { haptic(); onPlay(current) }
                            .padding(horizontal = 16.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = Color.White, modifier = Modifier.size(17.dp))
                        Text("Assistir", color = Color.White, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                    }
                    Box(
                        Modifier
                            .size(38.dp)
                            .clip(CircleShape)
                            .glassSurface(19)
                            .focusHalo(19)
                            .clickable { haptic(); onToggleFavorite(current) },
                        contentAlignment = Alignment.Center,
                    ) {
                        val fav = isFavorite(current.primary.id)
                        Icon(
                            if (fav) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                            contentDescription = "Favorito",
                            tint = if (fav) SW.Rose else SW.TextPrimary,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    pool.forEachIndexed { i, _ ->
                        val active = i == index
                        Box(
                            Modifier
                                .size(if (active) 18.dp else 6.dp, 3.dp)
                                .clip(RoundedCornerShape(2.dp))
                                .background(if (active) SW.VioletSoft else SW.TextFaint),
                        )
                    }
                }
            }
        }
    }
}

// ---- Hero da TV (10-foot) -------------------------------------------------

/** Proporção do herói da TV: ~330 dp de altura em 1280 dp, ~240 dp em 960 dp. */
internal const val TV_HERO_ASPECT = 3.6f

/**
 * Auto-avanço do herói: nunca no tier `LOW` (a caixa de 1 GB gasta quadros
 * no crossfade e o canal troca sob o olhar de quem lê), nunca com foco ou
 * toque dentro dele e só com mais de um destaque (ATV-05).
 */
internal fun heroAutoAdvance(tier: DeviceTier, poolSize: Int, focusInside: Boolean, pressed: Boolean): Boolean =
    tier != DeviceTier.LOW && poolSize > 1 && !focusInside && !pressed

/**
 * Herói da TV (ATV-05): texto e ações à esquerda, logo à direita, largura
 * inteira da área segura. No celular o [HeroCompact] espremia logo e texto
 * numa coluna e alinhava tudo à direita, com o meio vazio na tela de 16:9.
 *
 * `requestInitialFocus` é consumido uma vez: o D-pad começa no "Assistir"
 * em vez do botão de menu, sem roubar o foco quando a lista rola e o item
 * volta à composição.
 */
@Composable
fun HeroTv(
    items: List<ChannelGroup>,
    isFavorite: (String) -> Boolean,
    onPlay: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    requestInitialFocus: androidx.compose.runtime.MutableState<Boolean>,
    modifier: Modifier = Modifier,
) {
    if (items.isEmpty()) return
    val profile = LocalDeviceProfile.current
    val pool = remember(items) { items.take(5) }
    var index by remember(pool) { mutableIntStateOf(0) }
    val playFocus = remember { androidx.compose.ui.focus.FocusRequester() }
    val rotation = if (profile.tier == DeviceTier.LOW || pool.size < 2) Modifier else {
        val interaction = remember { MutableInteractionSource() }
        val pressed by interaction.collectIsPressedAsState()
        var focusInside by remember { mutableStateOf(false) }
        LaunchedEffect(pool, pressed, focusInside) {
            if (!heroAutoAdvance(profile.tier, pool.size, focusInside, pressed)) return@LaunchedEffect
            while (true) {
                delay(7000)
                index = (index + 1) % pool.size
            }
        }
        Modifier.onFocusChanged { focusInside = it.hasFocus }.pressTracking(interaction)
    }
    val inputMode = androidx.compose.ui.platform.LocalInputModeManager.current
    LaunchedEffect(Unit) {
        if (!requestInitialFocus.value) return@LaunchedEffect
        // O launcher pode devolver a TV em modo de toque. Nesse estado o
        // clickable recusa o foco e o primeiro OK selecionaria outro alvo.
        inputMode.requestInputMode(androidx.compose.ui.input.InputMode.Keyboard)
        repeat(FOCUS_TRAP_FRAMES) {
            androidx.compose.runtime.withFrameNanos { }
            if (playFocus.requestFocus()) {
                requestInitialFocus.value = false
                return@LaunchedEffect
            }
        }
    }

    val current = pool[index.coerceIn(0, pool.lastIndex)]
    val brand = SW.brandColors(current.key)

    Box(
        modifier
            .fillMaxWidth()
            .heightIn(min = 224.dp).aspectRatio(TV_HERO_ASPECT)
            .clip(RoundedCornerShape(22.dp))
            .then(rotation),
    ) {
        // No LOW não há crossfade: troca seca, sem compor duas camadas.
        if (profile.tier == DeviceTier.LOW) {
            HeroTvBackdrop(current, brand, profile)
        } else {
            Crossfade(targetState = current, animationSpec = tween(500), label = "heroTv") { g ->
                HeroTvBackdrop(g, SW.brandColors(g.key), profile)
            }
        }

        Row(
            Modifier.fillMaxSize().padding(horizontal = 24.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(32.dp),
        ) {
            Column(
                Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    "EM DESTAQUE",
                    color = SW.VioletSoft,
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.Bold,
                )
                Text(
                    current.display_name,
                    color = SW.TextPrimary,
                    style = MaterialTheme.typography.headlineLarge,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    CountryBadge(current.country)
                    QualityBadge(current.quality)
                    Text(
                        listOf(current.brand, current.group, sourcesLabel(remember(current) { SourceChoice.playableCount(current) }))
                            .filter { it.isNotBlank() }.distinct().joinToString("  ·  "),
                        color = SW.TextSecondary,
                        style = MaterialTheme.typography.bodyLarge,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Row(
                        Modifier
                            .clip(RoundedCornerShape(12.dp))
                            .background(SW.Violet)
                            .focusRequester(playFocus)
                            .focusHalo(12)
                            .clickable { onPlay(current) }
                            .padding(horizontal = 26.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = Color.White, modifier = Modifier.size(22.dp))
                        Text("Assistir", color = Color.White, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    }
                    Box(
                        Modifier
                            .size(48.dp)
                            .clip(CircleShape)
                            .glassSurface(24)
                            .focusHalo(24)
                            .clickable { onToggleFavorite(current) },
                        contentAlignment = Alignment.Center,
                    ) {
                        val fav = isFavorite(current.primary.id)
                        Icon(
                            if (fav) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                            contentDescription = "Favorito",
                            tint = if (fav) SW.Rose else SW.TextPrimary,
                            modifier = Modifier.size(22.dp),
                        )
                    }
                }
                if (pool.size > 1) Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    pool.forEachIndexed { i, _ ->
                        Box(
                            Modifier
                                .size(if (i == index) 22.dp else 7.dp, 3.dp)
                                .clip(RoundedCornerShape(2.dp))
                                .background(if (i == index) SW.VioletSoft else SW.TextFaint),
                        )
                    }
                }
            }
            Box(
                Modifier
                    .fillMaxHeight()
                    .aspectRatio(1f)
                    .clip(RoundedCornerShape(20.dp)),
                contentAlignment = Alignment.Center,
            ) {
                ChannelLogo(
                    current.logo,
                    current.display_name,
                    current.key,
                    Modifier.fillMaxSize(),
                    fallbackLogos = current.variants.map { it.logo },
                )
            }
        }
    }
}

@Composable
private fun HeroTvBackdrop(g: ChannelGroup, brand: List<Color>, profile: DeviceProfile) {
    if (!profile.richBackdrop) {
        // LOW: superfície sólida, sem os dois degradês de tela cheia.
        Box(Modifier.fillMaxSize().background(SW.Elevated))
        return
    }
    Box(Modifier.fillMaxSize()) {
        Box(Modifier.fillMaxSize().background(Brush.horizontalGradient(brand.reversed())))
        if (profile.richBackdrop && g.logo.startsWith("http")) {
            AsyncImage(
                model = g.logo,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize().blur(profile.heroBlurRadius.dp),
            )
        }
        // Texto à esquerda sobre fundo escuro; a cor da marca aparece à direita.
        Box(
            Modifier.fillMaxSize().background(
                Brush.horizontalGradient(
                    0f to SW.Ink,
                    0.45f to Color(0xCC06060B),
                    1f to Color(0x3306060B),
                ),
            ),
        )
    }
}
