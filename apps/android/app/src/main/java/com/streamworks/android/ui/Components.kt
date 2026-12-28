package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.DensityClass
import com.streamworks.android.ui.theme.LocalDensityClass
import com.streamworks.android.ui.theme.Space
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
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import coil3.BitmapImage
import coil3.request.ImageRequest
import coil3.request.allowHardware
import androidx.compose.ui.platform.LocalContext
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import coil3.compose.AsyncImagePainter
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.isRadio
import com.streamworks.android.catalog.groupName
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.addonRef
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.focus.onFocusChanged
import kotlinx.coroutines.flow.collectLatest

// ---- Logo / fallback -----------------------------------------------------

/**
 * Iniciais do cartão sem logo. Só palavras que começam com letra ou número
 * contam: "ESPN (1080p)" virava "E(" e "Canal [HD]" virava "C[".
 */
internal fun initials(name: String): String {
    val words = name.trim().split(Regex("\\s+")).filter { it.firstOrNull()?.isLetterOrDigit() == true }
    return words.take(2).joinToString("") { it.first().uppercase() }.ifBlank { "SW" }
}

/** "1 fonte" / "3 fontes": o número vem de `SourceChoice.playableCount` no cartão, no herói, na busca e na ficha. */
internal fun sourcesLabel(count: Int): String = if (count == 1) "1 fonte" else "$count fontes"

/** Cores da placa do cartão sem logo: fundo (dois tons no degradê) e iniciais. */
internal class LogoPlaceholderStyle(val background: List<Color>, val initials: Color)

/** Uma instância por cor de marca e uma da TV: a escolha não aloca por cartão. */
private val BRAND_PLACEHOLDERS = SW.brandGradients.map { LogoPlaceholderStyle(it, SW.BrandInitials) }
private val TV_PLACEHOLDER = LogoPlaceholderStyle(listOf(SW.PlaceholderFill, SW.PlaceholderFill), SW.PlaceholderInitials)

/**
 * Placa do cartão sem logo. Na TV é a superfície neutra do tema com iniciais
 * discretas (ATV-16): a placa magenta saturada dominava a fileira na caixa.
 * No celular mantém a cor da categoria quando não há imagem.
 */
internal fun logoPlaceholderStyle(tv: Boolean, fallbackKey: String): LogoPlaceholderStyle =
    if (tv) TV_PLACEHOLDER else BRAND_PLACEHOLDERS[SW.brandIndex(fallbackKey)]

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
    shape: androidx.compose.ui.graphics.Shape = androidx.compose.ui.graphics.RectangleShape,
    imagePadding: PaddingValues = PaddingValues(10.dp),
    tv: Boolean = LocalFormFactor.current == FormFactor.TV,
    largeInitials: Boolean = false,
    onPalette: (List<Color>) -> Unit = {},
) {
    val placeholder = logoPlaceholderStyle(tv, fallbackKey)
    val colors = placeholder.background
    val rich = LocalDeviceProfile.current.richBackdrop
    val logos = remember(logo, fallbackLogos) { orderedLogoCandidates(logo, fallbackLogos) }
    var activeIndex by remember(logos) { androidx.compose.runtime.mutableIntStateOf(0) }
    val activeLogo = logos.getOrNull(activeIndex)
    val hasLogo = activeLogo != null
    var logoLoaded by remember(activeLogo) { mutableStateOf(false) }
    val low = LocalDeviceProfile.current.tier == DeviceTier.LOW
    val palette = remember(activeLogo, colors) { mutableStateOf(colors) }
    Box(modifier.clearAndSetSemantics { }.logoBackground(shape, low) { palette.value }, contentAlignment = Alignment.Center) {
        if (rich || !hasLogo) Text(
            initials(name), color = placeholder.initials,
            style = if (largeInitials) MaterialTheme.typography.displayLarge else MaterialTheme.typography.headlineMedium,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(imagePadding).drawWithContent { if (!logoLoaded) drawContent() },
            maxLines = 1,
        )
        if (activeLogo != null) androidx.compose.runtime.key(activeLogo) {
            val scope = rememberCoroutineScope()
            val context = LocalContext.current
            AsyncImage(
                model = remember(activeLogo, context) {
                    ImageRequest.Builder(context).data(activeLogo).allowHardware(false).build()
                },
                contentDescription = null,
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .fillMaxSize()
                    .padding(imagePadding)
                    .drawWithContent { if (logoLoaded) drawContent() },
                onState = { state ->
                    logoLoaded = state is AsyncImagePainter.State.Success
                    if (state is AsyncImagePainter.State.Success) {
                        val bitmap = (state.result.image as? BitmapImage)?.bitmap
                        if (bitmap != null) scope.launch {
                            val found = withContext(Dispatchers.Default) { paletteFor(activeLogo, bitmap) }
                            if (found != null) {
                                palette.value = found.plate()
                                onPalette(found.backdrop())
                            }
                        }
                    }
                    if (state is AsyncImagePainter.State.Error) activeIndex += 1
                },
            )
        }
    }
}

