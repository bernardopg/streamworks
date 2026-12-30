package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import android.app.Activity
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.imePadding
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.semantics.inputText
import androidx.compose.ui.semantics.password
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.semantics.toggleableState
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
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.runtime.key
import androidx.compose.runtime.retain.retain
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.snapshotFlow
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
// ---- Sync / boot screen --------------------------------------------------

@Composable
fun SyncScreen(
    progress: SyncProgress,
    onRetry: () -> Unit,
    controlRoomUrl: String = "",
    tokenConfigured: Boolean = false,
    endpointError: String? = null,
    onSaveEndpoint: (String, Boolean, String) -> Unit = { _, _, _ -> },
    onClearEndpoint: () -> Unit = {},
    /** O catálogo já está pronto e só espera o formulário de conexão fechar. */
    ready: Boolean = false,
    onFormOpen: (Boolean) -> Unit = {},
) {
    Column(
        Modifier.fillMaxSize().safeAreaPadding().imePadding().verticalScroll(rememberScrollState()).padding(Space.dp32),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // Mesmo logo do Hub, com o glow violeta da marca.
        BrandMark(72.dp, Modifier.neonGlow(SW.Violet, 20, 0.45f))
        Spacer(Modifier.height(20.dp))
        Text("StreamWorks", color = SW.TextPrimary, style = MaterialTheme.typography.headlineLarge)
        Text(
            if (ready) "Catálogo pronto. Volte para assistir ou conecte um servidor." else "Montando catálogo no dispositivo",
            color = SW.VioletSoft,
            style = MaterialTheme.typography.bodyMedium,
        )
        Spacer(Modifier.height(28.dp))

        if (progress.phase == SyncPhase.ERROR) {
            Box(
                Modifier
                    .clip(RoundedCornerShape(Radius.Card.dp))
                    .background(SW.Rose.copy(alpha = 0.10f), RoundedCornerShape(Radius.Card.dp))
                    .padding(horizontal = Space.dp16, vertical = Space.dp12),
            ) {
                Text(
                    if (progress.serverUnavailable) "Servidor indisponível. Confira a conexão." else progress.error ?: "Falha ao sincronizar",
                    color = SW.Rose,
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
            Spacer(Modifier.height(16.dp))
            Row(
                Modifier
                    .clip(RoundedCornerShape(13.dp))
                    .neonGlow(SW.Violet, 13, 0.4f)
                    .background(SW.Violet, RoundedCornerShape(13.dp))
                    .focusHalo(13)
                    .clickable(onClick = onRetry).phoneTarget()
                    .padding(horizontal = 22.dp, vertical = Space.dp12),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(Space.dp8),
            ) {
                Icon(Icons.Filled.Refresh, contentDescription = null, tint = Color.White, modifier = Modifier.size(18.dp))
                Text("Tentar de novo", color = Color.White, style = MaterialTheme.typography.labelLarge)
            }
        } else if (!ready) {
            ProgressBar(progress)
        }

        Spacer(Modifier.height(28.dp))
        ControlRoomPanel(
            url = controlRoomUrl,
            tokenConfigured = tokenConfigured,
            error = endpointError,
            onSave = onSaveEndpoint,
            onClear = onClearEndpoint,
            onFormOpen = onFormOpen,
        )
    }
}

/**
 * M2-ENDPOINT: configuração do Control Room em runtime.
 *
 * Fica na tela de sincronização de propósito — é onde o usuário decide de onde
 * vem o catálogo, e onde ele chega quando a conexão falha.
 */
@Composable
internal fun ControlRoomPanel(
    url: String,
    tokenConfigured: Boolean,
    error: String?,
    onSave: (String, Boolean, String) -> Unit,
    onClear: () -> Unit,
    initiallyExpanded: Boolean = false,
    onFormOpen: ((Boolean) -> Unit)? = null,
) {
    var expanded by rememberSaveable(initiallyExpanded) { mutableStateOf(initiallyExpanded) }
    if (onFormOpen != null) {
        // O servidor foi salvo: o formulário já cumpriu o papel dele.
        val saved = remember { url }
        LaunchedEffect(expanded, url) { onFormOpen(expanded && url == saved) }
        androidx.activity.compose.BackHandler(expanded) { expanded = false }
    }
    // `rememberSaveable(url)` não confere a chave ao restaurar: com outro
    // servidor salvo, a permissão de HTTP do anterior voltava ligada.
    val (draft, cleartext) = key(url) {
        rememberTextFieldState(url) to rememberSaveable { mutableStateOf(url.startsWith("http://")) }
    }
    var allowCleartext by cleartext
    // Sobrevive à rotação em memória, sem serializar o código no Bundle.
    val tokenDraft = retain { TextFieldState() }
    LaunchedEffect(tokenDraft) {
        snapshotFlow { tokenDraft.text }.collect { tokenDraft.undoState.clearHistory() }
    }
    // Formulário fechado não guarda código: ele iria junto no próximo endereço.
    LaunchedEffect(expanded) { if (!expanded) tokenDraft.clearText() }
    fun save() = onSave(draft.text.toString(), allowCleartext, tokenDraft.text.toString())
    val toggle = remember { FocusRequester() }
    if (LocalFormFactor.current == FormFactor.TV && !initiallyExpanded) {
        val input = androidx.compose.ui.platform.LocalInputModeManager.current
        androidx.compose.runtime.LaunchedEffect(Unit) {
            input.requestInputMode(androidx.compose.ui.input.InputMode.Keyboard)
            toggle.requestFocus()
        }
    }
    val connected = url.isNotBlank() // Configuração, não prova de conectividade.

    Row(
        Modifier
            .clip(RoundedCornerShape(Radius.Poster.dp))
            .background(SW.GlassFill, RoundedCornerShape(Radius.Poster.dp))
            .then(if (LocalFormFactor.current == FormFactor.TV) Modifier.fillMaxWidth() else Modifier)
            .focusRequester(toggle)
            .focusHalo(Radius.Poster)
            .clickable { expanded = !expanded }
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp8),
    ) {
        Box(
            Modifier
                .size(8.dp)
                .clip(CircleShape)
                .background(if (connected) SW.VioletSoft else SW.TextMuted),
        )
        Text(
            if (connected) "Servidor salvo · ${hostLabel(url)}" else "Sem servidor · o app monta o catálogo neste aparelho",
            color = SW.TextSecondary,
            style = MaterialTheme.typography.labelLarge,
        )
    }

    AnimatedVisibility(expanded, enter = fadeIn(), exit = fadeOut()) {
        Column(
            Modifier.fillMaxWidth().padding(top = 14.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                "Digite o endereço do servidor, começando com https://, e escolha Conectar. " +
                    "Se o servidor pedir um código de acesso, informe-o abaixo.",
                color = SW.TextMuted,
                style = MaterialTheme.typography.bodySmall,
            )
            Spacer(Modifier.height(12.dp))
            if (LocalFormFactor.current == FormFactor.TV) {
                TvServerField("Endereço do servidor", draft.text.toString()) { draft.setTextAndPlaceCursorAtEnd(it) }
                Spacer(Modifier.height(10.dp))
                TvServerField(
                    if (tokenConfigured) "Código de acesso (deixe em branco para manter)" else "Código de acesso",
                    tokenDraft.text.toString(), secret = true,
                ) { tokenDraft.setTextAndPlaceCursorAtEnd(it) }
            } else {
                BasicTextField(
                    state = draft,
                    inputTransformation = SingleLineInput,
                    lineLimits = TextFieldLineLimits.SingleLine,
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = SW.TextPrimary),
                    cursorBrush = SolidColor(SW.VioletSoft),
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Uri,
                        imeAction = ImeAction.Done,
                    ),
                    onKeyboardAction = { save() },
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(Radius.Chip.dp))
                        .background(SW.appBackground, RoundedCornerShape(Radius.Chip.dp))
                        // Campo focado pelo D-pad precisa aparecer (ATV-11).
                        .focusHalo(Radius.Chip)
                        .padding(horizontal = Space.dp12, vertical = Space.dp12),
                )
                Spacer(Modifier.height(10.dp))
                // `BasicSecureTextField` põe o código em claro na semântica, que
                // serviços de acessibilidade leem; aqui saem só as bolinhas.
                BasicTextField(
                    state = tokenDraft,
                    inputTransformation = SingleLineInput,
                    lineLimits = TextFieldLineLimits.SingleLine,
                    outputTransformation = {
                        // Uma troca por posição preserva o cursor no meio do código.
                        for (i in 0 until length) replace(i, i + 1, "•")
                    },
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = SW.TextPrimary),
                    cursorBrush = SolidColor(SW.VioletSoft),
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Password,
                        imeAction = ImeAction.Done,
                    ),
                    onKeyboardAction = { save() },
                    decorator = { inner ->
                        if (tokenDraft.text.isEmpty()) {
                            Text(
                                if (tokenConfigured) "Código salvo (deixe em branco para manter)"
                                else "Código de acesso (se necessário)",
                                color = SW.TextMuted,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        inner()
                    },
                    modifier = Modifier
                        .semantics {
                            password()
                            inputText = AnnotatedString("")
                        }
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(Radius.Chip.dp))
                        .background(SW.appBackground, RoundedCornerShape(Radius.Chip.dp))
                        // Campo focado pelo D-pad precisa aparecer (ATV-11).
                        .focusHalo(Radius.Chip)
                        .padding(horizontal = Space.dp12, vertical = Space.dp12),
                )
                Spacer(Modifier.height(10.dp))
            }
            Row(
                Modifier
                    .fillMaxWidth()
                    .focusHalo(Radius.Chip)
                    .then(if (LocalFormFactor.current == FormFactor.TV) Modifier.semantics {
                        toggleableState = androidx.compose.ui.state.ToggleableState(allowCleartext)
                    } else Modifier)
                    .clickable { allowCleartext = !allowCleartext }
                    .phoneTarget()
                    // Sem a folga, o halo do D-pad ficava em cima do texto na TV.
                    .padding(horizontal = Space.dp12, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(Space.dp8),
            ) {
                Box(
                    Modifier
                        .size(16.dp)
                        .clip(RoundedCornerShape(4.dp))
                        .background(if (allowCleartext) SW.Violet else SW.GlassFill),
                )
                Text(
                    "Permitir conexão sem proteção só em uma rede de confiança",
                    color = SW.TextMuted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            error?.let {
                Spacer(Modifier.height(10.dp))
                Text(connectionError(it), color = SW.Rose, style = MaterialTheme.typography.bodySmall)
            }
            Spacer(Modifier.height(14.dp))
            val connectFocus = remember { FocusRequester() }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(
                    Modifier
                        .clip(RoundedCornerShape(11.dp))
                        .background(SW.Violet, RoundedCornerShape(11.dp))
                        .focusRequester(connectFocus)
                        .focusHalo(11)
                        .clickable { save() }
                        .phoneTarget()
                        .padding(horizontal = 18.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Conectar", color = Color.White, style = MaterialTheme.typography.labelLarge)
                }
                if (connected) {
                    Row(
                        Modifier
                            .clip(RoundedCornerShape(11.dp))
                            .background(SW.GlassFill, RoundedCornerShape(11.dp))
                            .focusHalo(11)
                            .clickable {
                                // Este botão some: sem passar o foco antes, o
                                // D-pad ficava preso na tela sem nada focado.
                                runCatching { connectFocus.requestFocus() }
                                draft.clearText()
                                tokenDraft.clearText()
                                onClear()
                            }
                            .phoneTarget()
                            .padding(horizontal = 18.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "Usar sem servidor",
                            color = SW.TextSecondary,
                            style = MaterialTheme.typography.labelLarge,
                        )
                    }
                }
            }
        }
    }
}

