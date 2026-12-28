package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.Tracks
import com.streamworks.android.catalog.ChannelGroup
import kotlinx.coroutines.delay

/**
 * Os números das fontes do app têm larguras diferentes (o "1" é bem mais
 * estreito): um tempo que muda a cada segundo empurrava o resto da linha.
 */
internal fun TextStyle.tabular(): TextStyle = copy(fontFeatureSettings = "tnum")

// ---- Próximo episódio ----------------------------------------------------

/** O episódio que vem depois do que está no player; [after] é a chave do grupo que toca. */
data class UpNext(val after: String, val title: String, val play: () -> Unit)

/** O cartão aparece nos últimos 20 s, quando em geral já correm os créditos. */
internal const val UP_NEXT_WINDOW_MS = 20_000L

/** Quem pulou para o fim ainda vê o cartão por este tempo, para poder recusar. */
internal const val UP_NEXT_MIN_NOTICE_MS = 8_000L

/** Vinheta e trailer curto não puxam o seguinte antes de acabar. */
private const val UP_NEXT_MIN_DURATION_MS = 120_000L

/**
 * Contagem para o próximo episódio. Fora da tela para ser testada na JVM: o
 * player só informa onde está e o relógio devolve os segundos que faltam, zero
 * na hora de trocar ou `null` quando não há cartão.
 */
internal class UpNextClock {
    private var shownAtMs: Long? = null

    fun tick(nowMs: Long, positionMs: Long, durationMs: Long, ended: Boolean): Int? {
        val left = durationMs - positionMs
        if (!ended && (durationMs < UP_NEXT_MIN_DURATION_MS || left > UP_NEXT_WINDOW_MS)) {
            shownAtMs = null
            return null
        }
        val since = shownAtMs ?: nowMs.also { shownAtMs = it }
        // Quem viu os créditos já passou do aviso mínimo: o fim é a hora da troca.
        val notice = UP_NEXT_MIN_NOTICE_MS - (nowMs - since)
        // Nunca zero antes do fim: a duração anunciada pode sobrar um pouco.
        return if (ended) seconds(notice) else seconds(maxOf(left, notice)).coerceAtLeast(1)
    }

    private fun seconds(ms: Long): Int = ((ms.coerceAtLeast(0) + 999) / 1000).toInt()
}

/** Cartão com a contagem; [videoFocus] recebe o foco de volta quando ele some. */
@Composable
internal fun UpNextPrompt(player: Player, next: UpNext, videoFocus: FocusRequester, modifier: Modifier = Modifier, hidden: Boolean = false) {
    var left by remember(next.after) { mutableStateOf<Int?>(null) }
    var dismissed by remember(next.after) { mutableStateOf(false) }
    val current by rememberUpdatedState(next)
    val keyboard = wantsInitialFocus()
    LaunchedEffect(player, next.after, dismissed) {
        if (dismissed) return@LaunchedEffect
        val clock = UpNextClock()
        while (true) {
            left = clock.tick(
                nowMs = android.os.SystemClock.elapsedRealtime(),
                positionMs = player.currentPosition,
                durationMs = player.duration.takeIf { it != C.TIME_UNSET } ?: 0,
                ended = player.playbackState == Player.STATE_ENDED,
            )
            if (left == 0) {
                // O cartão some com o botão em foco: sem isto as teclas não chegavam ao episódio novo.
                if (keyboard) runCatching { videoFocus.requestFocus() }
                current.play()
                return@LaunchedEffect
            }
            delay(250)
        }
    }
    // Na janelinha do PiP não cabe cartão, mas o episódio seguinte abre do mesmo jeito.
    val visible = left != null && !dismissed && !hidden
    fun dismiss() {
        dismissed = true
        if (keyboard) runCatching { videoFocus.requestFocus() }
    }
    BackHandler(enabled = visible) { dismiss() }
    if (!visible) return
    val action = remember { FocusRequester() }
    LaunchedEffect(Unit) { if (keyboard) requestFocusSoon(action) }
    Column(
        modifier
            .safeAreaPadding()
            .padding(end = Space.dp16, bottom = 84.dp)
            .widthIn(max = 340.dp)
            .clip(RoundedCornerShape(Radius.Card.dp))
            .background(SW.Surface95)
            .padding(Space.dp16)
            .testTag("up-next"),
        verticalArrangement = Arrangement.spacedBy(Space.dp4),
    ) {
        Text(
            if (left == 0) "Abrindo o próximo episódio" else "Próximo episódio em $left s",
            color = SW.VioletSoft,
            style = MaterialTheme.typography.labelLarge.tabular(),
        )
        // Só o título é anunciado: a contagem falaria a cada segundo por cima do vídeo.
        Text(
            next.title, color = Color.White, style = MaterialTheme.typography.titleMedium, maxLines = 2,
            overflow = TextOverflow.Ellipsis, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
        )
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            PlayerTextButton(Icons.Filled.PlayArrow, "Assistir agora", primary = true, modifier = Modifier.focusRequester(action)) {
                dismiss()
                next.play()
            }
            PlayerTextButton(Icons.Filled.Close, "Agora não", primary = false) { dismiss() }
        }
    }
}

/** O nó acabou de entrar na árvore: o foco só pega alguns quadros depois. */
internal suspend fun requestFocusSoon(target: FocusRequester): Boolean {
    repeat(FOCUS_TRAP_FRAMES) {
        withFrameNanos { }
        if (runCatching { target.requestFocus() }.getOrDefault(false)) return true
    }
    return false
}

// ---- Só áudio ------------------------------------------------------------