// ---- Badges --------------------------------------------------------------

@Composable
fun QualityBadge(quality: String, modifier: Modifier = Modifier) {
    // Sem qualidade conhecida (títulos do Cinema), a pílula verde ficava vazia.
    if (quality.isBlank()) return
    Box(
        modifier
            // Forma no fundo, sem recorte: o texto nunca toca os cantos.
            // Tinta escura por baixo: o fundo do cartão pode ser claro.
            .background(SW.QualityFill, RoundedCornerShape(Radius.Badge.dp))
            .padding(horizontal = 7.dp, vertical = 3.dp),
    ) {
        Text(quality, color = SW.Emerald, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
    }
}

/** Sigla do país do card: separa a ESPN do Brasil da ESPN dos EUA. */
@Composable
fun CountryBadge(country: String, modifier: Modifier = Modifier) {
    val code = SourceChoice.editionCode(country) ?: return
    Box(
        modifier
            .background(SW.Ink80, RoundedCornerShape(Radius.Badge.dp))
            .padding(horizontal = 7.dp, vertical = 3.dp),
    ) {
        Text(
            code,
            color = Color.White,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.semantics { contentDescription = SourceChoice.editionLabel(code) },
        )
    }
}

/**
 * Quanto do programa já passou. Dois retângulos no lugar do indicador do
 * Material, que desenha três traços arredondados por cartão e pesava na
 * rolagem da caixa de TV.
 */
@Composable
private fun ProgrammeBar(fraction: Float) {
    Box(
        Modifier.fillMaxWidth().height(3.dp)
            .semantics { progressBarRangeInfo = ProgressBarRangeInfo(fraction, 0f..1f) }
            .drawBehind {
                drawRect(SW.GlassFillStrong)
                drawRect(SW.Violet, size = size.copy(width = size.width * fraction.coerceIn(0f, 1f)))
            },
    )
}

// ---- Poster card ---------------------------------------------------------

private val POSTER_W = 164.dp

/** Altura reservada aos selos (qualidade, fontes) na base do pôster. */
private val POSTER_BADGE_BAND = 32.dp

/**
 * TV (ATV-05): cartões de 216 dp, 5 por fileira. Antes, com 132 dp, cabiam 9 e o logo
 * ficava pequeno demais para ler a 3 metros; também eram 40 cartões a
 * desenhar por quadro na GPU fraca da caixa. De 180 para 216 dp o p90 da
 * rolagem na caixa MXQ caiu de ~48 para ~38 ms (ATV-09).
 */
private val POSTER_W_TV = 216.dp

/** Distância entre o texto do cartão e a borda do pôster na TV, para o contorno do foco não encostar nele. */
internal val TV_CARD_TEXT_INSET = 4.dp

enum class ChannelAspect(val ratio: Float) {
    WIDE(16f / 9f),
    TOUCH(16f / 10f),
}

@Composable
fun PosterCard(
    group: ChannelGroup,
    isFavorite: Boolean,
    onClick: (ChannelGroup) -> Unit,
    onToggleFavorite: (ChannelGroup) -> Unit,
    modifier: Modifier = Modifier,
    guide: GuideEntry? = null,
    guideTime: Long? = null,
    savedProgress: Float? = null,
    categoryTitle: String? = null,
    aspect: ChannelAspect = if (LocalDensityClass.current == DensityClass.TV) ChannelAspect.WIDE else ChannelAspect.TOUCH,
) {
    val interaction = remember { MutableInteractionSource() }
    val haptic = rememberHaptics()
    // Mesma conta da lista de fontes da ficha (ATV-16), feita uma vez por cartão.
    val sourceCount = remember(group) { SourceChoice.playableCount(group) }
    val multi = sourceCount > 1
    // TV: cada cartão custava ~12 chamadas de desenho (recortes arredondados
    // do pôster, dos selos e do botão de favorito). Com ~40 cartões na tela a
    // Mali-400 da caixa gastava ~19 ms por quadro só na GPU. Aqui as formas
    // vão no próprio fundo (sem recorte) e o favorito sai do cartão: no
    // controle ele é marcado pela ficha, e o cartão só mostra o coração.
    val tv = LocalFormFactor.current == FormFactor.TV
    val posterShape = RoundedCornerShape(Radius.Card.dp)
    // Escala e brilho de toque só existem no celular. Na TV eram dois estados
    // e uma animação compostos por cartão sem efeito visível pelo controle, e
    // a composição de uma fileira nova é o que atrasa o quadro na caixa.
    val pressed = if (tv) false else interaction.collectIsPressedAsState().value

    // O texto fica para dentro do pôster: o contorno do foco tem 3 dp e encostava
    // na primeira letra do nome e da programação (caixa, 2026-12-27).
    val textInset = if (tv) TV_CARD_TEXT_INSET else 0.dp

    Column(
        modifier
            .width(if (tv) POSTER_W_TV else POSTER_W)
            .then(if (tv) Modifier else Modifier.pressableScale(interaction))
            .focusHalo(Radius.Panel, clip = false)
            .clickable(interactionSource = interaction, indication = null, onClickLabel = "Abrir ${group.display_name}") { haptic(); onClick(group) }
            // TV: o contorno de foco é desenhado na borda do cartão e cortava a
            // primeira letra e a base do título.
            .then(if (tv) Modifier.padding(start = 5.dp, end = 5.dp, top = 5.dp, bottom = 7.dp) else Modifier),
        verticalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Box(
            Modifier
                .fillMaxWidth()
                .aspectRatio(aspect.ratio)
                .then(if (tv) Modifier else Modifier.clip(posterShape))
                .then(if (pressed) Modifier.neonGlow(SW.Violet, 14, 0.5f) else Modifier)
                // Na TV o fundo do logo já cobre o pôster inteiro: este era pintado
                // por baixo, em cada cartão e em cada quadro.
                .then(if (tv) Modifier else Modifier.background(SW.Elevated, posterShape)),
        ) {
            ChannelLogo(
                group.logo,
                group.display_name,
                group.groupName.ifBlank { group.key },
                Modifier.fillMaxSize(),
                fallbackLogos = remember(group.variants) { group.variants.map { it.logo } },
                shape = posterShape,
                // Faixa livre embaixo para os selos: logos largos ("desimpedidos",
                // "NSports") ficavam por baixo do "SD" e do "N fontes".
                imagePadding = PaddingValues(start = Space.dp12, end = Space.dp12, top = 10.dp, bottom = POSTER_BADGE_BAND),
                tv = tv,
            )
            // O país fica com os selos: na linha do nome, cortava o nome do canal.
            Row(
                Modifier.align(Alignment.BottomStart).padding(7.dp),
                horizontalArrangement = Arrangement.spacedBy(Space.dp4),
            ) {
                if (!group.isRadio) QualityBadge(group.quality)
                CountryBadge(group.country)
            }
            if (multi) {
                Box(
                    Modifier
                        .align(Alignment.BottomEnd)
                        .padding(7.dp)
                        .background(SW.Ink80, RoundedCornerShape(Radius.Badge.dp))
                        .padding(horizontal = 6.dp, vertical = 3.dp),
                ) {
                    if (tv) {
                        Text(sourcesLabel(sourceCount), color = SW.TextSecondary, style = MaterialTheme.typography.labelSmall)
                    } else {
                        // No cartão de toque o texto inteiro cobria o selo do país.
                        val label = sourcesLabel(sourceCount)
                        Row(
                            Modifier.clearAndSetSemantics { contentDescription = label },
                            horizontalArrangement = Arrangement.spacedBy(3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Filled.Layers, null, Modifier.size(11.dp), tint = SW.TextSecondary)
                            Text("$sourceCount", color = SW.TextSecondary, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }
        if (!tv && savedProgress != null) ProgrammeBar(savedProgress)
        Row(Modifier.fillMaxWidth().padding(horizontal = textInset), verticalAlignment = Alignment.CenterVertically) {
            Text(
                group.display_name,
                modifier = Modifier.weight(1f).padding(end = Space.dp4),
                color = SW.TextPrimary,
                style = MaterialTheme.typography.titleMedium,
                maxLines = titleLines(if (tv) 1 else 2),
                overflow = TextOverflow.Ellipsis,
            )
            if (tv) {
                if (isFavorite) Icon(
                    Icons.Filled.Favorite,
                    contentDescription = "Favorito",
                    tint = SW.Rose,
                    modifier = Modifier.size(16.dp),
                )
            } else Box(
                Modifier
                    .size(48.dp)
                    .clip(CircleShape)
                    .background(SW.Ink40)
                    .focusHalo(Radius.Card)
                    .semantics { stateDescription = if (isFavorite) "Nos favoritos" else "Fora dos favoritos" }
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
        if (guide != null) {
            if (guideTime != null && guide.now != null) {
                val fraction = com.streamworks.android.data.programmeProgress(guide.now, guideTime)
                ProgrammeBar(fraction)
            }
            guide.now?.let {
                Text("Agora · ${it.title}", color = SW.TextSecondary, style = MaterialTheme.typography.labelLarge,
                    maxLines = titleLines(), overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = textInset))
            }
            guide.next?.let {
                val prefix = if (guideTime != null) com.streamworks.android.data.formatClock(it.start) else "A seguir"
                Text("$prefix · ${it.title}", color = SW.TextMuted, style = MaterialTheme.typography.labelLarge,
                    maxLines = titleLines(), overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = textInset))
            }
        }
        // TV: a segunda linha repetia o nome em maiúsculas ("SBT NEWS") ou
        // mostrava o id técnico da fonte ("br-m3u-cl"). Na tela de 3 metros é
        // ruído, custa uma chamada de desenho por cartão e corta o título do
        // cartão focado na última fileira visível.
        val subtitle = categoryTitle?.takeIf { it.isNotBlank() } ?: group.groupName
        if (!tv && guide == null && subtitle.isNotBlank() && !subtitle.equals(group.display_name, ignoreCase = true)) Text(
            subtitle,
            color = SW.TextMuted,
            style = MaterialTheme.typography.labelMedium,
            maxLines = titleLines(),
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
            .clip(RoundedCornerShape(Radius.Sheet.dp))
            .glassSurface(Radius.Sheet, strong = true)
            .focusHalo(Radius.Sheet)
            .clickable { haptic(); onClick() }
            .padding(10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp12),
    ) {
        ChannelLogo(
            logo = group.logo,
            name = group.display_name,
            fallbackKey = group.key,
            modifier = Modifier.size(64.dp).clip(RoundedCornerShape(Radius.Card.dp)),
            fallbackLogos = group.variants.map { it.logo },
        )
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Space.dp4)) {
            Text(
                group.display_name,
                color = SW.TextPrimary,
                style = MaterialTheme.typography.titleMedium,
                maxLines = titleLines(),
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                listOf(group.brand, group.groupName, sourcesLabel(remember(group) { SourceChoice.playableCount(group) }))
                    .filter { it.isNotBlank() }
                    .joinToString("  ·  "),
                color = SW.TextMuted,
                style = MaterialTheme.typography.labelMedium,
                maxLines = titleLines(),
                overflow = TextOverflow.Ellipsis,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
                CountryBadge(group.country)
                if (!group.isRadio) QualityBadge(group.quality)
                if (group.qualities.size > 1) {
                    Text(group.qualities.joinToString("/"), color = SW.TextFaint, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
        Box(
            Modifier
                .phoneTarget().size(38.dp)
                .clip(CircleShape)
                .background(SW.Ink20)
                .focusHalo(19)
                .semantics { stateDescription = if (isFavorite) "Nos favoritos" else "Fora dos favoritos" }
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
                .phoneTarget().size(42.dp)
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
    /**
     * "Favoritos" e "Continue assistindo" passam (ATV-16, CAT-02): o coração
     * olha todos os favoritos do canal, não só a fonte principal do card.
     */
    isCardFavorite: ((ChannelGroup) -> Boolean)? = null,
    /**
     * Chave de cada cartão na fileira. As fileiras da pessoa passam uma chave
     * que não muda quando o card do servidor substitui a cópia guardada.
     */
    itemKey: (ChannelGroup) -> Any = { it.key },
    /** Categoria paginada: avisa a posição do cartão que entrou na tela. */
    onCardShown: ((Int) -> Unit)? = null,
    /** Há mais cartões chegando: marcadores sem foco no fim da fileira. */
    loadingMore: Boolean = false,
    programmes: Map<String, GuideEntry> = emptyMap(),
    guideTime: Long? = null,
    onSeeAll: (() -> Unit)? = null,
    categoryTitle: String? = null,
    savedProgress: Map<String, Float> = emptyMap(),
    loadGuide: (suspend (List<ChannelGroup>) -> Map<String, GuideEntry>)? = null,
) {
    if (groups.isEmpty()) return
    val rowFocus = remember { RowFocus() }
    Column(
        Modifier.onFocusChanged { rowFocus.inside = it.hasFocus },
        verticalArrangement = Arrangement.spacedBy(11.dp),
    ) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            Box(Modifier.size(4.dp, 17.dp).clip(RoundedCornerShape(2.dp)).background(accent))
            Text(title, modifier = if (onSeeAll == null) Modifier else Modifier.weight(1f),
                color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
            if (onSeeAll != null) Text("Ver tudo",
                Modifier.focusHalo(Radius.Small).clickable(onClickLabel = "Ver tudo em $title", onClick = onSeeAll).phoneTextTarget(),
                color = SW.VioletSoft, style = MaterialTheme.typography.labelLarge)
        }
        // Na TV, voltar a uma fileira pelo D-pad devolve o foco ao último
        // cartão dela, não ao que estiver mais perto na vertical.
        val tv = LocalFormFactor.current == FormFactor.TV
        val row = rememberLazyListState()
        KeepRowAtStart(row, itemKey(groups.first()), rowFocus)
        val guide = remember(groups, loadGuide) { mutableStateOf(emptyMap<String, GuideEntry>()) }
        if (tv && loadGuide != null) LaunchedEffect(row, groups, loadGuide) {
            // Uma janela por lote, sem recompor por pixel nem abrir uma conexão por cartão.
            snapshotFlow { row.firstVisibleItemIndex / 6 }.collectLatest { page ->
                kotlinx.coroutines.delay(250)
                val start = (page * 6).coerceAtMost(groups.size)
                val window = groups.subList(start, minOf(start + 12, groups.size))
                while (true) {
                    guide.value = loadGuide(window)
                    kotlinx.coroutines.delay(60_000)
                }
            }
        }
        TvFocusMargin(18.dp) { CardRow(tv, row) {
            itemsIndexed(groups, key = { _, g -> itemKey(g) }) { index, g ->
                if (onCardShown != null) LaunchedEffect(index, groups.size) { onCardShown(index) }
                PosterCard(
                    group = g,
                    guide = programmes[g.key] ?: guide.value[g.key],
                    guideTime = guideTime,
                    savedProgress = savedProgress[g.key],
                    categoryTitle = categoryTitle,
                    isFavorite = isCardFavorite?.invoke(g) ?: isFavorite(g.primary.id),
                    onClick = onClick,
                    onToggleFavorite = onToggleFavorite,
                )
            }
            if (loadingMore) items(3, key = { "loading-more-$it" }) { PosterPlaceholder() }
        } }
    }
}

/** Lugar de um cartão que ainda vai chegar: só o brilho, sem foco nem clique. */
@Composable
private fun PosterPlaceholder(modifier: Modifier = Modifier) {
    val tv = LocalFormFactor.current == FormFactor.TV
    Box(modifier.width(if (tv) POSTER_W_TV else POSTER_W).height(96.dp).clip(RoundedCornerShape(Radius.Card.dp)).shimmer())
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
    /** Coração pelo card inteiro (todos os favoritos do canal), em vez da fonte principal. */
    isCardFavorite: ((ChannelGroup) -> Boolean)? = null,
    /** Categoria paginada: avisa a posição do último cartão da linha que entrou na tela. */
    onCardShown: ((Int) -> Unit)? = null,
    /** Há mais cartões chegando: uma linha de marcadores sem foco no fim. */
    loadingMore: Boolean = false,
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
    itemsIndexed(
        groups.chunked(columns),
        key = { _, rowItems -> "$keyPrefix-row-${rowItems.first().key}" },
    ) { rowIndex, rowItems ->
        if (onCardShown != null) {
            val last = rowIndex * columns + rowItems.size - 1
            LaunchedEffect(last, groups.size) { onCardShown(last) }
        }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(Space.dp12),
        ) {
            rowItems.forEach { g ->
                Box(Modifier.weight(1f), contentAlignment = Alignment.TopCenter) {
                    PosterCard(
                        group = g,
                        isFavorite = isCardFavorite?.invoke(g) ?: isFavorite(g.primary.id),
                        onClick = onClick,
                        onToggleFavorite = onToggleFavorite,
                        // Ocupa a célula: com a largura da fileira, o cartão
                        // ficava solto no meio e fora da linha do título.
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
            repeat(columns - rowItems.size) { Spacer(Modifier.weight(1f)) }
        }
    }
    if (loadingMore) item(key = "$keyPrefix-loading-more") {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(Space.dp12),
        ) {
            repeat(columns) {
                Box(Modifier.weight(1f), contentAlignment = Alignment.TopCenter) { PosterPlaceholder(Modifier.fillMaxWidth()) }
            }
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
            .padding(horizontal = Space.dp32, vertical = Space.dp56),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(Space.dp12),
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
fun CategoryChip(label: String, count: Int, selected: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    val bg = if (selected) SW.Violet else SW.GlassFill
    Box(
        modifier
            .clip(RoundedCornerShape(Radius.Chip.dp))
            .then(if (selected && !(LocalFormFactor.current == FormFactor.TV && LocalDeviceProfile.current.tier == DeviceTier.LOW)) Modifier.neonGlow(SW.Violet, 10, 0.35f) else Modifier)
            .background(bg, RoundedCornerShape(Radius.Chip.dp))
            .then(if (selected) Modifier else Modifier.glassSurface(Radius.Chip))
            .focusHalo(Radius.Chip)
            .semantics { this.selected = selected }
            .clickable { haptic(); onClick() }
            .phoneTextTarget()
            .padding(horizontal = Space.dp12, vertical = 7.dp),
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
                    color = if (selected) SW.SelectedCount else SW.TextFaint,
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
            horizontalArrangement = Arrangement.spacedBy(Space.dp12),
            userScrollEnabled = false,
        ) {
            items(5) {
                Column(Modifier.width(if (LocalFormFactor.current == FormFactor.TV) POSTER_W_TV else POSTER_W), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                    Box(Modifier.fillMaxWidth().aspectRatio(ChannelAspect.TOUCH.ratio).clip(RoundedCornerShape(Radius.Card.dp)).shimmer())
                    Box(Modifier.fillMaxWidth(0.8f).height(13.dp).clip(RoundedCornerShape(4.dp)).shimmer())
                    Box(Modifier.fillMaxWidth(0.5f).height(11.dp).clip(RoundedCornerShape(4.dp)).shimmer())
                }
            }
        }
    }
}

@Composable
internal fun VodPoster(item: VodTitle, onOpen: (VodTitle) -> Unit, modifier: Modifier = Modifier) {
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
internal fun PlayerTextButton(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    primary: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    Row(
        modifier
            .clip(RoundedCornerShape(Radius.Chip.dp))
            .then(if (primary) Modifier.background(SW.Violet, RoundedCornerShape(Radius.Chip.dp)) else Modifier.glassSurface(Radius.Chip))
            .focusHalo(Radius.Chip)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Icon(icon, contentDescription = null, tint = Color.White, modifier = Modifier.size(16.dp))
        Text(label, color = Color.White, style = MaterialTheme.typography.labelLarge)
    }
}