private fun connectionError(reason: String): String = when {
    reason == "http exige confirmar rede local" ->
        "Use um endereço com https:// ou permita a conexão sem proteção se confiar na rede."
    reason == "credencial na URL não é aceita" ->
        "Retire o usuário e a senha do endereço. Informe o código de acesso no campo separado."
    reason.contains("credencial", ignoreCase = true) || reason.contains("token", ignoreCase = true) ->
        "Não foi possível alterar o acesso. Confira o código e tente de novo."
    else -> "Confira o endereço do servidor. Ele deve começar com https:// ou http://."
}

/** Só host e porta na UI: a URL completa pode ter caminho interno do operador. */
private fun hostLabel(url: String): String =
    runCatching {
        val uri = java.net.URI(url)
        uri.host.orEmpty() + if (uri.port == -1) "" else ":${uri.port}"
    }.getOrElse { "configurado" }.ifBlank { "configurado" }

@Composable
private fun ProgressBar(progress: SyncProgress) {
    if (progress.total > 0) {
        Box(
            Modifier
                .fillMaxWidth()
                .height(8.dp)
                .clip(RoundedCornerShape(5.dp))
                .background(SW.GlassFill),
        ) {
            Box(
                Modifier
                    .fillMaxWidth(progress.fraction.coerceIn(0f, 1f))
                    .height(8.dp)
                    .clip(RoundedCornerShape(5.dp))
                    .background(Brush.horizontalGradient(listOf(SW.Violet, SW.Emerald))),
            )
        }
        Spacer(Modifier.height(12.dp))
        val phaseLabel = if (progress.phase == SyncPhase.BUILDING) "Agrupando canais" else "Baixando fontes"
        Text(
            "$phaseLabel · ${progress.done}/${progress.total}",
            color = SW.TextSecondary,
            style = MaterialTheme.typography.labelLarge,
        )
        Text(
            "ok ${progress.ok}  ·  falhas ${progress.failed}",
            color = SW.TextMuted,
            style = MaterialTheme.typography.labelMedium,
        )
    } else {
        CircularProgressIndicator(color = SW.VioletSoft, strokeWidth = 3.dp, modifier = Modifier.size(34.dp))
        Spacer(Modifier.height(14.dp))
        Text("Preparando…", color = SW.TextMuted, style = MaterialTheme.typography.labelLarge)
    }
}

