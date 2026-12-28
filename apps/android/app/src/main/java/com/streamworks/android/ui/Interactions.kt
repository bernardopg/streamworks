package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Motion
import com.streamworks.android.ui.theme.Radius
import android.app.ActivityManager
import android.content.Context
import android.os.Build
import android.view.HapticFeedbackConstants
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.gestures.BringIntoViewSpec
import androidx.compose.foundation.gestures.LocalBringIntoViewSpec
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.ui.focus.focusRestorer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.layout.LazyLayoutCacheWindow
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.pullToRefresh
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.ui.Alignment
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Dp
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.scale
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalView

enum class DeviceTier { LOW, MID, HIGH }

data class DeviceProfile(
    val tier: DeviceTier,
    val posterColumns: Int,
    val heroBlurRadius: Int,
    val richBackdrop: Boolean,
    val animationsScale: Float,
)

val LocalDeviceProfile = staticCompositionLocalOf {
    DeviceProfile(DeviceTier.MID, 1, 22, true, 1f)
}

fun resolveDeviceProfile(context: Context, widthDp: Int): DeviceProfile {
    val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
    val totalMemMb = runCatching {
        val mi = ActivityManager.MemoryInfo()
        am?.getMemoryInfo(mi)
        mi.totalMem / (1024 * 1024)
    }.getOrDefault(2048L)
    val lowRam = am?.isLowRamDevice == true
    val cores = Runtime.getRuntime().availableProcessors()

    val tier = when {
        lowRam || totalMemMb < 3072 || cores <= 4 -> DeviceTier.LOW
        totalMemMb >= 6144 && cores >= 8 -> DeviceTier.HIGH
        else -> DeviceTier.MID
    }

    return deviceProfileFor(tier, widthDp)
}

/** A prévia usa as mesmas colunas e reduções de custo do aparelho. */
internal fun deviceProfileFor(tier: DeviceTier, widthDp: Int): DeviceProfile {
    val posterColumns = when {
        widthDp >= 1100 -> 5
        widthDp >= 840 -> 4
        widthDp >= 600 -> 3
        // Celular em pé. Com uma coluna, a categoria virava uma fileira só e o
        // resto da tela ficava vazio, com dezenas de canais escondidos ao lado.
        else -> 2
    }

    return when (tier) {
        DeviceTier.LOW -> DeviceProfile(tier, posterColumns, 0, richBackdrop = false, animationsScale = 0.7f)
        DeviceTier.MID -> DeviceProfile(tier, posterColumns, 24, richBackdrop = true, animationsScale = 1f)
        DeviceTier.HIGH -> DeviceProfile(tier, posterColumns, 36, richBackdrop = true, animationsScale = 1f)
    }
}

@Composable
fun rememberHaptics(): () -> Unit {
    val view = LocalView.current
    return remember(view) {
        {
            val const = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                HapticFeedbackConstants.CONFIRM
            } else {
                HapticFeedbackConstants.KEYBOARD_TAP
            }
            view.performHapticFeedback(const)
        }
    }
}

fun Modifier.pressableScale(
    interaction: MutableInteractionSource,
    pressed: Float = 0.955f,
): Modifier = composed {
    val isPressed by interaction.collectIsPressedAsState()
    val profile = LocalDeviceProfile.current
    val target = if (isPressed) pressed else 1f
    val animated by androidx.compose.animation.core.animateFloatAsState(
        targetValue = target,
        animationSpec = androidx.compose.animation.core.spring(
            dampingRatio = Motion.PressDamping,
            stiffness = Motion.PressStiffness,
        ),
        label = "pressScale",
    )
    val s = 1f - (1f - animated) * profile.animationsScale
    scale(s)
}

/**
 * Contorno do item focado. No celular (teclado, acessibilidade) é um traço
 * violeta discreto; na TV é branco e grosso, porque o D-pad é o único jeito de
 * saber onde se está. `radius` deve ser o mesmo do `clip` do componente: o
 * `border` desenha por dentro dos limites e acompanha os cantos.
 */
