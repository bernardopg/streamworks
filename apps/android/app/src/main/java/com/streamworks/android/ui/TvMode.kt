package com.streamworks.android.ui

import android.app.UiModeManager
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import androidx.compose.foundation.IndicationNodeFactory
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.interaction.FocusInteraction
import androidx.compose.foundation.interaction.InteractionSource
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.ContentDrawScope
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.node.DelegatableNode
import androidx.compose.ui.node.DrawModifierNode
import androidx.compose.ui.node.invalidateDraw
import androidx.compose.ui.platform.LocalInputModeManager
import kotlinx.coroutines.launch

/** Forma de uso do aparelho: muda densidade e entrada (toque ou D-pad). */
enum class FormFactor { PHONE, TV }

val LocalFormFactor = staticCompositionLocalOf { FormFactor.PHONE }

/** Feature que caixas baratas declaram no lugar de `android.software.leanback`. */
const val FEATURE_LEANBACK_ONLY = "android.software.leanback_only"

/**
 * Decide se o aparelho é uma TV. Separado do `Context` para ser testado na JVM.
 *
 * A caixa de referência (Android 7.1.2) reporta `UI_MODE_TYPE_TELEVISION` e
 * `leanback_only`, mas **não** `android.software.leanback`, e ainda declara
 * `touchscreen`: olhar só `FEATURE_LEANBACK` a trataria como celular.
 */
fun isTelevision(uiModeType: Int, hasLeanback: Boolean, hasLeanbackOnly: Boolean): Boolean =
    uiModeType == Configuration.UI_MODE_TYPE_TELEVISION || hasLeanback || hasLeanbackOnly

fun isTelevision(context: Context): Boolean {
    val ui = context.getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager
    val pm = context.packageManager
    return isTelevision(
        uiModeType = ui?.currentModeType ?: Configuration.UI_MODE_TYPE_UNDEFINED,
        hasLeanback = pm.hasSystemFeature(PackageManager.FEATURE_LEANBACK),
        hasLeanbackOnly = pm.hasSystemFeature(FEATURE_LEANBACK_ONLY),
    )
}

fun resolveFormFactor(context: Context): FormFactor =
    if (isTelevision(context)) FormFactor.TV else FormFactor.PHONE

/** Opacidade do véu de foco na TV: forte o bastante sobre `SW.Surface`. */
internal const val TV_FOCUS_VEIL_ALPHA = 0.22f
internal const val TV_PRESS_VEIL_ALPHA = 0.32f

/**
 * Indicação de todo `clickable` na TV. O ripple do Material 3 no foco é um véu
 * quase transparente que some sobre o fundo escuro, e com o D-pad o usuário
 * não vê onde está. Aqui o item focado ganha um véu claro. Ele é desenhado
 * dentro do recorte do próprio componente, então respeita círculos e cantos
 * arredondados sem conhecer a forma; o contorno branco vem do `focusHalo`, que
 * conhece o raio. No celular a indicação padrão não muda.
 */
object TvFocusIndication : IndicationNodeFactory {
    override fun create(interactionSource: InteractionSource): DelegatableNode =
        TvFocusNode(interactionSource)

    override fun equals(other: Any?): Boolean = other === this

    override fun hashCode(): Int = javaClass.hashCode()
}

private class TvFocusNode(private val source: InteractionSource) :
    Modifier.Node(),
    DrawModifierNode {
    private var focused = false
    private var pressed = false

    override fun onAttach() {
        coroutineScope.launch {
            var focusCount = 0
            var pressCount = 0
            source.interactions.collect { interaction ->
                when (interaction) {
                    is FocusInteraction.Focus -> focusCount++
                    is FocusInteraction.Unfocus -> focusCount = (focusCount - 1).coerceAtLeast(0)
                    is PressInteraction.Press -> pressCount++
                    is PressInteraction.Release, is PressInteraction.Cancel ->
                        pressCount = (pressCount - 1).coerceAtLeast(0)
                }
                val nowFocused = focusCount > 0
                val nowPressed = pressCount > 0
                if (nowFocused != focused || nowPressed != pressed) {
                    focused = nowFocused
                    pressed = nowPressed
                    invalidateDraw()
                }
            }
        }
    }

    override fun ContentDrawScope.draw() {
        drawContent()
        val alpha = when {
            pressed -> TV_PRESS_VEIL_ALPHA
            focused -> TV_FOCUS_VEIL_ALPHA
            else -> 0f
        }
        if (alpha > 0f) drawRect(Color.White.copy(alpha = alpha))
    }
}

