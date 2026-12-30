package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.focusGroup
import com.streamworks.android.data.GuideInfo
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalInputModeManager
import android.app.Activity
import android.content.res.Configuration
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.BugReport
import androidx.compose.material.icons.filled.Check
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
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.withFrameNanos
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.testTag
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
import com.streamworks.android.catalog.groupName
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.player.CaptionSize
import com.streamworks.android.player.PipState
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.PlayerState
import androidx.media3.common.Player
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController
import kotlinx.coroutines.launch

private const val PLAYBACK_BUFFER_TIMEOUT_MS = 18_000L

/** Prazo da fonte reserva quando o canal já estava no ar: a próxima vale mais que a espera. */
private const val LIVE_SWITCH_TIMEOUT_MS = 10_000L
private const val TIMEOUT_STEP_MS = 250L

/** Espera até dizer qual fonte está abrindo: antes disso o aviso só piscaria. */
private const val OPENING_LABEL_DELAY_MS = 3_000L

/** Tempo entre o último algarismo do controle e a troca de canal. */
internal const val CHANNEL_NUMBER_DELAY_MS = 1_800L
private const val CHANNEL_NUMBER_MAX_DIGITS = 5

/** Próxima fonte na queda automática: mesma edição e qualidade primeiro. */
internal fun nextVariantUrl(group: ChannelGroup, currentUrl: String): String? =
    SourceChoice.next(group, currentUrl)?.url

/** Trocas automáticas de fonte num filme, como no Hub: cada uma pode custar 18 segundos. */
private const val MAX_AUTO_TITLE_FALLBACKS = 3

/** Fonte que o player abre sozinho; num filme, para depois de [tried] trocas e deixa a escolha com quem assiste. */
internal fun autoNextUrl(group: ChannelGroup, currentUrl: String, tried: Int): String? =
    if (isResumableTitle(group) && !group.allVodSourcesFailed && tried >= MAX_AUTO_TITLE_FALLBACKS) null else nextVariantUrl(group, currentUrl)

/** Filme, episódio ou título de addon: tem começo e fim, e retoma de onde parou. */
private fun isResumableTitle(group: ChannelGroup): Boolean =
    SourceChoice.isTitle(group) || group.key.startsWith(com.streamworks.android.data.ADDON_ID_PREFIX)

/** O que o player está tentando abrir; vazio quando há uma fonte só, porque não há o que contar. */
internal fun openingLabel(group: ChannelGroup, currentUrl: String): String {
    val sources = SourceChoice.playable(group)
    val index = sources.indexOfFirst { it.url == currentUrl }
    return if (sources.size < 2 || index < 0) "" else "Abrindo a fonte ${index + 1} de ${sources.size}…"
}

private const val TICKET_RENEW_REST_MS = 60_000L

internal fun renewsTicket(last: Long?, now: Long, advanced: Boolean): Boolean =
    last == null || (advanced && now - last >= TICKET_RENEW_REST_MS)

/** Do centro do vídeo ao texto de carregando: passa do botão de pausar, que tem 64 dp e o halo do foco. */
private val STATUS_BELOW_CENTER = 56.dp

// ---- Player overlay ------------------------------------------------------

