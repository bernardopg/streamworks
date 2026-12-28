package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import android.app.Activity
import android.content.Context
import android.content.pm.ActivityInfo
import android.media.AudioManager
import android.provider.Settings
import android.view.OrientationEventListener
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.nativeKeyCode
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.foundation.clickable
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.automirrored.filled.VolumeOff
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.BrightnessMedium
import androidx.compose.material.icons.filled.ClosedCaption
import androidx.compose.material.icons.filled.ClosedCaptionDisabled
import androidx.compose.material.icons.filled.Forward10
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PictureInPictureAlt
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Replay10
import androidx.compose.material.icons.filled.ScreenRotation
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.Tracks
import kotlinx.coroutines.delay
import kotlin.math.roundToInt

private const val DOUBLE_TAP_SEEK_MS = 10_000L
// Janela live curta (playlist HLS de ~30 s) não vale uma barra de busca.
private const val LIVE_DVR_MIN_MS = 120_000L
private const val LIVE_EDGE_TOLERANCE_MS = 15_000L

/**
 * Até aqui o botão de legenda passa de uma língua para a outra. Com mais, ele
 * só liga e desliga, e a língua se escolhe nas configurações: um título de
 * addon com 24 legendas pedia 24 toques para desligar.
 */
internal const val MAX_CYCLED_CAPTIONS = 3

internal fun captionGroups(player: Player): List<Tracks.Group> =
    player.currentTracks.groups.filter { it.type == C.TRACK_TYPE_TEXT && it.isSupported }

internal fun captionsOn(player: Player): Boolean =
    captionGroups(player).any { it.isSelected } && C.TRACK_TYPE_TEXT !in player.trackSelectionParameters.disabledTrackTypes

internal fun captionLabel(group: Tracks.Group): String {
    val format = group.getTrackFormat(0)
    return format.label ?: format.language?.ifBlank { null } ?: "Padrão"
}

/** Liga a legenda [group], ou desliga todas com `null`. */
internal fun selectCaption(player: Player, group: Tracks.Group?) {
    val parameters = player.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_TEXT, group == null)
    if (group != null) parameters.setOverrideForType(androidx.media3.common.TrackSelectionOverride(group.mediaTrackGroup, 0))
    player.trackSelectionParameters = parameters.build()
}

/**
 * Controles sobre o vídeo no modelo do app do YouTube: somem sozinhos, um
 * toque mostra/oculta, dois toques nas metades buscam ±10 s. Brilho (esquerda)
 * e volume (direita) são sliders verticais como no app da Netflix, visíveis
 * só junto com os controles: o resto da tela não captura arrasto.
 */