/**
 * Itens com `focusHalo` dentro de um [OverlayFocusHost] registram aqui o
 * próprio `FocusRequester`: o último que ganhou foco e o que está focado agora.
 */
class FocusMemory {
    var last: FocusRequester? = null
    var focused: FocusRequester? = null
}

val LocalFocusMemory = staticCompositionLocalOf<FocusMemory?> { null }

/** Quadros de espera máxima e de estabilidade ao devolver o foco. */
internal const val FOCUS_RETURN_MAX_FRAMES = 30
internal const val FOCUS_RETURN_STABLE_FRAMES = 3

/**
 * Área que devolve o foco ao item que o tinha quando um overlay abriu.
 *
 * Ficha do canal e player são desenhados por cima do catálogo, na mesma
 * composição. Sem isto, ao fechar o overlay o próximo toque no D-pad
 * recomeçava do topo da tela (no emulador TV, o foco ia para o botão de
 * menu). O que se aprendeu no caminho (2026-12-04):
 *
 * - `focusRestorer` só guarda o filho quando o foco sai por seta, e o
 *   overlay toma o foco com `requestFocus`;
 * - `saveFocusedChild` guarda o filho imediato do grupo, que numa lista lazy
 *   é o contêiner da lista, não o cartão;
 * - quando o overlay sai da árvore, o nó dele que tinha foco chama
 *   `clearFocus()` global no `onDetach`, e o Android devolve o foco a um item
 *   qualquer; itens de `LazyRow` do overlay saem quadros depois e repetem o
 *   `clearFocus()`.
 *
 * Por isso o alvo é guardado no `SideEffect` da composição que abre o overlay
 * (antes de ele pedir o foco) e, ao fechar, o foco é pedido de novo a cada
 * quadro até ficar estável nele por alguns quadros. Só com D-pad/teclado.
 */
@Composable
fun OverlayFocusHost(
    overlayOpen: Boolean,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    val group = remember { FocusRequester() }
    val memory = remember { FocusMemory() }
    val inputMode = LocalInputModeManager.current
    val saved = remember { arrayOfNulls<FocusRequester>(1) }
    val lastSeen = remember { booleanArrayOf(overlayOpen) }
    SideEffect {
        if (overlayOpen && !lastSeen[0]) saved[0] = memory.last
        lastSeen[0] = overlayOpen
    }
    var wasOpen by remember { mutableStateOf(overlayOpen) }
    LaunchedEffect(overlayOpen) {
        if (wasOpen && !overlayOpen && inputMode.inputMode == InputMode.Keyboard) {
            returnFocus(saved[0], memory, group)
        }
        wasOpen = overlayOpen
    }
    CompositionLocalProvider(LocalFocusMemory provides memory) {
        Box(
            modifier
                .focusRequester(group)
                .focusGroup(),
        ) {
            content()
        }
    }
}

private suspend fun returnFocus(target: FocusRequester?, memory: FocusMemory, group: FocusRequester) {
    if (target == null) {
        withFrameNanos { }
        runCatching { group.requestFocus() }
        return
    }
    var stable = 0
    var frames = 0
    while (frames < FOCUS_RETURN_MAX_FRAMES && stable < FOCUS_RETURN_STABLE_FRAMES) {
        withFrameNanos { }
        frames++
        if (memory.focused === target) {
            stable++
            continue
        }
        stable = 0
        // Alvo que saiu da tela (lista rolou, herói trocou): fica o grupo.
        if (runCatching { target.requestFocus() }.getOrDefault(false) != true) {
            runCatching { group.requestFocus() }
            return
        }
    }
}
internal const val TV_EXIT_CONFIRM_MS = 3_000L