@Composable
fun PlayerOverlay(
    controller: PlaybackController,
    group: ChannelGroup,
    isInPip: Boolean = false,
    currentUrl: String,
    reloadToken: Long,
    onPickVariant: (String) -> Unit,
    onRetry: () -> Unit,
    onReportBadSource: (String) -> Unit,
    onClose: () -> Unit,
    relatedGroups: List<ChannelGroup> = emptyList(),
    isRelatedFavorite: (ChannelGroup) -> Boolean = { false },
    onToggleRelatedFavorite: (ChannelGroup) -> Unit = {},
    onPlayRelated: (ChannelGroup) -> Unit = {},
    onZap: ((Int) -> Unit)? = null,
    zapPosition: Pair<Int, Int>? = null,
    loadGuide: (suspend (ChannelGroup) -> GuideInfo)? = null,
    channels: List<ChannelGroup> = emptyList(),
    onChannelShown: (Int) -> Unit = {},
    upNext: UpNext? = null,
) {
    var error by remember(currentUrl, reloadToken) { mutableStateOf<String?>(null) }
    var playerState by remember(currentUrl, reloadToken) { mutableStateOf(PlayerState.BUFFERING) }
    val variant = group.variants.firstOrNull { it.url == currentUrl } ?: group.primary
    val preparing = currentUrl.startsWith(com.streamworks.android.data.ADDON_HANDLE) &&
        group.key.startsWith(com.streamworks.android.data.ADDON_ID_PREFIX)
    val session = if (preparing) androidx.compose.runtime.key(variant.addonSource, currentUrl, reloadToken) {
        prepareAddon(controller, group, variant.addonSource, onPlayRelated, onClose) {
            playerState = PlayerState.ERROR
            error = it
        }
    } else null
    var autoTried by remember(currentUrl, reloadToken) { mutableStateOf(false) }
    var renewedAt by remember(currentUrl) { mutableStateOf<Long?>(null) }
    var advanced by remember(currentUrl, reloadToken) { mutableStateOf(false) }
    var autoTries by remember(group.key) { mutableStateOf(0) }
    if (preparing && session == null && error == null) return
    var showSettings by remember { mutableStateOf(false) }
    val landscape = LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE
    val casting = controller.isCasting
    val haptic = rememberHaptics()
    val view = LocalView.current
    val activity = LocalActivity.current
    val pipContext = LocalContext.current
    val pipSupported = remember(pipContext) { isPipSupported(pipContext) }
    val rotation = remember(activity) { activity?.let { RotationController(it) } }
    // Paisagem é a tela cheia: o vídeo ocupa tudo sem precisar de botão.
    val immersive = landscape && !isInPip
    DisposableEffect(activity, immersive) {
        val bars = activity?.window?.let { WindowCompat.getInsetsController(it, view) }
        if (immersive) {
            bars?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            bars?.hide(WindowInsetsCompat.Type.systemBars())
        }
        onDispose { if (immersive) bars?.show(WindowInsetsCompat.Type.systemBars()) }
    }
    DisposableEffect(rotation) { onDispose { rotation?.release() } }
    // Como no YouTube, voltar em paisagem sai da tela cheia antes de fechar.
    // Na TV a tela é sempre "paisagem" e não gira: este handler engolia todo
    // voltar e o player só fechava pelo HOME (achado na caixa em 2026-12-04).
    val tv = LocalFormFactor.current == FormFactor.TV
    BackHandler(enabled = immersive && !tv) { rotation?.toggle(landscape = true) }

    // Banner do zapping: nome, logo e posição do canal novo por 3 s.
    var zapBanner by remember { mutableStateOf(false) }
    LaunchedEffect(zapBanner, group.key) {
        if (zapBanner) {
            kotlinx.coroutines.delay(ZAP_BANNER_MS)
            zapBanner = false
        }
    }
    val zap: ((Int) -> Unit)? = onZap?.let { zapTo -> { delta: Int -> zapBanner = true; zapTo(delta) } }

    // Painel do canal (INFO/GUIDE): a tecla alterna; some sozinho e não toma
    // o foco. O guia é pedido a cada abertura, porque "agora" muda com a hora.
    var showInfo by remember { mutableStateOf(false) }
    var guideInfo by remember(group.key) { mutableStateOf<GuideInfo?>(null) }
    var infoNow by remember { mutableStateOf(System.currentTimeMillis() / 1000) }
    LaunchedEffect(showInfo, group.key) {
        if (!showInfo) return@LaunchedEffect
        infoNow = System.currentTimeMillis() / 1000
        guideInfo = null
        guideInfo = loadGuide?.invoke(group) ?: GuideInfo.Unavailable
        kotlinx.coroutines.delay(INFO_PANEL_MS)
        showInfo = false
    }
    BackHandler(enabled = showInfo) { showInfo = false }

    // Número digitado no controle: a posição do canal na lista do zapping.
    var typed by remember { mutableStateOf("") }
    val typedChannel = typed.toIntOrNull()?.let { channels.getOrNull(it - 1) }
    LaunchedEffect(typed) {
        if (typed.isEmpty()) return@LaunchedEffect
        kotlinx.coroutines.delay(CHANNEL_NUMBER_DELAY_MS)
        val target = typedChannel
        typed = ""
        if (target != null && !isSameChannel(target, group)) {
            zapBanner = true
            onPlayRelated(target)
        }
    }

    // Lista de canais (UX-08): a mesma do zapping, ao lado do vídeo.
    var showChannels by remember { mutableStateOf(false) }
    val videoFocus = remember { FocusRequester() }

    // Tela de erro: com o controle, o foco vai direto à ação principal.
    val errorFocus = remember { FocusRequester() }
    val inputMode = LocalInputModeManager.current
    val keyMode = tv || inputMode.inputMode == InputMode.Keyboard

    val nextUrl: String? = remember(currentUrl, group) {
        nextVariantUrl(group, currentUrl)
    }

    // Canal ao vivo que já esteve no ar: a queda troca de fonte sem tela de
    // erro e dá a volta na lista até uma delas voltar.
    val resumable = isResumableTitle(group)
    val failedAt = remember(group.key) { mutableMapOf<String, Long>() }
    var lastOnAirMs by remember(group.key) { mutableStateOf<Long?>(null) }
    // Presa à fonte que caiu: a escolhida à mão durante a espera prevalece.
    var liveSwitch by remember(group.key, currentUrl, reloadToken, casting) { mutableStateOf<LiveFallback?>(null) }
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    val switchScope = rememberCoroutineScope()
    val switchJob = remember { arrayOfNulls<kotlinx.coroutines.Job>(1) }
    DisposableEffect(group.key, currentUrl, reloadToken, casting) { onDispose { switchJob[0]?.cancel() } }
    // Corrotina, e não efeito: com a tela apagada nada se recompõe, e o áudio
    // ficaria mudo até o app voltar.
    fun switchTo(target: LiveFallback) {
        liveSwitch = target
        controller.switchingTo(target.url)
        switchJob[0]?.cancel()
        switchJob[0] = switchScope.launch {
            kotlinx.coroutines.delay(target.delayMs)
            controller.awaitLiveSwitch()
            liveSwitch = null
            val behind = !lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.STARTED)
            if (target.url == (controller.openUrl ?: currentUrl)) onRetry() else onPickVariant(target.url)
            if (behind) controller.openBehindScreen(
                target.url, group.display_name, group.groupName.ifBlank { group.brand },
                group.variants.firstOrNull { it.url == target.url }?.headers.orEmpty(),
            )
        }
    }
    val vodHistory by remember(pipContext) { lazy { VodSourceHistory(pipContext) } }
    // A posição inicial pode ser a retomada. Qualquer seek reinicia a medição.
    LaunchedEffect(group.key, currentUrl, reloadToken, casting, error, controller.activePlayer) {
        if (!SourceChoice.isTitle(group) || casting || error != null) return@LaunchedEffect
        val player = controller.activePlayer
        var start: Long? = null
        val listener = object : Player.Listener {
            override fun onPositionDiscontinuity(
                oldPosition: Player.PositionInfo,
                newPosition: Player.PositionInfo,
                reason: Int,
            ) { start = null }
        }
        player.addListener(listener)
        try {
            while (true) {
                kotlinx.coroutines.delay(500)
                if (!player.isPlaying || controller.openUrl != currentUrl) {
                    start = null
                    continue
                }
                val position = player.currentPosition
                val previous = start
                if (previous != null && position > previous) {
                    vodHistory.advanced(group.key, currentUrl, previous, position)
                    advanced = true
                    break
                }
                start = position
            }
        } finally {
            player.removeListener(listener)
        }
    }
    fun playbackFailed(message: String) {
        // O bilhete vence com o filme pausado ou o app em segundo plano: uma
        // reconexão com bilhete novo antes da queda normal para a reserva. Outra
        // só depois de o vídeo andar, para a fonte ruim não reconectar sem fim.
        val at = android.os.SystemClock.elapsedRealtime()
        if (session != null && variant.addonSource?.ace == false && renewsTicket(renewedAt, at, advanced)) {
            renewedAt = at
            onRetry()
            return
        }
        if (SourceChoice.isTitle(group) && !casting && controller.openUrl == currentUrl) {
            vodHistory.failed(group.key, currentUrl, controller.canAssessVodSource())
        }
        val now = controller.liveNow()
        if (!resumable && !casting && !controller.isRecording) {
            val failed = controller.openUrl ?: currentUrl
            failedAt[failed] = now
            val target = lastOnAirMs?.takeIf { now - it < LIVE_RECOVERY_LIMIT_MS }?.let { liveFallback(group, failed, failedAt, now) }
            if (target != null) {
                playerState = PlayerState.BUFFERING
                switchTo(target)
                return
            }
        }
        error = message
    }
    val currentVariantUrl by rememberUpdatedState(currentUrl)
    val currentGroup by rememberUpdatedState(group)
    DisposableEffect(controller, lifecycle) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, event ->
            if (event == androidx.lifecycle.Lifecycle.Event.ON_START) controller.screenReturned()
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    DisposableEffect(controller, group.key) {
        // Só vídeo estável renova o prazo geral: a fonte que mostra um quadro e
        // cai deixaria o canal reconectando para sempre.
        controller.onLiveDropped = { if (lastOnAirMs == null || it.stable) lastOnAirMs = it.atMs }
        controller.hasFreshSource = {
            val resting = failedAt.filterValues { controller.liveNow() - it < LIVE_SOURCE_REST_MS }.keys
            SourceChoice.nextLive(currentGroup, controller.openUrl ?: currentVariantUrl, resting) != null
        }
        controller.hasAlternativeSource = {
            // Mesmo as que descansam contam: com todas caídas, a volta na lista
            // acha a que voltou antes de insistir um minuto nesta.
            SourceChoice.nextLive(currentGroup, controller.openUrl ?: currentVariantUrl, emptySet()) != null
        }
        onDispose {
            controller.hasAlternativeSource = { false }
            controller.hasFreshSource = { false }
            controller.onLiveDropped = null
        }
    }

    // `nextUrl` entra na chave: as fontes de um filme do histórico chegam do
    // servidor com o player já aberto, às vezes depois da falha.
    LaunchedEffect(error, currentUrl, reloadToken, casting, nextUrl) {
        val automatic = autoNextUrl(group, currentUrl, autoTries)
        if (error != null && !casting && !autoTried && automatic != null) {
            controller.switchingTo(automatic)
            // Filme mostra o motivo antes de trocar; ao vivo, cada segundo é programa perdido.
            kotlinx.coroutines.delay(if (resumable) 1400 else 300)
            autoTried = true
            autoTries += 1
            error = null
            onPickVariant(automatic)
        }
    }

    // Na queda de um canal no ar o prazo é do PlaybackController; pausado, não há prazo.
    val recovering = controller.isRecovering || controller.isWaitingForPlay
    LaunchedEffect(currentUrl, reloadToken, playerState, casting, recovering, liveSwitch) {
        if (playerState != PlayerState.BUFFERING || controller.isCasting || recovering || liveSwitch != null) return@LaunchedEffect
        val timeoutMs = if (lastOnAirMs != null && !controller.liveHasPlayed) LIVE_SWITCH_TIMEOUT_MS else PLAYBACK_BUFFER_TIMEOUT_MS
        // Pausado, o prazo não corre: a outra fonte começaria a tocar sozinha.
        var left = timeoutMs
        while (left > 0) {
            kotlinx.coroutines.delay(TIMEOUT_STEP_MS)
            if (controller.activePlayer.playWhenReady) left -= TIMEOUT_STEP_MS
        }
        if (playerState == PlayerState.BUFFERING && error == null && !controller.isCasting) {
            controller.stopCurrent()
            playerState = PlayerState.ERROR
            DiagnosticsLogger.log(
                "player",
                "buffer_timeout",
                mapOf(
                    "timeout_ms" to timeoutMs.toString(),
                    "url_hash" to currentUrl.hashCode().toString(),
                ),
            )
            playbackFailed("A fonte não iniciou em ${timeoutMs / 1000} segundos. Tente outra fonte.")
        }
    }

    val subtitle = group.groupName.ifBlank { group.brand }
    Box(
        Modifier
            .fillMaxSize()
            .background(if (immersive || isInPip) Color.Black else SW.Ink)
            // O catálogo continua composto atrás do player: o D-pad não sai daqui.
            .focusProperties { onExit = { cancelFocusChange() } }
            .focusGroup(),
    ) {
        Column(Modifier.fillMaxSize()) {
            // Retrato: faixa preta sob a status bar/notch, vídeo 16:9 logo abaixo.
            Box(
                (if (immersive || isInPip) Modifier.fillMaxSize() else Modifier.fillMaxWidth())
                    .background(Color.Black)
                    .then(if (immersive || isInPip) Modifier else Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))),
            ) {
                Box(
                    (if (immersive || isInPip) Modifier.fillMaxSize() else Modifier.fillMaxWidth().aspectRatio(16f / 9f)),
                    contentAlignment = Alignment.Center,
                ) {
                    if (!preparing || session != null) StreamPlayer(
                        session = session,
                        controller = controller,
                        url = currentUrl,
                        title = group.display_name,
                        subtitle = subtitle,
                        reloadToken = reloadToken,
                        headers = variant.headers,
                        subtitles = com.streamworks.android.data.AddonSubtitleStore.forVariant(variant.id),
                        resumePlayback = SourceChoice.isTitle(group) || group.key.startsWith(com.streamworks.android.data.ADDON_ID_PREFIX),
                        // Addon e Cinema: o grupo é o título, o mesmo para todas as fontes.
                        progressKey = group.key.takeIf { SourceChoice.isTitle(group) || it.startsWith(com.streamworks.android.data.ADDON_ID_PREFIX) },
                        // Até a 1.26 o ponto de um filme era guardado pela URL dele.
                        progressAliases = if (SourceChoice.isTitle(group)) group.variants.flatMap { listOf(it.id, it.url) } else emptyList(),
                        onState = {
                            playerState = it
                            if (it != PlayerState.ERROR) error = null
                        },
                        onError = { playbackFailed(it) },
                        modifier = Modifier.fillMaxSize(),
                    )

                    if (!casting && !isInPip) AudioOnlyArt(controller.activePlayer, group)

                    // Só na abertura: numa busca dentro do filme a fonte é a mesma.
                    var opened by remember(currentUrl, reloadToken) { mutableStateOf(false) }
                    var slowOpening by remember(currentUrl, reloadToken) { mutableStateOf(false) }
                    LaunchedEffect(currentUrl, reloadToken, playerState) {
                        if (playerState == PlayerState.PLAYING) opened = true
                        kotlinx.coroutines.delay(OPENING_LABEL_DELAY_MS)
                        slowOpening = true
                    }
                    if (playerState == PlayerState.BUFFERING && error == null && !casting) {
                        // O anel fica no centro exato, em volta do botão de pausar; o texto desce
                        // abaixo dele. Numa coluna, o texto empurrava o anel para cima e ficava
                        // atrás do botão com os controles na tela (caixa, 2026-12-27).
                        CircularProgressIndicator(color = SW.VioletSoft, strokeWidth = 3.dp, modifier = Modifier.size(44.dp))
                        val status = when {
                            recovering || liveSwitch != null || (lastOnAirMs != null && !controller.liveHasPlayed) -> "Reconectando ao vivo…"
                            !opened && (slowOpening || autoTries > 0) && !isInPip -> openingLabel(group, currentUrl)
                            else -> ""
                        }
                        if (status.isNotEmpty()) {
                            Text(status, color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge, modifier = Modifier.offset(y = STATUS_BELOW_CENTER))
                        }
                    }

                    if (casting) {
                        Box(
                            Modifier
                                .align(Alignment.Center)
                                .clip(RoundedCornerShape(Radius.Poster.dp))
                                .background(SW.Surface80)
                                .padding(horizontal = 14.dp, vertical = Space.dp8),
                        ) {
                            Text("Transmitindo na TV", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge)
                        }
                    }

                    if (!isInPip && error == null) {
                        PlayerControls(
                            player = controller.activePlayer,
                            title = group.display_name,
                            subtitle = subtitle,
                            landscape = immersive,
                            casting = casting,
                            onClose = onClose,
                            onPip = if (casting || !pipSupported) null else ({ enterPip(activity) }),
                            onRotate = { rotation?.toggle(landscape) },
                            onSettings = { showSettings = true },
                            castButton = { CastRouteButton() },
                            onZap = zap,
                            onInfo = { showInfo = !showInfo },
                            onChannels = if (channels.size < 2) null else ({ showChannels = true }),
                            onDigit = if (channels.size < 2) null else ({ digit ->
                                typed = (typed + digit).trimStart('0').take(CHANNEL_NUMBER_MAX_DIGITS)
                            }),
                            rootFocus = videoFocus,
                        )
                    }

                    if (typed.isNotEmpty() && !isInPip) ChannelNumberBanner(typed, typedChannel, channels.size, Modifier.align(Alignment.TopStart))
                    else if (zapBanner && !isInPip && !showInfo) ZapBanner(group, zapPosition, Modifier.align(Alignment.TopStart))
                    if (showInfo && !isInPip && error == null) ChannelInfoPanel(
                        group = group,
                        quality = variant.quality,
                        sourceName = SourceChoice.editionName(group, variant),
                        position = zapPosition,
                        guide = guideInfo,
                        nowSeconds = infoNow,
                        modifier = Modifier.align(Alignment.BottomCenter),
                    )

                    if (upNext != null && error == null) UpNextPrompt(
                        controller.activePlayer, upNext, videoFocus,
                        Modifier.align(Alignment.BottomEnd), hidden = isInPip,
                    )

                    error?.let { msg ->
                        LaunchedEffect(msg) {
                            if (keyMode) {
                                // Espera um quadro: os botões entram na árvore agora.
                                androidx.compose.runtime.withFrameNanos { }
                                runCatching { errorFocus.requestFocus() }
                            }
                        }
                        Column(
                            Modifier
                                .fillMaxSize()
                                .background(Color(0xE6000000))
                                .errorZapKeys(zap)
                                .padding(Space.dp20),
                            verticalArrangement = Arrangement.Center,
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            Text("Não foi possível reproduzir", color = SW.Rose, style = MaterialTheme.typography.titleMedium)
                            Spacer(Modifier.height(4.dp))
                            Text(msg, color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                            Spacer(Modifier.height(14.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                PlayerTextButton(
                                    Icons.Filled.Refresh,
                                    "Tentar de novo",
                                    primary = false,
                                    modifier = if (nextUrl == null) Modifier.focusRequester(errorFocus) else Modifier,
                                ) { haptic(); error = null; onRetry() }
                                if (nextUrl != null) PlayerTextButton(
                                    Icons.Filled.PlayArrow,
                                    "Próxima fonte",
                                    primary = true,
                                    modifier = Modifier.focusRequester(errorFocus),
                                ) {
                                    haptic(); error = null; onPickVariant(nextUrl)
                                }
                                PlayerTextButton(Icons.Filled.Close, "Fechar", primary = false) { onClose() }
                            }
                        }
                    }
                }
            }

            if (!immersive && !isInPip) Column(
                Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom))
                    .verticalScroll(rememberScrollState()),
            ) {
                // Título abaixo do vídeo, como no YouTube em retrato.
                Row(
                    Modifier.fillMaxWidth().padding(start = Space.dp16, end = Space.dp8, top = Space.dp12, bottom = Space.dp4),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(group.display_name, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text(
                            listOf(subtitle, SourceChoice.label(group, variant)).filter { it.isNotBlank() }.joinToString("  ·  "),
                            color = SW.TextMuted,
                            style = MaterialTheme.typography.labelMedium,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    PlayerActionPill(PlayerActionIcons.report, "Reportar fonte ruim", tint = SW.Rose) {
                        onReportBadSource(currentUrl)
                        if (nextUrl != null) onPickVariant(nextUrl)
                    }
                }
                controller.castNotice?.let { Text(it, modifier = Modifier.padding(horizontal = Space.dp16), color = SW.Rose, style = MaterialTheme.typography.bodySmall) }
                // Mesma conta do selo do cartão e da ficha (ATV-16).
                if (remember(group) { SourceChoice.playableCount(group) } > 1) {
                    Spacer(Modifier.height(14.dp))
                    SourceSelector(group, variant, Modifier.padding(horizontal = Space.dp16)) { onPickVariant(it.url) }
                }

                // Relacionados preenchem o espaço abaixo do player (browse enquanto assiste).
                if (relatedGroups.isNotEmpty()) {
                    Spacer(Modifier.height(18.dp))
                    SectionLabel("Mais de $subtitle", SW.Emerald)
                    Spacer(Modifier.height(10.dp))
                    LazyRow(
                        contentPadding = PaddingValues(horizontal = Space.dp16),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(relatedGroups, key = { it.key }) { g: ChannelGroup ->
                            PosterCard(
                                group = g,
                                isFavorite = isRelatedFavorite(g),
                                onClick = onPlayRelated,
                                onToggleFavorite = onToggleRelatedFavorite,
                            )
                        }
                    }
                }
                Spacer(Modifier.height(24.dp))
            }
        }

        if (!isInPip && channels.size > 1) ChannelListPanel(
            open = showChannels,
            channels = channels,
            currentIndex = zapPosition?.first ?: -1,
            onPick = { showChannels = false; zapBanner = true; onPlayRelated(it); if (keyMode) runCatching { videoFocus.requestFocus() } },
            onDismiss = { showChannels = false; if (keyMode) runCatching { videoFocus.requestFocus() } },
            onShown = onChannelShown,
        )

        if (showSettings) PlayerSettingsSheet(
            player = controller.activePlayer,
            group = group,
            currentUrl = currentUrl,
            onPickVariant = { showSettings = false; onPickVariant(it) },
            onReport = {
                showSettings = false
                onReportBadSource(currentUrl)
                if (nextUrl != null) onPickVariant(nextUrl)
            },
            onDismiss = { showSettings = false },
        )
    }
}