/**
 * Rótulo do catálogo local quando o servidor falha: "de hoje, 14:05",
 * "de ontem, 09:30" ou "de 02/12, 21:10". O fuso vem do aparelho.
 */
internal fun localCatalogLabel(
    builtAt: Long,
    now: Long = System.currentTimeMillis(),
    zone: java.util.TimeZone = java.util.TimeZone.getDefault(),
): String {
    val built = java.util.Calendar.getInstance(zone).apply { timeInMillis = builtAt }
    val today = java.util.Calendar.getInstance(zone).apply { timeInMillis = now }
    val time = "%02d:%02d".format(built.get(java.util.Calendar.HOUR_OF_DAY), built.get(java.util.Calendar.MINUTE))
    val sameYear = built.get(java.util.Calendar.YEAR) == today.get(java.util.Calendar.YEAR)
    val dayDiff = today.get(java.util.Calendar.DAY_OF_YEAR) - built.get(java.util.Calendar.DAY_OF_YEAR)
    return when {
        sameYear && dayDiff == 0 -> "de hoje, $time"
        sameYear && dayDiff == 1 -> "de ontem, $time"
        else -> "de %02d/%02d, %s".format(
            built.get(java.util.Calendar.DAY_OF_MONTH),
            built.get(java.util.Calendar.MONTH) + 1,
            time,
        )
    }
}