fun Modifier.focusHalo(radius: Int = Radius.Card, clip: Boolean = true): Modifier = composed {
    val focused = remember { mutableStateOf(false) }
    val tv = LocalFormFactor.current == FormFactor.TV
    // Dentro de um OverlayFocusHost, o item lembra que foi o último focado,
    // para o foco voltar a ele quando a ficha ou o player fecharem.
    val memory = LocalFocusMemory.current
    val requester = remember { FocusRequester() }
    (if (memory != null) Modifier.focusRequester(requester) else Modifier)
        .onFocusChanged {
            focused.value = it.isFocused
            if (memory != null) {
                if (it.isFocused) {
                    memory.last = requester
                    memory.focused = requester
                } else if (memory.focused === requester) {
                    memory.focused = null
                }
            }
        }
        .then(
            if (tv) Modifier.drawWithCache {
                val stroke = 3.dp.toPx()
                val inset = stroke / 2
                val radiusPx = radius.dp.toPx()
                // O realce do `clickable` é retangular: sem o recorte, sobram
                // cantos cinza fora do contorno arredondado. Só o item com foco
                // paga por ele, e quem não tem realce (`indication = null`) dispensa.
                val shape = androidx.compose.ui.graphics.Path().apply {
                    addRoundRect(
                        androidx.compose.ui.geometry.RoundRect(
                            0f, 0f, size.width, size.height,
                            androidx.compose.ui.geometry.CornerRadius(radiusPx),
                        ),
                    )
                }
                onDrawWithContent {
                    if (!focused.value) {
                        drawContent()
                        return@onDrawWithContent
                    }
                    if (clip) clipPath(shape) { this@onDrawWithContent.drawContent() } else drawContent()
                    drawRoundRect(
                        color = androidx.compose.ui.graphics.Color.White,
                        topLeft = androidx.compose.ui.geometry.Offset(inset, inset),
                        size = androidx.compose.ui.geometry.Size(size.width - stroke, size.height - stroke),
                        cornerRadius = androidx.compose.ui.geometry.CornerRadius((radiusPx - inset).coerceAtLeast(0f)),
                        style = androidx.compose.ui.graphics.drawscope.Stroke(stroke),
                    )
                }
            } else if (focused.value) Modifier.border(1.5.dp, SW.VioletSoft, RoundedCornerShape(radius.dp))
            else Modifier,
        )
}

/**
 * Rolagem que segue o foco na TV. O padrão rola só até o item caber: o cartão
 * focado encostava na borda, em cima do trilho lateral, e o título da fileira
 * saía da tela. Aqui sobra [before] antes do item e [after] depois dele.
 *
 * O Compose só troca essa rolagem em aparelho que declara `leanback`, e a caixa
 * de referência não declara.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun TvFocusMargin(before: Dp, after: Dp = before, content: @Composable () -> Unit) {
    if (LocalFormFactor.current != FormFactor.TV) return content()
    val density = LocalDensity.current
    val spec = remember(density, before, after) {
        val beforePx = with(density) { before.toPx() }
        val afterPx = with(density) { after.toPx() }
        object : BringIntoViewSpec {
            override fun calculateScrollDistance(offset: Float, size: Float, containerSize: Float) =
                focusScroll(offset, size, containerSize, beforePx, afterPx)
        }
    }
    CompositionLocalProvider(LocalBringIntoViewSpec provides spec, content = content)
}

/** Quanto rolar para o item caber com folga antes e depois; se não couber, o começo dele vence. */
internal fun focusScroll(offset: Float, size: Float, container: Float, before: Float, after: Float): Float {
    val toStart = offset - before
    val toEnd = offset + size + after - container
    return when {
        toStart < 0f -> toStart
        toEnd > 0f -> minOf(toEnd, toStart)
        else -> 0f
    }
}

/**
 * Fileiras e cartões vizinhos prontos antes da tecla. Na caixa de TV montar uma
 * fileira leva perto de 90 ms e um cartão, 20 ms; feito só quando aparecem,
 * trava o passo do foco.
 */