@Composable
private fun SectionLabel(text: String, accent: Color) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Space.dp16),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp8),
    ) {
        Box(Modifier.size(3.dp, 15.dp).clip(RoundedCornerShape(2.dp)).background(accent))
        Text(text, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
    }
}

@Composable
private fun ZapBanner(group: ChannelGroup, position: Pair<Int, Int>?, modifier: Modifier) {
    Row(
        modifier
            .safeAreaPadding()
            .padding(Space.dp16)
            .clip(RoundedCornerShape(Radius.Card.dp))
            .background(SW.Surface90)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp12),
    ) {
        position?.let { (index, _) ->
            Text("${index + 1}", color = SW.VioletSoft, style = MaterialTheme.typography.headlineSmall)
        }
        ChannelLogo(
            logo = group.logo,
            name = group.display_name,
            fallbackKey = group.key,
            modifier = Modifier.size(44.dp).clip(RoundedCornerShape(Radius.Chip.dp)),
            fallbackLogos = group.variants.map { it.logo },
        )
        Column {
            Text(group.display_name, color = Color.White, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                listOfNotNull(
                    group.country.ifBlank { null }?.let(SourceChoice::editionLabel),
                    group.groupName.ifBlank { null },
                    position?.let { (index, total) -> "${index + 1} de $total" },
                ).joinToString("  ·  "),
                color = SW.TextMuted,
                style = MaterialTheme.typography.labelMedium,
                maxLines = 1,
            )
        }
    }
}

