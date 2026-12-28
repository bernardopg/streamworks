package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import android.view.InputDevice
import android.view.KeyEvent
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/**
 * Teclado do próprio app para a TV (ATV-11). Caixas sem o teclado Leanback
 * abrem o teclado de toque do Android (LatinIME), que não se navega pelo
 * D-pad: na caixa MXQ a busca abria e não havia como digitar com o controle.
 * Aqui cada tecla é um alvo com foco; as regras ficam em funções puras.
 */
internal sealed interface TvKey {
    data class Text(val value: String) : TvKey
    data object Space : TvKey
    data object Backspace : TvKey
    data object Clear : TvKey
    data object Shift : TvKey
    data object Symbols : TvKey
}

internal enum class TvKeyboardLayout {
    /** Busca: letras minúsculas, dígitos, espaço, apagar e limpar. */
    SEARCH,
    /** Endereço e token: maiúsculas e página de símbolos. */
    FULL,
}

internal const val TV_KEYBOARD_MAX_LENGTH = 512
private const val SYMBOLS_1 = ":/.-_@?=&%"
private const val SYMBOLS_2 = "+~#!\$*,;'()"

/** Linhas do teclado no estado pedido; a última linha traz as teclas de ação. */
internal fun tvKeyboardRows(layout: TvKeyboardLayout, shifted: Boolean = false, symbols: Boolean = false): List<List<TvKey>> {
    fun chars(text: String) = text.map { TvKey.Text(if (shifted) it.uppercase() else it.toString()) }
    val actions = buildList<TvKey> {
        if (layout == TvKeyboardLayout.FULL) { add(TvKey.Shift); add(TvKey.Symbols) }
        add(TvKey.Space); add(TvKey.Backspace); add(TvKey.Clear)
    }
    if (layout == TvKeyboardLayout.FULL && symbols) {
        return listOf("1234567890".map { TvKey.Text(it.toString()) }, SYMBOLS_1.map { TvKey.Text(it.toString()) }, SYMBOLS_2.map { TvKey.Text(it.toString()) }, actions)
    }
    return listOf("1234567890".map { TvKey.Text(it.toString()) }, chars("qwertyuiop"), chars("asdfghjkl"), chars("zxcvbnm"), actions)
}

/** Texto depois da tecla. `Shift` e `Symbols` só mudam o estado do teclado. */
internal fun applyTvKey(text: String, key: TvKey, maxLength: Int = TV_KEYBOARD_MAX_LENGTH): String = when (key) {
    is TvKey.Text -> if (text.length + key.value.length <= maxLength) text + key.value else text
    // Um espaço no começo ou dois seguidos não ajudam nenhuma busca nem endereço.
    TvKey.Space -> if (text.isEmpty() || text.endsWith(" ") || text.length >= maxLength) text else "$text "
    // Apaga um caractere inteiro, inclusive par substituto (emoji colado antes).
    TvKey.Backspace -> if (text.isEmpty()) text else text.substring(0, text.offsetByCodePoints(text.length, -1))
    TvKey.Clear -> ""
    TvKey.Shift, TvKey.Symbols -> text
}

internal fun tvKeyLabel(key: TvKey, symbols: Boolean): String = when (key) {
    is TvKey.Text -> key.value
    TvKey.Space -> "espaço"
    TvKey.Backspace -> "apagar"
    TvKey.Clear -> "limpar"
    TvKey.Shift -> "Aa"
    TvKey.Symbols -> if (symbols) "abc" else "#+="
}

internal fun tvKeyDescription(key: TvKey, symbols: Boolean): String = when (key) {
    is TvKey.Text -> key.value
    TvKey.Space -> "Espaço"
    TvKey.Backspace -> "Apagar"
    TvKey.Clear -> "Limpar tudo"
    TvKey.Shift -> "Maiúsculas"
    TvKey.Symbols -> if (symbols) "Letras" else "Símbolos"
}