/** Há som e nenhuma imagem; sem faixa nenhuma o conteúdo ainda está abrindo. */
internal fun isAudioOnly(tracks: Tracks): Boolean =
    tracks.containsType(C.TRACK_TYPE_AUDIO) && !tracks.containsType(C.TRACK_TYPE_VIDEO)

/** Rádio não tem imagem: sem isto a tela ficava preta, sem dizer o que toca. */
@Composable
internal fun AudioOnlyArt(player: Player, group: ChannelGroup) {
    var audioOnly by remember(player) { mutableStateOf(isAudioOnly(player.currentTracks)) }
    DisposableEffect(player) {
        val listener = object : Player.Listener {
            override fun onTracksChanged(tracks: Tracks) { audioOnly = isAudioOnly(tracks) }
        }
        player.addListener(listener)
        onDispose { player.removeListener(listener) }
    }
    if (!audioOnly) return
    // No terço de cima: o meio é do botão de pausar.
    BoxWithConstraints(Modifier.fillMaxSize().testTag("audio-only"), contentAlignment = Alignment.TopCenter) {
        val height = maxHeight
        Column(
            // Os controles e a sessão de mídia já anunciam o nome.
            Modifier.padding(top = height * 0.1f).widthIn(max = 480.dp).clearAndSetSemantics { },
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(Space.dp8),
        ) {
            ChannelLogo(
                logo = group.logo,
                name = group.display_name,
                fallbackKey = group.key,
                modifier = Modifier.size(height * 0.24f).clip(RoundedCornerShape(Radius.Panel.dp)),
                fallbackLogos = group.variants.map { it.logo },
            )
            Text(group.display_name, color = Color.White, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

// ---- Lista de canais -----------------------------------------------------

/**
 * Canais da mesma lista do zapping, ao lado do vídeo, que segue tocando. A
 * lista abre no canal atual; escolher outro troca e fecha.
 */
@Composable
internal fun ChannelListPanel(
    open: Boolean,
    channels: List<ChannelGroup>,
    currentIndex: Int,
    onPick: (ChannelGroup) -> Unit,
    onDismiss: () -> Unit,
    onShown: (Int) -> Unit = {},
) {
    BackHandler(enabled = open, onBack = onDismiss)
    // Tocar fora fecha, como nas outras folhas. Sem véu: o vídeo continua à vista.
    if (open) Box(Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { onDismiss() } })
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.CenterEnd) {
        AnimatedVisibility(
            visible = open,
            enter = slideInHorizontally { it } + fadeIn(),
            exit = slideOutHorizontally { it } + fadeOut(),
        ) {
            val list = rememberLazyListState((currentIndex - 2).coerceAtLeast(0))
            val currentFocus = remember { FocusRequester() }
            val keyboard = wantsInitialFocus()
            val tv = LocalFormFactor.current == FormFactor.TV
            LaunchedEffect(Unit) { if (keyboard) requestFocusSoon(currentFocus) }
            Column(
                Modifier
                    .fillMaxHeight()
                    .width(if (tv) 400.dp else 320.dp)
                    .background(SW.Surface95)
                    // O painel recebe os toques dele: sem isto, tocar entre duas linhas o fechava.
                    .pointerInput(Unit) { detectTapGestures { } }
                    // Só as bordas que tocam a tela têm margem de segurança.
                    .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Vertical + WindowInsetsSides.End))
                    .then(if (tv) Modifier.padding(top = TV_OVERSCAN_VERTICAL, end = TV_OVERSCAN_HORIZONTAL) else Modifier)
                    .focusProperties { onExit = { cancelFocusChange() } }
                    .focusGroup()
                    .testTag("channel-list"),
            ) {
                Text(
                    "Canais", color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge,
                    modifier = Modifier.padding(start = Space.dp16, top = 14.dp, bottom = Space.dp8),
                )
                LazyColumn(state = list, contentPadding = PaddingValues(horizontal = Space.dp8, vertical = Space.dp4)) {
                    itemsIndexed(channels, key = { _, channel -> channel.key }) { index, channel ->
                        LaunchedEffect(index) { onShown(index) }
                        val playing = index == currentIndex
                        ChannelListRow(
                            channel, index + 1, playing,
                            if (playing) Modifier.focusRequester(currentFocus) else Modifier,
                        ) { if (playing) onDismiss() else onPick(channel) }
                    }
                }
            }
        }
    }
}

@Composable
private fun ChannelListRow(channel: ChannelGroup, number: Int, playing: Boolean, modifier: Modifier, onClick: () -> Unit) {
    Row(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(Radius.Chip.dp))
            .then(if (playing) Modifier.background(SW.GlassFillStrong) else Modifier)
            .focusHalo(Radius.Chip)
            .clickable(onClick = onClick)
            .semantics { selected = playing }
            .padding(horizontal = Space.dp8, vertical = Space.dp8),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text("$number", color = SW.TextMuted, style = MaterialTheme.typography.labelLarge.tabular(), modifier = Modifier.widthIn(min = 24.dp))
        ChannelLogo(
            logo = channel.logo,
            name = channel.display_name,
            fallbackKey = channel.key,
            modifier = Modifier.size(36.dp).clip(RoundedCornerShape(Radius.Small.dp)),
            fallbackLogos = channel.variants.map { it.logo },
            imagePadding = PaddingValues(Space.dp4),
        )
        Column(Modifier.weight(1f)) {
            Text(channel.display_name, color = SW.TextPrimary, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (playing) Text("No ar", color = SW.VioletSoft, style = MaterialTheme.typography.labelMedium)
        }
    }
}