/** Número que está sendo digitado e o canal dessa posição, antes de trocar. */
@Composable
private fun ChannelNumberBanner(typed: String, channel: ChannelGroup?, total: Int, modifier: Modifier) {
    Row(
        modifier
            .safeAreaPadding()
            .padding(Space.dp16)
            .clip(RoundedCornerShape(Radius.Card.dp))
            .background(SW.Surface90)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp12),
    ) {
        Text(typed, color = SW.VioletSoft, style = MaterialTheme.typography.headlineSmall)
        Text(
            channel?.display_name ?: "Esta lista vai até o $total",
            color = if (channel == null) SW.TextSecondary else Color.White,
            style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
    }
}

/** Folha de ajustes da engrenagem: fonte, áudio e denúncia, como no YouTube. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun PlayerSettingsSheet(
    player: androidx.media3.common.Player?,
    group: ChannelGroup,
    currentUrl: String,
    onPickVariant: (String) -> Unit,
    onReport: () -> Unit,
    onDismiss: () -> Unit,
) {
    val audioGroups = player?.currentTracks?.groups.orEmpty()
        .filter { it.type == androidx.media3.common.C.TRACK_TYPE_AUDIO && it.isSupported }
    val tv = LocalFormFactor.current == FormFactor.TV
    androidx.compose.material3.ModalBottomSheet(
        onDismissRequest = onDismiss,
        // Meia folha só se abre arrastando: na TV as linhas de baixo recebiam o
        // foco fora da tela (inspeção na caixa, 2026-12-27).
        sheetState = androidx.compose.material3.rememberModalBottomSheetState(skipPartiallyExpanded = tv),
        containerColor = SW.Surface,
        // Na TV o puxador só roubava o foco da primeira linha (ATV-04).
        dragHandle = if (tv) null else ({ androidx.compose.material3.BottomSheetDefaults.DragHandle() }),
        contentWindowInsets = { WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal) },
    ) {
        // Controle remoto (ATV-04): a folha abre com o foco na qualidade que
        // está tocando; antes o foco ficava atrás dela, no player.
        val initial = remember { FocusRequester() }
        val keyboard = wantsInitialFocus()
        LaunchedEffect(Unit) {
            if (!keyboard) return@LaunchedEffect
            repeat(FOCUS_TRAP_FRAMES) {
                withFrameNanos { }
                if (runCatching { initial.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
            }
        }
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(bottom = Space.dp12)) {
            val current = group.variants.firstOrNull { it.url == currentUrl } ?: group.primary
            val editions = SourceChoice.editions(group)
            // ATV-16: na TV a folha lista as mesmas linhas da ficha, uma por
            // fonte tocável, com o mesmo nome ("BR · FHD · Fonte 2"). Por
            // edição e qualidade só a primeira fonte de cada par era alcançável.
            val sources = remember(group) { SourceChoice.playable(group) }
            // Num filme, idioma e servidor importam mais que a qualidade: vale
            // a lista de fontes no celular também.
            if (current.addonLabel != null || ((tv || SourceChoice.hasIndividualSources(group)) && sources.size > 1)) {
                SheetHeading("Fonte")
                val rows = remember(sources) { sources.map { SourceChoice.rowParts(sources, it) } }
                Column(Modifier.padding(horizontal = Space.dp12), verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
                    sources.forEachIndexed { index, source ->
                        val playing = source.url == current.url
                        SourceRow(
                            rows[index],
                            modifier = if (playing) Modifier.focusRequester(initial) else Modifier,
                            selected = playing,
                        ) { onPickVariant(source.url) }
                    }
                }
            } else {
            if (editions.size > 1) {
                SheetHeading("Edição")
                editions.forEach { edition ->
                    SheetRow(SourceChoice.editionLabel(edition), selected = edition == current.country) {
                        SourceChoice.pick(group, edition, current.quality)?.let { onPickVariant(it.url) }
                    }
                }
            }
            SheetHeading("Qualidade")
            SourceChoice.qualities(group, current.country).forEach { quality ->
                SheetRow(
                    quality,
                    selected = quality == current.quality,
                    modifier = if (quality == current.quality) Modifier.focusRequester(initial) else Modifier,
                ) {
                    SourceChoice.pick(group, current.country, quality)?.let { onPickVariant(it.url) }
                }
            }
            }
            if (audioGroups.size > 1) {
                SheetHeading("Áudio")
                audioGroups.forEach { g ->
                    val format = g.getTrackFormat(0)
                    SheetRow(format.label ?: format.language ?: "Faixa de áudio", selected = g.isSelected) {
                        val player = player ?: return@SheetRow
                        player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                            .setOverrideForType(androidx.media3.common.TrackSelectionOverride(g.mediaTrackGroup, 0))
                            .build()
                        onDismiss()
                    }
                }
            }
            val captions = player?.let(::captionGroups).orEmpty()
            if (player != null && captions.isNotEmpty()) {
                val context = LocalContext.current
                val on = captionsOn(player)
                SheetHeading("Legenda")
                SheetRow("Desativada", selected = !on) { selectCaption(player, null); onDismiss() }
                captions.forEach { caption ->
                    SheetRow(captionLabel(caption), selected = on && caption.isSelected) {
                        selectCaption(player, caption)
                        com.streamworks.android.data.AddonPreferences(context).subtitleLanguage = caption.getTrackFormat(0).language.orEmpty()
                        onDismiss()
                    }
                }
                SheetHeading("Tamanho da legenda")
                CaptionSize.entries.forEach { size ->
                    SheetRow(size.label, selected = size == CaptionSize.current(context)) { CaptionSize.choose(context, size) }
                }
            }
            Spacer(Modifier.height(6.dp))
            Row(
                Modifier.fillMaxWidth().focusHalo(0).clickable(onClick = onReport).padding(horizontal = Space.dp20, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                Icon(PlayerActionIcons.report, contentDescription = null, tint = SW.Rose, modifier = Modifier.size(20.dp))
                Text("Reportar fonte ruim e trocar", color = SW.Rose, style = MaterialTheme.typography.bodyLarge)
            }
        }
    }
}

@Composable
private fun SheetHeading(text: String) {
    Text(
        text.uppercase(),
        modifier = Modifier.padding(start = Space.dp20, top = 10.dp, bottom = Space.dp4),
        color = SW.TextFaint,
        style = MaterialTheme.typography.labelSmall,
    )
}

@Composable
private fun SheetRow(label: String, selected: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Row(
        modifier.fillMaxWidth().focusHalo(0).clickable(onClick = onClick).padding(horizontal = Space.dp20, vertical = Space.dp12),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Box(Modifier.size(20.dp), contentAlignment = Alignment.Center) {
            if (selected) Icon(Icons.Filled.Check, contentDescription = "Selecionada", tint = SW.VioletSoft, modifier = Modifier.size(20.dp))
        }
        Text(label, color = if (selected) SW.TextPrimary else SW.TextSecondary, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

/** Edição (se o card tem mais de uma) e qualidade, como chips, com a escolha atual marcada. */
@Composable
private fun SourceSelector(
    group: ChannelGroup,
    current: ChannelVariant,
    modifier: Modifier = Modifier,
    onPick: (ChannelVariant) -> Unit,
) {
    if (SourceChoice.hasIndividualSources(group)) {
        val sources = remember(group) { SourceChoice.playable(group) }
        if (sources.size > 1) Column(modifier, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            SectionLabel("Fonte", SW.VioletSoft)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
                items(sources, key = { it.url }) { source ->
                    ChoiceChip(SourceChoice.rowLabel(sources, source), active = source.url == current.url) { onPick(source) }
                }
            }
        }
        return
    }
    val editions = SourceChoice.editions(group)
    Column(modifier, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (editions.size > 1) {
            SectionLabel("Edição", SW.VioletSoft)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
                items(editions, key = { "edition-$it" }) { edition ->
                    ChoiceChip(SourceChoice.editionLabel(edition), active = edition == current.country) {
                        SourceChoice.pick(group, edition, current.quality)?.let(onPick)
                    }
                }
            }
        }
        SectionLabel("Qualidade", SW.VioletSoft)
        LazyRow(horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
            items(SourceChoice.qualities(group, current.country), key = { "quality-$it" }) { quality ->
                ChoiceChip(quality, active = quality == current.quality) {
                    SourceChoice.pick(group, current.country, quality)?.let(onPick)
                }
            }
        }
    }
}