@Composable
internal fun PlayerControls(
    player: Player,
    title: String,
    subtitle: String,
    landscape: Boolean,
    casting: Boolean,
    onClose: () -> Unit,
    onPip: (() -> Unit)?,
    onRotate: () -> Unit,
    onSettings: () -> Unit,
    castButton: @Composable () -> Unit,
    modifier: Modifier = Modifier,
    onZap: ((Int) -> Unit)? = null,
    onInfo: (() -> Unit)? = null,
    onChannels: (() -> Unit)? = null,
    onDigit: ((Int) -> Unit)? = null,
    // O painel e o cartão por cima do vídeo devolvem o foco para cá ao fechar.
    rootFocus: FocusRequester = remember { FocusRequester() },
) {
    // Na TV não há toque: o player inteiro é operado pelas teclas (ATV-06).
    val tv = LocalFormFactor.current == FormFactor.TV
    val inputMode = LocalInputModeManager.current
    val keyMode = tv || inputMode.inputMode == InputMode.Keyboard
    val playFocus = remember { FocusRequester() }
    var rootFocused by remember { mutableStateOf(false) }
    var focusInside by remember { mutableStateOf(false) }
    var focusPlayPending by remember { mutableStateOf(false) }
    var visible by remember { mutableStateOf(true) }
    var stamp by remember { mutableLongStateOf(0L) }
    val poke = { stamp += 1 }
    var playing by remember(player) { mutableStateOf(player.isPlaying) }
    var playWhenReady by remember(player) { mutableStateOf(player.playWhenReady) }
    var tracks by remember(player) { mutableStateOf(player.currentTracks) }
    var buffering by remember(player) { mutableStateOf(player.playbackState == Player.STATE_BUFFERING) }
    var position by remember(player) { mutableLongStateOf(0L) }
    var duration by remember(player) { mutableLongStateOf(0L) }
    var buffered by remember(player) { mutableLongStateOf(0L) }
    var live by remember(player) { mutableStateOf(false) }
    var notice by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    // Legenda em que a volta do botão começou (ADD-06).
    var captionStart by remember(player) { mutableIntStateOf(0) }
    var seekFlash by remember { mutableStateOf<Pair<Boolean, Int>?>(null) }

    DisposableEffect(player) {
        val listener = object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) { playing = isPlaying }
            override fun onPlayWhenReadyChanged(value: Boolean, reason: Int) { playWhenReady = value }
            override fun onTracksChanged(value: Tracks) { tracks = value }
            override fun onPlaybackStateChanged(state: Int) { buffering = state == Player.STATE_BUFFERING }
        }
        player.addListener(listener)
        onDispose { player.removeListener(listener) }
    }
    // Posição só é lida enquanto os controles estão na tela.
    LaunchedEffect(player, visible) {
        while (visible) {
            position = player.currentPosition.coerceAtLeast(0)
            duration = player.duration.takeIf { it != C.TIME_UNSET }?.coerceAtLeast(0) ?: 0
            buffered = player.bufferedPosition.coerceAtLeast(0)
            live = player.isCurrentMediaItemLive
            delay(500)
        }
    }
    LaunchedEffect(visible, stamp, playing) {
        if (visible && playing) {
            delay(if (tv) TV_CONTROLS_AUTO_HIDE_MS else TOUCH_CONTROLS_AUTO_HIDE_MS)
            // O botão focado vai sair da árvore: o foco passa antes ao vídeo,
            // senão ele se perde e as teclas seguintes não chegam ao player.
            // Com o foco na lista de canais ou no cartão do próximo episódio, ele fica lá.
            if (keyMode && focusInside) runCatching { rootFocus.requestFocus() }
            visible = false
        }
    }
    // O botão de play só existe depois que os controles entram na árvore:
    // pedir o foco no mesmo quadro do OK falhava em silêncio (visto na caixa).
    LaunchedEffect(focusPlayPending, visible) {
        if (!focusPlayPending || !visible) return@LaunchedEffect
        repeat(3) {
            androidx.compose.runtime.withFrameNanos { }
            if (runCatching { playFocus.requestFocus() }.getOrDefault(false)) {
                focusPlayPending = false
                return@LaunchedEffect
            }
        }
        focusPlayPending = false
    }
    // O player abre por cima do catálogo, na mesma composição: sem pedir o
    // foco, as setas continuavam andando pelos cartões escondidos atrás.
    LaunchedEffect(Unit) {
        if (keyMode) runCatching { rootFocus.requestFocus() }
    }
    // Voltar com os controles na tela só os esconde; sem eles, o voltar segue
    // para o handler do app, que fecha o player e devolve o foco ao cartão.
    // Na TV o BACK chega aqui pelo roteamento da raiz (StreamworksRoot), e não
    // como "sair do foco" do Compose.
    BackHandler(enabled = tv && visible) {
        runCatching { rootFocus.requestFocus() }
        visible = false
    }
    LaunchedEffect(notice) { if (notice != null) { delay(1600); notice = null } }
    LaunchedEffect(seekFlash) { if (seekFlash != null) { delay(650); seekFlash = null } }

    val seekable = duration > 0 && player.isCommandAvailable(Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM) &&
        (!live || duration >= LIVE_DVR_MIN_MS)
    val textGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_TEXT && it.isSupported }
    val captionsOn = textGroups.any { it.isSelected } &&
        C.TRACK_TYPE_TEXT !in player.trackSelectionParameters.disabledTrackTypes
    val edge = 16.dp

    fun seekBy(delta: Long) {
        val target = (player.currentPosition + delta).coerceIn(0, if (duration > 0) duration else Long.MAX_VALUE)
        player.seekTo(target)
        val previous = seekFlash
        val sameSide = previous != null && previous.first == (delta > 0)
        seekFlash = (delta > 0) to ((if (sameSide) previous!!.second else 0) + (delta / 1000).toInt().let { kotlin.math.abs(it) })
    }

    fun resume() {
        if (player.playbackState == Player.STATE_IDLE) player.prepare()
        if (player.playbackState == Player.STATE_ENDED) player.seekToDefaultPosition()
        player.play()
    }

    fun togglePlay() {
        // Carregando ou reconectando, o botão mostra "Pausar" e tem de pausar.
        if (player.playWhenReady && player.playbackState != Player.STATE_ENDED) player.pause() else resume()
    }

    fun showControls() {
        visible = true
        poke()
        if (keyMode) focusPlayPending = true
    }

    Box(
        modifier
            .fillMaxSize()
            // Qualquer tecla com os controles na tela adia o auto-ocultar.
            .onPreviewKeyEvent { if (visible) poke(); false }
            .onKeyEvent { event ->
                val digit = channelDigit(event.key.nativeKeyCode)
                if (digit != null && onDigit != null) {
                    if (event.type == KeyEventType.KeyDown && event.nativeKeyEvent.repeatCount == 0) onDigit(digit)
                    return@onKeyEvent true
                }
                val action = playerKeyAction(
                    keyCode = event.key.nativeKeyCode,
                    navigating = visible && !rootFocused,
                    seekable = seekable,
                    canZap = onZap != null,
                )
                if (action == PlayerKeyAction.NONE) return@onKeyEvent false
                // A ação dispara no ACTION_DOWN (inclusive nas repetições de
                // tecla segurada); o ACTION_UP correspondente só é consumido.
                if (event.type != KeyEventType.KeyDown) return@onKeyEvent true
                val repeat = event.nativeKeyEvent.repeatCount
                when (action) {
                    PlayerKeyAction.SHOW_CONTROLS -> showControls()
                    PlayerKeyAction.TOGGLE_PLAY -> { togglePlay(); visible = true; poke() }
                    PlayerKeyAction.PLAY -> { if (!player.isPlaying) resume(); poke() }
                    PlayerKeyAction.PAUSE -> { player.pause(); visible = true; poke() }
                    PlayerKeyAction.SEEK_BACK -> seekBy(-seekStepMs(repeat))
                    PlayerKeyAction.SEEK_FORWARD -> seekBy(seekStepMs(repeat))
                    PlayerKeyAction.CHANNEL_NEXT -> if (repeat == 0) onZap?.invoke(1)
                    PlayerKeyAction.CHANNEL_PREVIOUS -> if (repeat == 0) onZap?.invoke(-1)
                    PlayerKeyAction.OPEN_SETTINGS -> if (repeat == 0) { poke(); onSettings() }
                    PlayerKeyAction.OPEN_CHANNELS -> if (repeat == 0) onChannels?.invoke()
                    PlayerKeyAction.OPEN_INFO -> if (repeat == 0) onInfo?.invoke()
                    PlayerKeyAction.NONE -> Unit
                }
                true
            }
            .focusRequester(rootFocus)
            .onFocusChanged { rootFocused = it.isFocused; focusInside = it.hasFocus }
            .focusable()
            .pointerInput(seekable) {
                detectTapGestures(
                    onTap = { visible = !visible; poke() },
                    onDoubleTap = { offset ->
                        if (seekable) seekBy(if (offset.x < size.width / 2f) -DOUBLE_TAP_SEEK_MS else DOUBLE_TAP_SEEK_MS)
                        else { visible = !visible; poke() }
                    },
                )
            },
    ) {
        seekFlash?.let { (forward, seconds) ->
            Box(
                Modifier
                    .align(if (forward) Alignment.CenterEnd else Alignment.CenterStart)
                    .fillMaxHeight()
                    .fillMaxWidth(0.38f)
                    .background(
                        Brush.horizontalGradient(
                            if (forward) listOf(Color.Transparent, Color(0x33FFFFFF)) else listOf(Color(0x33FFFFFF), Color.Transparent),
                        ),
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Text("${if (forward) "+" else "−"}$seconds s", color = Color.White, style = MaterialTheme.typography.titleMedium)
            }
        }

        AnimatedVisibility(visible = visible || !playWhenReady, enter = fadeIn(), exit = fadeOut()) {
            Box(Modifier.fillMaxSize().background(controlsScrim)) {
                // Em paisagem a câmera/notch fica na lateral: os controles respeitam a área segura.
                // Na TV vale a margem de overscan do app (48/27 dp): sem ela o
                // título, o tempo e a barra de progresso ficavam colados na borda
                // e eram cortados em TVs com overscan (caixa MXQ, 2026-12-05).
                Box(
                    Modifier
                        .fillMaxSize()
                        .then(
                            when {
                                tv -> Modifier.safeAreaPadding()
                                landscape -> Modifier.windowInsetsPadding(WindowInsets.safeDrawing)
                                else -> Modifier
                            },
                        ),
                ) {
                    Row(
                        Modifier.align(Alignment.TopStart).readingGroup(-1f).fillMaxWidth().padding(horizontal = Space.dp4, vertical = 2.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        ControlIcon(Icons.Filled.KeyboardArrowDown, "Fechar player", size = 28) { onClose() }
                        Column(Modifier.weight(1f).padding(start = 2.dp)) {
                            if (landscape && !tv) PlayerTitle(title, subtitle)
                        }
                        castButton()
                        ControlIcon(
                            if (captionsOn) Icons.Filled.ClosedCaption else Icons.Filled.ClosedCaptionDisabled,
                            if (captionsOn) "Desativar legendas" else "Ativar legendas",
                            tint = if (textGroups.isEmpty()) Color.White.copy(alpha = 0.45f) else Color.White,
                        ) {
                            poke()
                            if (textGroups.isEmpty()) notice = "Sem legendas nesta fonte"
                            else {
                                // ADD-06: cada toque passa para a próxima língua e, depois da
                                // última, desliga. Ligar começa pela língua escolhida da última vez
                                // (o servidor manda português na frente quando não há escolha).
                                val prefs = com.streamworks.android.data.AddonPreferences(context)
                                val languages = textGroups.map { it.getTrackFormat(0).language.orEmpty() }
                                val current = textGroups.indexOfFirst { it.isSelected }.takeIf { captionsOn && it >= 0 }
                                if (current == null) captionStart = com.streamworks.android.data.captionStart(languages, prefs.subtitleLanguage)
                                val many = languages.size > MAX_CYCLED_CAPTIONS
                                val next = if (many && current != null) null
                                    else com.streamworks.android.data.nextCaption(languages.size, current, captionStart)
                                selectCaption(player, next?.let(textGroups::get))
                                if (next != null) prefs.subtitleLanguage = languages[next]
                                notice = when {
                                    next == null -> "Legendas desativadas"
                                    many -> "Legenda: ${captionLabel(textGroups[next])}. Outras ${textGroups.size - 1} em Configurações"
                                    textGroups.size > 1 -> "Legenda: ${captionLabel(textGroups[next])} (${next + 1} de ${textGroups.size})"
                                    else -> "Legenda: ${captionLabel(textGroups[next])}"
                                }
                            }
                        }
                        ControlIcon(Icons.Filled.Settings, "Configurações do player") { poke(); onSettings() }
                    }

                    Row(
                        Modifier.align(Alignment.Center).readingGroup(),
                        horizontalArrangement = Arrangement.spacedBy(if (landscape) Space.dp56 else 36.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        if (seekable) ControlIcon(Icons.Filled.Replay10, "Voltar 10 segundos", size = if (tv) 36 else 30) { poke(); seekBy(-DOUBLE_TAP_SEEK_MS) }
                        // Carregando: o spinner do player ocupa o centro, como no YouTube, e
                        // o pausar fica dentro dele. Quando o botão saía da árvore, o foco do
                        // controle pulava para "Voltar 10 segundos" (caixa, 2026-12-27).
                        val loading = buffering && playWhenReady
                        Box(
                            Modifier
                                .size(if (landscape) 64.dp else 56.dp)
                                .clip(CircleShape)
                                .background(if (loading) Color.Transparent else Color(0x66000000))
                                .focusRequester(playFocus)
                                .focusHalo(if (landscape) 32 else 28)
                                .clickable(enabled = player.isCommandAvailable(Player.COMMAND_PLAY_PAUSE)) {
                                    poke()
                                    togglePlay()
                                },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                if (playWhenReady) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                                contentDescription = if (playWhenReady) "Pausar" else "Reproduzir",
                                tint = Color.White,
                                modifier = Modifier.size(if (loading) 20.dp else if (landscape) 40.dp else 34.dp),
                            )
                        }
                        if (seekable) ControlIcon(Icons.Filled.Forward10, "Avançar 10 segundos", size = if (tv) 36 else 30) { poke(); seekBy(DOUBLE_TAP_SEEK_MS) }
                    }

                    // Brilho e volume por arrasto não existem no controle remoto:
                    // na TV o volume é o da própria TV e o brilho é do painel.
                    if (!casting && !tv) {
                        // Em pé o vídeo tem perto de 200 dp de altura: os dois ficam
                        // entre os botões do topo e a linha do tempo.
                        val level = if (landscape) Modifier.height(150.dp) else Modifier.offset(y = (-6).dp).height(84.dp)
                        BrightnessLevel(Modifier.align(Alignment.CenterStart).padding(start = edge).then(level), poke)
                        VolumeLevel(Modifier.align(Alignment.CenterEnd).padding(end = edge).then(level), poke)
                    }

                    Column(Modifier.align(Alignment.BottomCenter).readingGroup(1f).fillMaxWidth()) {
                        // Na TV o título fica embaixo: no topo ele caía sobre o placar
                        // e o relógio do jogo e não dava para ler nenhum dos dois.
                        if (tv) Column(Modifier.padding(start = if (live) Space.dp16 else Space.dp12, end = Space.dp12, bottom = Space.dp4)) { PlayerTitle(title, subtitle) }
                        Row(
                            Modifier.fillMaxWidth().padding(start = Space.dp12, end = Space.dp4),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            if (live) {
                                val atEdge = !seekable || duration - position <= LIVE_EDGE_TOLERANCE_MS
                                Row(
                                    Modifier
                                        .clip(RoundedCornerShape(Radius.Badge.dp))
                                        .focusHalo(Radius.Badge)
                                        .phoneTarget().clickable(enabled = !atEdge) { poke(); player.seekToDefaultPosition() }
                                        .padding(horizontal = Space.dp4, vertical = 6.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Box(Modifier.size(8.dp).clip(CircleShape).background(if (atEdge) SW.Rose else Color.White.copy(alpha = 0.5f)))
                                    Text(
                                        "AO VIVO",
                                        color = Color.White.copy(alpha = if (atEdge) 1f else 0.7f),
                                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Bold),
                                    )
                                }
                            } else if (duration > 0) {
                                Text(
                                    "${com.streamworks.android.player.playbackTime(position.coerceAtMost(duration))} / ${com.streamworks.android.player.playbackTime(duration)}",
                                    color = Color.White,
                                    style = MaterialTheme.typography.labelLarge.tabular(),
                                )
                            }
                            Spacer(Modifier.weight(1f))
                            onChannels?.let { ControlIcon(Icons.AutoMirrored.Filled.List, "Lista de canais", size = 22) { it() } }
                            onPip?.let { ControlIcon(Icons.Filled.PictureInPictureAlt, "Picture-in-picture", size = 22) { it() } }
                            // A TV não gira: o botão só confundiria o foco.
                            if (!tv) ControlIcon(Icons.Filled.ScreenRotation, if (landscape) "Girar para retrato" else "Girar para paisagem", size = 22) { poke(); onRotate() }
                        }
                        if (seekable) {
                            SeekBar(position, buffered, duration, Modifier.padding(horizontal = Space.dp12)) { target ->
                                poke()
                                player.seekTo(target)
                                position = target
                            }
                        } else Spacer(Modifier.height(6.dp))
                    }
                }
            }
        }

        notice?.let {
            Box(
                Modifier
                    .align(Alignment.TopCenter)
                    .padding(top = 52.dp)
                    .clip(RoundedCornerShape(Radius.Chip.dp))
                    .background(SW.Surface80)
                    .padding(horizontal = 14.dp, vertical = Space.dp8),
            ) { Text(it, color = Color.White, style = MaterialTheme.typography.labelLarge) }
        }
    }
}

/**
 * Escuro só onde há texto: em cima (título) e embaixo (tempo e barra). O meio
 * fica quase limpo, para a pausa e a busca não apagarem a imagem.
 */
private val controlsScrim = Brush.verticalGradient(
    0f to Color(0xCC000000),
    0.3f to Color(0x4D000000),
    0.65f to Color(0x4D000000),
    1f to Color(0xD9000000),
)

@Composable
private fun PlayerTitle(title: String, subtitle: String) {
    Text(title, color = Color.White, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
    if (subtitle.isNotBlank()) {
        Text(subtitle, color = Color.White.copy(alpha = 0.7f), style = MaterialTheme.typography.labelMedium, maxLines = 1)
    }
}

@Composable
private fun ControlIcon(
    icon: ImageVector,
    label: String,
    size: Int = 24,
    tint: Color = Color.White,
    onClick: () -> Unit,
) {
    val haptic = rememberHaptics()
    Box(
        Modifier.size(if (size > 30) 56.dp else 48.dp).clip(CircleShape).focusHalo(if (size > 30) 28 else 24).clickable { haptic(); onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = label, tint = tint, modifier = Modifier.size(size.dp))
    }
}

/** Barra fina do YouTube: engrossa ao arrastar, pino só durante o gesto. */
@Composable
internal fun SeekBar(position: Long, buffered: Long, duration: Long, modifier: Modifier, onSeek: (Long) -> Unit) {
    var dragging by remember { mutableStateOf(false) }
    var dragFraction by remember { mutableFloatStateOf(0f) }
    val fraction = if (dragging) dragFraction else (position.toFloat() / duration).coerceIn(0f, 1f)
    val bufferedFraction = (buffered.toFloat() / duration).coerceIn(0f, 1f)
    BoxWithConstraints(
        modifier
            .fillMaxWidth()
            // Desenhada com 28 dp: o Compose estende o toque até 48 dp. Com 48 dp de
            // altura real, a linha do tempo subia para cima do brilho e do volume.
            .height(28.dp)
            .semantics {
                contentDescription = "Posição da reprodução"
                progressBarRangeInfo = ProgressBarRangeInfo(fraction, 0f..1f)
                setProgress { target ->
                    onSeek((target.coerceIn(0f, 1f) * duration).toLong())
                    true
                }
            }
            .pointerInput(duration) {
                detectTapGestures { onSeek((it.x / size.width * duration).toLong().coerceIn(0, duration)) }
            }
            .pointerInput(duration) {
                detectHorizontalDragGestures(
                    onDragStart = { dragging = true; dragFraction = (it.x / size.width).coerceIn(0f, 1f) },
                    onDragEnd = { onSeek((dragFraction * duration).toLong()); dragging = false },
                    onDragCancel = { dragging = false },
                ) { change, _ -> dragFraction = (change.position.x / size.width).coerceIn(0f, 1f) }
            },
        contentAlignment = Alignment.CenterStart,
    ) {
        val track = if (dragging) 5.dp else 3.dp
        Box(Modifier.fillMaxWidth().height(track).clip(RoundedCornerShape(2.dp)).background(Color.White.copy(alpha = 0.25f)))
        Box(Modifier.fillMaxWidth(bufferedFraction).height(track).clip(RoundedCornerShape(2.dp)).background(Color.White.copy(alpha = 0.45f)))
        Box(Modifier.fillMaxWidth(fraction).height(track).clip(RoundedCornerShape(2.dp)).background(SW.Violet))
        val thumb = if (dragging) 16.dp else 12.dp
        Box(
            Modifier
                .offset(x = maxWidth * fraction - thumb / 2)
                .size(thumb)
                .clip(CircleShape)
                .background(SW.VioletSoft),
        )
    }
}

@Composable
private fun BrightnessLevel(modifier: Modifier, poke: () -> Unit) {
    val context = LocalContext.current
    val activity = context as? Activity ?: return
    var level by remember {
        val window = activity.window.attributes.screenBrightness
        val system = runCatching {
            Settings.System.getInt(context.contentResolver, Settings.System.SCREEN_BRIGHTNESS) / 255f
        }.getOrDefault(0.5f)
        mutableFloatStateOf(if (window >= 0f) window else system)
    }
    VerticalLevel(level, Icons.Filled.BrightnessMedium, "Brilho", modifier) { value ->
        poke()
        level = value.coerceIn(0.02f, 1f)
        val attributes = activity.window.attributes
        attributes.screenBrightness = level
        activity.window.attributes = attributes
    }
}

@Composable
private fun VolumeLevel(modifier: Modifier, poke: () -> Unit) {
    val context = LocalContext.current
    val audio = remember(context) { context.getSystemService(Context.AUDIO_SERVICE) as AudioManager }
    val max = remember(audio) { audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1) }
    var level by remember { mutableIntStateOf(audio.getStreamVolume(AudioManager.STREAM_MUSIC)) }
    VerticalLevel(
        level / max.toFloat(),
        if (level == 0) Icons.AutoMirrored.Filled.VolumeOff else Icons.AutoMirrored.Filled.VolumeUp,
        "Volume",
        modifier,
    ) { value ->
        poke()
        level = (value * max).roundToInt().coerceIn(0, max)
        audio.setStreamVolume(AudioManager.STREAM_MUSIC, level, 0)
    }
}

/** Slider vertical fino da Netflix: arraste ou toque na trilha. */
@Composable
private fun VerticalLevel(
    value: Float,
    icon: ImageVector,
    label: String,
    modifier: Modifier,
    onChange: (Float) -> Unit,
) {
    Column(
        modifier.width(48.dp).semantics {
            contentDescription = label
            progressBarRangeInfo = ProgressBarRangeInfo(value.coerceIn(0f, 1f), 0f..1f)
            setProgress { target -> onChange(target.coerceIn(0f, 1f)); true }
        },
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(Space.dp8),
    ) {
        BoxWithConstraints(
            Modifier
                .weight(1f)
                .width(48.dp)
                .pointerInput(Unit) {
                    detectTapGestures { onChange(1f - it.y / size.height) }
                }
                .pointerInput(Unit) {
                    detectVerticalDragGestures { change, _ ->
                        change.consume()
                        onChange((1f - change.position.y / size.height).coerceIn(0f, 1f))
                    }
                },
            contentAlignment = Alignment.BottomCenter,
        ) {
            Box(Modifier.width(4.dp).fillMaxHeight().clip(RoundedCornerShape(2.dp)).background(Color.White.copy(alpha = 0.3f)))
            Box(Modifier.width(4.dp).fillMaxHeight(value.coerceIn(0f, 1f)).clip(RoundedCornerShape(2.dp)).background(SW.VioletSoft))
            Box(
                Modifier
                    .offset(y = -(maxHeight * value.coerceIn(0f, 1f)) + 6.dp)
                    .size(12.dp)
                    .clip(CircleShape)
                    .background(Color.White),
            )
        }
        Icon(icon, contentDescription = null, tint = Color.White, modifier = Modifier.size(20.dp))
    }
}

/**
 * Gira como o botão de tela cheia do YouTube: força a orientação oposta e
 * devolve o controle ao sensor quando o aparelho chega fisicamente nela,
 * para a rotação automática continuar valendo depois.
 */
internal class RotationController(private val activity: Activity) {
    private var listener: OrientationEventListener? = null

    fun toggle(landscape: Boolean) {
        activity.requestedOrientation = if (landscape) ActivityInfo.SCREEN_ORIENTATION_USER_PORTRAIT
        else ActivityInfo.SCREEN_ORIENTATION_USER_LANDSCAPE
        listener?.disable()
        listener = object : OrientationEventListener(activity) {
            override fun onOrientationChanged(degrees: Int) {
                if (degrees == ORIENTATION_UNKNOWN) return
                val physicalLandscape = degrees in 60..120 || degrees in 240..300
                val physicalPortrait = degrees <= 20 || degrees >= 340
                if ((!landscape && physicalLandscape) || (landscape && physicalPortrait)) release()
            }
        }.also { if (it.canDetectOrientation()) it.enable() }
    }

    fun release() {
        listener?.disable()
        listener = null
        activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
    }
}

/**
 * Trocar de canal na tela de erro: os controles saem dela, e o canal fora do ar
 * prendia quem assiste até fechar o player. Os botões ficam numa linha só, então
 * cima e baixo continuam livres para o canal, como no vídeo.
 */
internal fun Modifier.errorZapKeys(onZap: ((Int) -> Unit)?): Modifier = if (onZap == null) this else onKeyEvent { event ->
    val step = when (playerKeyAction(event.key.nativeKeyCode, navigating = false, seekable = false, canZap = true)) {
        PlayerKeyAction.CHANNEL_NEXT -> 1
        PlayerKeyAction.CHANNEL_PREVIOUS -> -1
        else -> return@onKeyEvent false
    }
    if (event.type == KeyEventType.KeyDown && event.nativeKeyEvent.repeatCount == 0) onZap(step)
    true
}
