package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Motion
import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.WindowInsetsSides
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.isRadio
import com.streamworks.android.catalog.groupName
import kotlinx.coroutines.delay

/**
 * O fundo usa a paleta do mesmo bitmap da placa, sem baixar outra imagem.
 */
@Composable
fun HeroCarousel(
    items: List<ChannelGroup>,
    isFavorite: (String) -> Boolean,
    onPlay: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    modifier: Modifier = Modifier,
    programmes: Map<String, com.streamworks.android.data.GuideEntry> = emptyMap(),
    cardFavorite: ((ChannelGroup) -> Boolean)? = null,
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
        if (!heroAutoAdvance(profile.tier, pool.size, focusInside, pressed)) return@LaunchedEffect
        repeat(pool.lastIndex) {
            delay(Motion.HeroMs)
            index = (index + 1) % pool.size
        }
    }

    val current = pool[index]
    val favorite = cardFavorite?.invoke(current) ?: isFavorite(current.primary.id)
    PhoneHero(
        current, favorite, programmes[current.key]?.now?.title, index, pool.size,
        onPlay = { haptic(); onPlay(current) },
        onFavorite = { haptic(); onToggleFavorite(current) },
        // Pausa ao tocar sem ser focável: um clickable vazio aqui virava
        // alvo de foco invisível no D-pad, que o OK não acionava.
        modifier = modifier.onFocusChanged { focusInside = it.hasFocus }.pressTracking(interaction),
    )
}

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
 * inteira da área segura.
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
            repeat(pool.lastIndex) {
                delay(Motion.TvHeroMs)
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
    val favorite = isFavorite(current.primary.id)
    val largeText = androidx.compose.ui.platform.LocalDensity.current.fontScale >= 1.3f
    val tones = remember(current) { androidx.compose.runtime.mutableStateOf(SW.brandColors(current.key)) }

    Box(
        modifier
            .fillMaxWidth()
            .heightIn(min = 224.dp).readingGroup().then(if (largeText) Modifier.heightIn(min = 304.dp) else Modifier.aspectRatio(TV_HERO_ASPECT))
            .clip(RoundedCornerShape(22.dp))
            .then(rotation),
    ) {
        Box(Modifier.fillMaxSize().logoBackground(
            androidx.compose.ui.graphics.RectangleShape, profile.tier == DeviceTier.LOW,
        ) { tones.value }.background(SW.Ink40))

        Row(
            Modifier.fillMaxSize().padding(horizontal = Space.dp24, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(Space.dp32),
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
                    modifier = Modifier.semantics { heading() },
                    color = SW.TextPrimary,
                    style = MaterialTheme.typography.headlineLarge,
                    maxLines = titleLines(2),
                    overflow = TextOverflow.Ellipsis,
                )
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    CountryBadge(current.country)
                    if (!current.isRadio) QualityBadge(current.quality)
                    Text(
                        listOf(current.brand, current.groupName, sourcesLabel(remember(current) { SourceChoice.playableCount(current) }))
                            .filter { it.isNotBlank() }.distinct().joinToString("  ·  "),
                        color = SW.TextSecondary,
                        style = MaterialTheme.typography.bodyLarge,
                        maxLines = titleLines(),
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(Space.dp12), verticalAlignment = Alignment.CenterVertically) {
                    Row(
                        Modifier
                            .clip(RoundedCornerShape(Radius.Poster.dp))
                            .background(SW.Violet)
                            .focusRequester(playFocus)
                            .focusHalo(Radius.Poster)
                            .clickable(onClickLabel = "Assistir ${current.display_name}") { onPlay(current) }
                            .padding(horizontal = 26.dp, vertical = Space.dp12),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(Space.dp8),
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
                            .semantics { stateDescription = if (favorite) "Nos favoritos" else "Fora dos favoritos" }
                            .clickable { onToggleFavorite(current) },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            if (favorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                            contentDescription = "Favorito",
                            tint = if (favorite) SW.Rose else SW.TextPrimary,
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
                    fallbackLogos = current.variants.map { it.logo }, onPalette = { tones.value = it },
                )
            }
        }
    }
}

@Composable
private fun PhoneHero(
    card: ChannelGroup,
    favorite: Boolean,
    programme: String?,
    index: Int,
    count: Int,
    onPlay: () -> Unit,
    onFavorite: () -> Unit,
    modifier: Modifier,
) {
    val config = androidx.compose.ui.platform.LocalConfiguration.current
    val window = androidx.compose.ui.platform.LocalWindowInfo.current.containerSize
    val wide = window.width > window.height
    val height = with(androidx.compose.ui.platform.LocalDensity.current) { window.height.toDp() } *
        if (wide) .46f else .56f
    val margin = if (config.smallestScreenWidthDp >= 600) Space.dp24 else Space.dp16
    val category = card.groupName.takeUnless { it.equals(card.display_name, ignoreCase = true) }.orEmpty()
    val tones = remember(card) { mutableStateOf(SW.brandColors(category.ifBlank { card.key })) }
    val low = LocalDeviceProfile.current.tier == DeviceTier.LOW
    val logo: @Composable () -> Unit = {
        ChannelLogo(
            card.logo, card.display_name, category.ifBlank { card.key },
            Modifier.size((height * .36f).coerceIn(96.dp, 200.dp)).clip(RoundedCornerShape(24.dp)),
            fallbackLogos = remember(card) { card.variants.map { it.logo } },
            imagePadding = androidx.compose.foundation.layout.PaddingValues(Space.dp16),
            largeInitials = !wide,
            onPalette = { tones.value = it },
        )
    }
    val details: @Composable () -> Unit = {
        Column(verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
            Text(card.display_name, Modifier.fillMaxWidth().semantics { heading() }, color = SW.TextPrimary,
                style = if (wide) MaterialTheme.typography.headlineLarge else MaterialTheme.typography.displayMedium,
                maxLines = titleLines(2), overflow = TextOverflow.Ellipsis)
            val metadata = programme?.takeIf { it.isNotBlank() }
                ?: listOf(category, card.quality).filter { it.isNotBlank() }.joinToString("  ·  ")
            if (metadata.isNotEmpty()) Text(metadata, color = SW.TextSecondary, style = MaterialTheme.typography.bodyLarge,
                maxLines = titleLines(), overflow = TextOverflow.Ellipsis)
            Row(Modifier.fillMaxWidth().padding(top = Space.dp4), horizontalArrangement = Arrangement.spacedBy(Space.dp12)) {
                Row(
                    Modifier.weight(1f).clip(CircleShape).background(SW.Violet)
                        .focusHalo(24).clickable(onClickLabel = "Assistir ${card.display_name}", onClick = onPlay).phoneTarget(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Filled.PlayArrow, null, Modifier.size(20.dp), tint = Color.White)
                    Text("Assistir", color = Color.White, style = MaterialTheme.typography.labelLarge)
                }
                Row(
                    Modifier.weight(1f).clip(CircleShape).background(SW.GlassFillStrong)
                        .semantics { stateDescription = if (favorite) "Nos favoritos" else "Fora dos favoritos" }
                        .focusHalo(24).clickable(onClickLabel = if (favorite) "Remover dos favoritos" else "Adicionar aos favoritos",
                            onClick = onFavorite).phoneTarget(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(if (favorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder, null,
                        Modifier.size(18.dp), tint = if (favorite) SW.Rose else SW.TextPrimary)
                    Text("Minha lista", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge)
                }
            }
            if (count > 1) Row(Modifier.align(Alignment.CenterHorizontally).padding(top = Space.dp8),
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                repeat(count) {
                    Box(Modifier.size(if (it == index) 18.dp else 6.dp, 3.dp).clip(CircleShape)
                        .background(if (it == index) SW.VioletSoft else SW.TextFaint))
                }
            }
        }
    }
    Box(modifier.fillMaxWidth().readingGroup()
        .logoBackground(androidx.compose.ui.graphics.RectangleShape, low) { tones.value }
        .background(androidx.compose.ui.graphics.Brush.verticalGradient(
            0f to SW.Ink.copy(alpha = .55f), .35f to SW.Ink.copy(alpha = .18f), 1f to SW.Ink,
        ))) {
        // Altura mínima: a fonte ampliada pode empurrar a fileira para baixo.
        val body = Modifier.fillMaxWidth().heightIn(min = height)
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))
            .padding(start = margin, end = margin, top = 64.dp, bottom = Space.dp8)
        if (wide) Row(body, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.dp24)) {
            Box(Modifier.weight(1f)) { details() }
            logo()
        } else Column(body, verticalArrangement = Arrangement.SpaceBetween) {
            Box(Modifier.fillMaxWidth().padding(vertical = Space.dp12), contentAlignment = Alignment.Center) { logo() }
            details()
        }
    }
}