@Composable
private fun ChoiceChip(text: String, active: Boolean, onClick: () -> Unit) {
    val haptic = rememberHaptics()
    Text(
        text,
        modifier = Modifier
            .clip(RoundedCornerShape(13.dp))
            .then(if (active) Modifier.neonGlow(SW.Violet, 13, 0.4f) else Modifier)
            .then(if (active) Modifier.background(SW.Violet, RoundedCornerShape(13.dp)) else Modifier.glassSurface(13))
            .focusHalo(13)
            .clickable { haptic(); onClick() }
            .padding(horizontal = Space.dp16, vertical = 10.dp),
        color = if (active) Color.White else SW.TextSecondary,
        style = MaterialTheme.typography.labelLarge,
        maxLines = 1,
    )
}

// ---- Fontes ----------------------------------------------------------------

/**
 * Linha de uma fonte nos ajustes do player da TV: código do país, qualidade e
 * "Fonte N". `selected` marca a que está tocando; `reported`, a que o usuário
 * denunciou (continua tocável: a denúncia pode ter sido engano).
 */
@Composable
internal fun SourceRow(
    parts: List<String>,
    modifier: Modifier = Modifier,
    selected: Boolean = false,
    reported: Boolean = false,
    onClick: () -> Unit,
) {
    val haptic = rememberHaptics()
    Row(
        modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(13.dp))
            .glassSurface(13)
            .focusHalo(13)
            .clickable { haptic(); onClick() }
            .padding(horizontal = Space.dp16, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.dp8),
    ) {
        if (selected) Icon(Icons.Filled.Check, contentDescription = "Selecionada", tint = SW.VioletSoft, modifier = Modifier.size(18.dp))
        // Addons trazem o rótulo inteiro, inclusive o idioma.
        parts.forEachIndexed { index, part ->
            Text(
                if (index == 0 && parts.size > 1) remember(part) { editionWithFlag(part) } else part,
                color = when {
                    selected -> SW.TextPrimary
                    index == parts.lastIndex -> SW.TextMuted
                    else -> SW.TextSecondary
                },
                style = MaterialTheme.typography.labelLarge,
                maxLines = 1,
            )
        }
        if (reported) {
            Spacer(Modifier.weight(1f))
            Text("Denunciada", color = SW.TextFaint, style = MaterialTheme.typography.labelSmall, maxLines = 1)
        }
    }
}

/**
 * "Fonte 1", "Fonte 2": nome da variante para quem assiste. O id da fonte
 * ("br-tenorioabs") é do pipeline e continua nas Estatísticas e no log.
 */
internal fun variantName(variants: List<ChannelVariant>, variant: ChannelVariant): String {
    variant.addonLabel?.takeIf { it.isNotBlank() }?.let { return it }
    val index = variants.indexOfFirst { it.url == variant.url && it.id == variant.id }
    return if (index < 0) "Fonte" else "Fonte ${index + 1}"
}


/** A ROM da MXQ pode não ter o glifo combinado. O ISO sempre fica legível. */
internal fun editionWithFlag(part: String): String {
    if (part.length != 2 || part == "HD" || part == "SD" || part.any { it !in 'A'..'Z' }) return part
    val flag = part.map { 0x1F1E6 + (it - 'A') }.toIntArray().let { String(it, 0, it.size) }
    return if (android.graphics.Paint().hasGlyph(flag)) "$flag $part" else part
}