@Composable
internal fun TvKeyboard(
    text: String,
    onTextChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    layout: TvKeyboardLayout = TvKeyboardLayout.SEARCH,
    requestInitialFocus: Boolean = true,
    onSubmit: (() -> Unit)? = null,
) {
    var shifted by remember { mutableStateOf(false) }
    var symbols by remember { mutableStateOf(false) }
    val current by rememberUpdatedState(text)
    val first = remember { FocusRequester() }
    // A primeira tecla só existe depois da composição: o pedido se repete por
    // alguns quadros, como nas outras telas abertas por cima do catálogo.
    LaunchedEffect(requestInitialFocus) {
        if (!requestInitialFocus) return@LaunchedEffect
        repeat(FOCUS_TRAP_FRAMES) {
            androidx.compose.runtime.withFrameNanos { }
            if (runCatching { first.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
        }
    }
    Column(modifier.testTag("tv-keyboard"), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        val rows = remember(layout, shifted, symbols) { tvKeyboardRows(layout, shifted, symbols) }
        rows.forEachIndexed { rowIndex, row ->
            // A página de símbolos tem uma linha a menos. A linha de ações
            // mantém a identidade e o foco no botão que mudou a página.
            androidx.compose.runtime.key(if (rowIndex == rows.lastIndex) -1 else rowIndex) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally)) {
                    row.forEachIndexed { index, key ->
                        val wide = key !is TvKey.Text
                        val active = (key == TvKey.Shift && shifted) || (key == TvKey.Symbols && symbols)
                        Box(
                            Modifier
                                .weight(if (key == TvKey.Space) 3f else if (wide) 1.6f else 1f)
                                .height(40.dp)
                                .then(if (rowIndex == 0 && index == 0) Modifier.focusRequester(first) else Modifier)
                                .clip(RoundedCornerShape(Radius.Chip.dp))
                                .background(if (active) SW.Violet else SW.GlassFill, RoundedCornerShape(Radius.Chip.dp))
                                .focusHalo(Radius.Chip)
                                .semantics { contentDescription = tvKeyDescription(key, symbols) }
                                .clickable {
                                    when (key) {
                                        TvKey.Shift -> shifted = !shifted
                                        TvKey.Symbols -> symbols = !symbols
                                        else -> onTextChange(applyTvKey(current, key))
                                    }
                                },
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(tvKeyLabel(key, symbols), color = SW.TextPrimary, style = if (wide) MaterialTheme.typography.labelLarge else MaterialTheme.typography.titleMedium, maxLines = 1)
                        }
                    }
                    if (rowIndex == rows.lastIndex && onSubmit != null) {
                        Box(
                            Modifier.weight(1.6f).height(40.dp)
                                .background(SW.Violet, RoundedCornerShape(Radius.Chip.dp))
                                .focusHalo(Radius.Chip).clickable(onClick = onSubmit),
                            contentAlignment = Alignment.Center,
                        ) { Text("Buscar", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge) }
                    }
                }
            }
        }
    }
}

/** O token nunca vira texto da árvore de acessibilidade nem estado salvo. */
@Composable
internal fun TvServerField(label: String, value: String, secret: Boolean = false, modifier: Modifier = Modifier, onChange: (String) -> Unit) {
    var editing by remember { mutableStateOf(false) }
    val field = remember { FocusRequester() }
    var returning by remember { mutableStateOf(false) }
    LaunchedEffect(editing) {
        if (editing) returning = true
        else if (returning) {
            androidx.compose.runtime.withFrameNanos { }
            field.requestFocus()
            returning = false
        }
    }
    val visible = if (secret) "•".repeat(value.length) else value
    Text(
        if (visible.isEmpty()) label else "$label · $visible",
        modifier.fillMaxWidth().clip(RoundedCornerShape(Radius.Chip.dp)).background(SW.GlassFill, RoundedCornerShape(Radius.Chip.dp))
            .focusRequester(field).focusHalo(Radius.Chip)
            .clickable { editing = true }.padding(Space.dp12),
        color = SW.TextPrimary, style = MaterialTheme.typography.bodyMedium, maxLines = 1,
    )
    if (editing) {
        // Janela própria: Voltar fecha apenas o teclado, mesmo dentro de Conexões.
        androidx.compose.ui.window.Dialog(
            onDismissRequest = { editing = false },
            properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false),
        ) {
            Column(
                Modifier.fillMaxWidth(0.85f).background(SW.Surface, RoundedCornerShape(Radius.Panel.dp)).padding(Space.dp16),
                verticalArrangement = Arrangement.spacedBy(Space.dp8),
            ) {
                Text(visible.takeLast(60).ifEmpty { label }, color = SW.TextPrimary, maxLines = 1)
                TvKeyboard(value, onChange, layout = TvKeyboardLayout.FULL)
                TvSettingsAction("Concluir") { editing = false }
            }
        }

    }
}

/** Só na árvore da busca. OK do controle continua ativando a tecla em foco. */
internal fun Modifier.tvSearchKeys(text: () -> String, change: (String) -> Unit, submit: () -> Unit) =
    onPreviewKeyEvent { event ->
        val native = event.nativeKeyEvent
        if (native.isCtrlPressed || native.isAltPressed || native.isMetaPressed) return@onPreviewKeyEvent false
        val down = native.action == KeyEvent.ACTION_DOWN
        val key = when (native.keyCode) {
            KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> {
                // Há controles que enviam ENTER como OK.
                if (!native.isFromSource(InputDevice.SOURCE_KEYBOARD) ||
                    native.isFromSource(InputDevice.SOURCE_DPAD) ||
                    native.device?.keyboardType == InputDevice.KEYBOARD_TYPE_NON_ALPHABETIC
                ) return@onPreviewKeyEvent false
                if (down && native.repeatCount == 0) submit()
                return@onPreviewKeyEvent true
            }
            KeyEvent.KEYCODE_DEL -> TvKey.Backspace
            KeyEvent.KEYCODE_SPACE -> TvKey.Space
            else -> {
                val code = native.unicodeChar
                when {
                    Character.isLetterOrDigit(code) -> TvKey.Text(String(Character.toChars(code)))
                    // Algumas caixas entregam o código da tecla sem mapa de caracteres.
                    code == 0 && native.keyCode in KeyEvent.KEYCODE_A..KeyEvent.KEYCODE_Z -> {
                        val letter = 'a' + (native.keyCode - KeyEvent.KEYCODE_A)
                        TvKey.Text(if (native.isShiftPressed) letter.uppercase() else letter.toString())
                    }
                    code == 0 -> TvKey.Text(channelDigit(native.keyCode)?.toString() ?: return@onPreviewKeyEvent false)
                    else -> return@onPreviewKeyEvent false
                }
            }
        }
        if (down) change(applyTvKey(text(), key))
        true
    }
