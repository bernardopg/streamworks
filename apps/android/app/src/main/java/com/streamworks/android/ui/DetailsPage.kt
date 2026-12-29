package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.isRadio
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.groupName
import com.streamworks.android.data.GuideInfo
import com.streamworks.android.data.VodTitle
import kotlinx.coroutines.delay

/** "Agora" muda com a hora; um minuto basta para a barra e para a troca de programa. */
private const val GUIDE_REFRESH_MS = 60_000L

/** Tamanho da fileira "Mais como este". */
internal const val SIMILAR_LIMIT = 20

/**
 * Página do canal (UX-06), a mesma no celular e na TV: arte gerada do logo,
 * o que passa agora, as fontes e canais parecidos. Substitui a folha de meia
 * tela, que não tinha programação.
 *
 * O foco começa em "Assistir" e não sai da página com as setas. Sem isso ele
 * ficava no cartão de trás, e o OK agia na tela escondida (ATV-04).
 */
@Composable
fun ChannelDetailsPage(
    group: ChannelGroup,
    isFavorite: Boolean,
    onPlay: () -> Unit,
    onPlayVariant: (String) -> Unit,
    onToggleFavorite: () -> Unit,
    onClose: () -> Unit,
    /** Fontes que o usuário denunciou: ganham a marca "Denunciada" e seguem tocáveis. */
    reportedUrls: Set<String> = emptySet(),
    loadGuide: (suspend (ChannelGroup) -> GuideInfo)? = null,
    similar: List<ChannelGroup> = emptyList(),
    onOpenSimilar: (ChannelGroup) -> Unit = {},
    isSimilarFavorite: (ChannelGroup) -> Boolean = { false },
    onToggleSimilar: (ChannelGroup) -> Unit = {},
) = key(group.key) {
    // Outro canal pela fileira "Mais como este" é outra página: a rolagem e o
    // foco recomeçam do topo.
    val tv = LocalFormFactor.current == FormFactor.TV
    // ATV-16: a contagem do cabeçalho e a lista de fontes saem da mesma conta
    // do selo do cartão.
    val sources = remember(group) { SourceChoice.playable(group) }
    val playFocus = remember { FocusRequester() }
    var guide by remember { mutableStateOf<GuideInfo?>(if (loadGuide == null) GuideInfo.Unavailable else null) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis() / 1000) }
    if (loadGuide != null) LaunchedEffect(Unit) {
        do {
            guide = loadGuide(group)
            now = System.currentTimeMillis() / 1000
            delay(GUIDE_REFRESH_MS)
        } while (guide != GuideInfo.Unavailable)
    }
    BackHandler(onBack = onClose)
    FocusTrap(Modifier.fillMaxSize().background(SW.Ink).testTag("channel-details"), initial = playFocus) {
        val heading: @Composable () -> Unit = {
            Column(verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
                Text(
                    group.display_name,
                    Modifier.semantics { heading() },
                    color = SW.TextPrimary,
                    style = if (tv) MaterialTheme.typography.headlineLarge else MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Bold,
                    maxLines = titleLines(2),
                    overflow = TextOverflow.Ellipsis,
                )
                if (SourceChoice.hasIndividualSources(group)) ResumePoint(group.key, group.variants.flatMap { listOf(it.id, it.url) })
                Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
                    CountryBadge(group.country)
                    if (!group.isRadio) QualityBadge(group.quality)
                    Text(
                        listOf(group.groupName, sourcesLabel(sources.size)).filter { it.isNotBlank() }.joinToString("  ·  "),
                        color = SW.TextSecondary,
                        style = MaterialTheme.typography.labelLarge,
                        maxLines = titleLines(),
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
        val actions: @Composable () -> Unit = {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                PlayButton(if (group.isRadio) "Ouvir" else "Assistir", Modifier.weight(1f, fill = !tv).focusRequester(playFocus), onClick = onPlay)
                FavoriteButton(isFavorite, onToggleFavorite)
            }
        }
        val programme: @Composable () -> Unit = {
            val found = guide
            if (found != GuideInfo.Unavailable) GuideBlock(
                found, now,
                Modifier.fillMaxWidth().widthIn(max = 720.dp)
                    .background(SW.Elevated, RoundedCornerShape(Radius.Panel.dp)).padding(horizontal = Space.dp16, vertical = 14.dp),
            )
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
            Box(Modifier.fillMaxWidth()) {
                ChannelArt(group, tv) {
                    if (tv) Column(
                        Modifier.fillMaxWidth(0.6f).safeAreaPadding().padding(start = 18.dp, top = Space.dp12, bottom = Space.dp4),
                        verticalArrangement = Arrangement.spacedBy(Space.dp16),
                    ) {
                        heading()
                        actions()
                        programme()
                    }
                }
            }
            Column(
                if (tv) Modifier.padding(top = 18.dp, start = TV_OVERSCAN_HORIZONTAL, end = TV_OVERSCAN_HORIZONTAL, bottom = TV_OVERSCAN_VERTICAL)
                else Modifier.padding(top = 14.dp, bottom = 28.dp),
                verticalArrangement = Arrangement.spacedBy(Space.dp20),
            ) {
                if (!tv) Column(Modifier.padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                    heading()
                    actions()
                    programme()
                }
                if (sources.size > 1) {
                    // Na TV, a geometria da fileira pode mandar o foco para o
                    // coração ao subir. A ação principal é o retorno da ficha.
                    val returnToPlay = if (tv) Modifier.focusProperties { up = playFocus } else Modifier
                    SourceCards(sources, reportedUrls = reportedUrls, itemModifier = returnToPlay) { onPlayVariant(it.url) }
                }
                CategoryRail(
                    title = "Mais como este",
                    groups = similar,
                    isFavorite = { false },
                    isCardFavorite = isSimilarFavorite,
                    onClick = onOpenSimilar,
                    onToggleFavorite = onToggleSimilar,
                )
            }
        }
        if (!tv) BackCircle(onClose)
    }
}

/**
 * Canal não tem foto de fundo: a arte é o logo grande sobre as cores dele, que
 * escurecem até o fundo do app. No tier `LOW` a cor é sólida, como no herói.
 */
@Composable
private fun ChannelArt(group: ChannelGroup, tv: Boolean, content: @Composable BoxScope.() -> Unit) {
    val low = LocalDeviceProfile.current.tier == DeviceTier.LOW
    val tones = remember { mutableStateOf(SW.brandColors(group.key)) }
    val fallback = remember(group) { group.variants.map { it.logo } }
    Box(Modifier.fillMaxWidth().heightIn(min = if (tv) 280.dp else 248.dp)) {
        Box(
            Modifier.matchParentSize()
                .logoBackground(RectangleShape, low) { tones.value }
                .background(if (low) SolidVeil else FadeVeil),
        )
        ChannelLogo(
            group.logo, group.display_name, group.key,
            if (tv) Modifier.align(Alignment.CenterEnd).safeAreaPadding().padding(end = 18.dp).width(268.dp).aspectRatio(16f / 9f)
            else Modifier.align(Alignment.Center).safeAreaPadding().width(196.dp).aspectRatio(16f / 9f),
            fallbackLogos = fallback,
            shape = RoundedCornerShape(20.dp),
            onPalette = { tones.value = it },
        )
        content()
    }
}

private val SolidVeil = Brush.verticalGradient(listOf(SW.Ink.copy(alpha = 0.8f), SW.Ink.copy(alpha = 0.8f)))
private val FadeVeil = Brush.verticalGradient(0f to SW.Ink.copy(alpha = 0.35f), 0.55f to SW.Ink.copy(alpha = 0.6f), 1f to SW.Ink)

@Composable
internal fun PlayButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    Row(
        modifier
            .heightIn(min = 48.dp)
            .background(if (enabled) SW.Violet else SW.GlassFill, RoundedCornerShape(Radius.Card.dp))
            .focusHalo(Radius.Card)
            .clickable(interactionSource = null, indication = null, enabled = enabled) { haptic(); onClick() }
            .padding(horizontal = 26.dp, vertical = Space.dp12),
        horizontalArrangement = Arrangement.spacedBy(Space.dp8, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = Color.White, modifier = Modifier.size(22.dp))
        Text(text, color = Color.White, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun FavoriteButton(favorite: Boolean, onToggle: () -> Unit) {
    val haptic = rememberHaptics()
    Box(
        Modifier
            .size(52.dp)
            .clip(CircleShape)
            .glassSurface(26)
            .focusHalo(26)
            .semantics { stateDescription = if (favorite) "Nos favoritos" else "Fora dos favoritos" }
            .clickable { haptic(); onToggle() },
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            if (favorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
            contentDescription = "Favorito",
            tint = if (favorite) SW.Rose else SW.TextSecondary,
            modifier = Modifier.size(22.dp),
        )
    }
}

/** Voltar no toque. Na TV o controle já tem a tecla, e um alvo a mais atrasa quem navega. */
@Composable
private fun BackCircle(onClose: () -> Unit) {
    Box(
        Modifier.safeAreaPadding().padding(10.dp).size(48.dp).clip(CircleShape)
            .background(SW.Ink60).focusHalo(24).clickable(onClick = onClose),
        contentAlignment = Alignment.Center,
    ) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Voltar", tint = Color.White, modifier = Modifier.size(22.dp)) }
}

/**
 * Fontes do canal ou do título, um cartão por fonte tocável, na ordem do card:
 * "Fonte 1" e, embaixo, país, qualidade e saúde. O id da fonte no pipeline não
 * aparece aqui; fica nas Estatísticas e no diagnóstico.
 */
@Composable
internal fun SourceCards(
    sources: List<ChannelVariant>,
    modifier: Modifier = Modifier,
    reportedUrls: Set<String> = emptySet(),
    itemModifier: Modifier = Modifier,
    onPick: (ChannelVariant) -> Unit,
) {
    val haptic = rememberHaptics()
    val rows = remember(sources) { sources.map { SourceChoice.rowParts(sources, it) } }
    Column(modifier, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        RailTitle("Fontes")
        TvFocusMargin(18.dp) {
            CardRow(LocalFormFactor.current == FormFactor.TV, rememberLazyListState()) {
                itemsIndexed(sources, key = { _, source -> "source-" + source.url }) { index, source ->
                    // A última parte é sempre o nome ("Fonte N").
                    val parts = rows[index]
                    Column(
                        itemModifier
                            .testTag("detail-source-$index")
                            .widthIn(min = 148.dp)
                            .heightIn(min = 56.dp)
                            .background(SW.Elevated, RoundedCornerShape(13.dp))
                            .focusHalo(13)
                            .clickable(interactionSource = null, indication = null) { haptic(); onPick(source) }
                            .padding(horizontal = Space.dp16, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text(parts.last(), color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold, maxLines = 1)
                        Text(sourceSummary(parts, source.url in reportedUrls), color = SW.TextMuted, style = MaterialTheme.typography.labelMedium, maxLines = 1)
                    }
                }
            }
        }
    }
}

/** "BR · FHD · Estável": as partes da fonte sem o nome, e a denúncia no fim. */
internal fun sourceSummary(parts: List<String>, reported: Boolean): String =
    (parts.dropLast(1).mapIndexed { index, part -> if (index == 0) editionWithFlag(part) else part } +
        listOfNotNull(if (reported) "Denunciada" else null)).joinToString(" · ")

/** Título de fileira, igual ao das fileiras da tela inicial. */
@Composable
internal fun RailTitle(text: String) = Row(
    Modifier.padding(horizontal = 18.dp),
    verticalAlignment = Alignment.CenterVertically,
    horizontalArrangement = Arrangement.spacedBy(9.dp),
) {
    Box(Modifier.size(4.dp, 17.dp).background(SW.VioletSoft, RoundedCornerShape(2.dp)))
    Text(text, Modifier.semantics { heading() }, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
}

/**
 * Canais da mesma categoria: os que o app já carregou do índice, senão os do
 * catálogo guardado. Serve à página do canal e ao fim da fila do player.
 */
internal fun similarChannels(group: ChannelGroup, indexed: List<ChannelGroup>?, snapshot: CatalogSnapshot?): List<ChannelGroup> {
    if (indexed != null) return indexed.asSequence().filter { it.key != group.key }.take(SIMILAR_LIMIT).toList()
    if (group.group.isBlank()) return emptyList()
    return snapshot?.groupsByCategory?.values?.asSequence()?.flatten()
        ?.filter { it.key != group.key && it.group == group.group }
        ?.distinctBy { it.key }
        ?.take(SIMILAR_LIMIT)
        ?.toList()
        .orEmpty()
}

/**
 * Títulos parecidos entre os que a grade já trouxe, os de mais gêneros em
 * comum primeiro. Nenhum pedido novo ao servidor.
 */
internal fun similarTitles(item: VodTitle, loaded: List<VodTitle>): List<VodTitle> {
    if (item.episode != null) return emptyList()
    val wanted = item.allGenres()
    if (wanted.isEmpty()) return emptyList()
    return loaded.asSequence().filter { it.id != item.id }
        .map { it to it.allGenres().count(wanted::contains) }
        .filter { (_, shared) -> shared > 0 }
        .sortedByDescending { (_, shared) -> shared }
        .take(SIMILAR_LIMIT).map { (title, _) -> title }.toList()
}

private fun VodTitle.allGenres(): Set<String> =
    genres.ifEmpty { meta?.genres.orEmpty() }.ifEmpty { listOf(genre) }.filter { it.isNotBlank() }.mapTo(HashSet()) { it.lowercase() }

/** "1h 58min", "45min"; nulo sem duração conhecida. */
internal fun runtimeLabel(minutes: Int?): String? = when {
    minutes == null || minutes <= 0 -> null
    minutes < 60 -> "${minutes}min"
    minutes % 60 == 0 -> "${minutes / 60}h"
    else -> "${minutes / 60}h ${minutes % 60}min"
}

/** O título com a fonte escolhida na frente: é a que o player abre, e as outras seguem de reserva. */
internal fun VodTitle.startingAt(url: String): VodTitle = copy(sources = sources.sortedByDescending { it.url == url })

@Composable
internal fun ResumePoint(id: String, aliases: List<String>) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val point by key(id) {
        androidx.compose.runtime.produceState(0L, aliases) {
            val store = com.streamworks.android.player.PlaybackProgress(context)
            com.streamworks.android.player.SharedProgress.changes.collect {
                value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { store.read(id, aliases) }
            }
        }
    }
    if (point > 0) Text("Continuar de ${com.streamworks.android.player.playbackTime(point)}", color = SW.TextSecondary)
}