/**
 * Aviso no topo do catálogo quando a última sincronização falhou (ATV-07).
 * Sem ele, o servidor fora do ar só aparecia como um indicador girando.
 */
@Composable
fun SyncErrorBanner(progress: SyncProgress, builtAt: Long, onRetry: () -> Unit) {
    val title = if (progress.serverUnavailable) {
        "Sem servidor · catálogo local ${localCatalogLabel(builtAt)}"
    } else {
        "A atualização falhou · catálogo ${localCatalogLabel(builtAt)}"
    }
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 18.dp)
            .clip(RoundedCornerShape(Radius.Card.dp))
            .background(SW.Rose.copy(alpha = 0.10f), RoundedCornerShape(Radius.Card.dp))
            .padding(start = Space.dp16, end = Space.dp8, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp12),
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge, maxLines = titleLines(2), overflow = TextOverflow.Ellipsis)
            progress.error?.let {
                Text(it, color = SW.Rose, style = MaterialTheme.typography.labelMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
        Row(
            Modifier
                .clip(RoundedCornerShape(11.dp))
                .background(SW.Violet, RoundedCornerShape(11.dp))
                .focusHalo(11)
                .clickable(onClick = onRetry).phoneTarget()
                .padding(horizontal = 14.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(Icons.Filled.Refresh, contentDescription = null, tint = Color.White, modifier = Modifier.size(16.dp))
            Text("Tentar de novo", color = Color.White, style = MaterialTheme.typography.labelLarge)
        }
    }
}