private val TvRowsCache = LazyLayoutCacheWindow(
    aheadFraction = 0.6f, behindFraction = 0.6f, isNonScrollCachingEnabled = true,
)
private val TvCardsCache = LazyLayoutCacheWindow(
    aheadFraction = 0.35f, behindFraction = 0.35f, isNonScrollCachingEnabled = true,
)

/** Se o foco está dentro da fileira. Fora do estado do Compose: ninguém recompõe por ele. */
internal class RowFocus { var inside = false }

/**
 * Mantém no começo a fileira que já estava no começo quando a ordem muda.
 *
 * A lista segue a chave do primeiro cartão visível. Em "Esportes a seguir" esse
 * cartão vai para o fim quando o programa dele começa, e a rolagem ia junto
 * (ATV-26). Fileira que a pessoa rolou, ou com o foco dentro, não se move.
 */
@Composable
internal fun KeepRowAtStart(row: LazyListState, firstKey: Any, focus: RowFocus) {
    val shown = remember(row) { arrayOf(firstKey) }
    SideEffect {
        if (shown[0] == firstKey) return@SideEffect
        shown[0] = firstKey
        // Antes da medição: a posição ainda é a da ordem antiga.
        if (row.firstVisibleItemIndex == 0 && row.firstVisibleItemScrollOffset == 0 && !focus.inside) {
            row.requestScrollToItem(0)
        }
    }
}

/** Cartões de uma fileira; na TV o foco volta ao último cartão usado. */
@Composable
internal fun CardRow(tv: Boolean, state: LazyListState, content: LazyListScope.() -> Unit) {
    val padding = PaddingValues(horizontal = 18.dp)
    val spacing = Arrangement.spacedBy(12.dp)
    if (tv) {
        LazyRow(
            Modifier.focusRestorer(), state, padding,
            horizontalArrangement = spacing, cacheWindow = TvCardsCache, content = content,
        )
    } else {
        LazyRow(state = state, contentPadding = padding, horizontalArrangement = spacing, content = content)
    }
}

@Composable
internal fun CatalogList(tv: Boolean, modifier: Modifier, state: LazyListState, content: LazyListScope.() -> Unit) {
    val padding = PaddingValues(bottom = 28.dp)
    val spacing = Arrangement.spacedBy(22.dp)
    if (tv) {
        LazyColumn(modifier, state, padding, verticalArrangement = spacing, cacheWindow = TvRowsCache, content = content)
    } else {
        LazyColumn(modifier, state, padding, verticalArrangement = spacing, content = content)
    }
}

/**
 * Atualizar puxando a lista só existe com toque. Na TV a rolagem do foco que
 * passa do topo contava como puxão e deixava o indicador parado pela metade.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun RefreshBox(refreshing: Boolean, onRefresh: () -> Unit, tv: Boolean, showIndicator: Boolean = true, content: @Composable () -> Unit) {
    val state = rememberPullToRefreshState()
    Box(Modifier.fillMaxSize().pullToRefresh(refreshing, state, enabled = !tv, onRefresh = onRefresh)) {
        content()
        if (showIndicator && (!tv || refreshing)) {
            PullToRefreshDefaults.Indicator(state, refreshing, Modifier.align(Alignment.TopCenter))
        }
    }
}

@Composable
internal fun Modifier.tvFocusHalo(radius: Int): Modifier =
    if (LocalFormFactor.current == FormFactor.TV) focusHalo(radius) else this

/**
 * Emite `PressInteraction` para `interaction` ao tocar, **sem** tornar o
 * componente focável nem clicável. Serve para contêineres que só precisam
 * saber se estão sendo tocados (pausar um carrossel): um
 * `clickable(indication = null) {}` vazio vira alvo de foco no D-pad, sem
 * destaque e sem ação.
 */
fun Modifier.pressTracking(interaction: MutableInteractionSource): Modifier =
    pointerInput(interaction) {
        detectTapGestures(
            onPress = { offset ->
                val press = PressInteraction.Press(offset)
                interaction.emit(press)
                val released = tryAwaitRelease()
                interaction.emit(if (released) PressInteraction.Release(press) else PressInteraction.Cancel(press))
            },
        )
    }
