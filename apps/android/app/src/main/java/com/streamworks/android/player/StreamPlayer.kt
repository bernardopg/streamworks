package com.streamworks.android.player

import android.content.Context
import android.os.SystemClock
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import com.streamworks.android.data.DiagnosticsLogger

private const val UA =
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

enum class PlayerState { BUFFERING, PLAYING, ERROR }

/**
 * Mantém o [PlaybackController] fora do caminho de arranque.
 *
 * Construí-lo na primeira composição carregava ExoPlayer, MediaSession e a
 * verificação do Google Play Services antes de o usuário escolher qualquer
 * canal — trabalho que aparecia dentro do primeiro frame no atrace. O
 * controlador nasce no primeiro [require], ou seja, quando há reprodução.
 */
class PlaybackControllerHandle(context: Context) {
    private val appContext = context.applicationContext

    private val currentState = androidx.compose.runtime.mutableStateOf<PlaybackController?>(null)
    var current: PlaybackController?
        get() = currentState.value
        private set(value) { currentState.value = value }

    /** Cria o controlador na primeira reprodução e reaproveita depois disso. */
    fun require(): PlaybackController =
        current ?: PlaybackOwner.acquireUi(appContext).also { current = it }

    /** No-op enquanto nada tiver sido reproduzido. */
    fun stopAndClear() {
        current?.stopAndClear()
    }

    fun release() {
        if (current != null) PlaybackOwner.releaseUi()
        current = null
    }
}

@Composable
fun rememberPlaybackController(): PlaybackControllerHandle {
    val context = LocalContext.current
    val handle = remember { PlaybackControllerHandle(context) }
    DisposableEffect(Unit) {
        onDispose { handle.release() }
    }
    return handle
}

@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
fun StreamPlayer(
    controller: PlaybackController,
    url: String,
    title: String,
    subtitle: String,
    onState: (PlayerState) -> Unit,
    onError: (String) -> Unit,
    modifier: Modifier = Modifier,
    reloadToken: Long = 0,
    onPlayerReady: (ExoPlayer) -> Unit = {},
    onIsPlayingChanged: (Boolean) -> Unit = {},
    headers: Map<String, String> = emptyMap(),
    resumePlayback: Boolean = false,
    subtitles: List<com.streamworks.android.data.ExternalSubtitle> = emptyList(),
    progressKey: String? = null,
    progressAliases: List<String> = emptyList(),
    session: com.streamworks.android.data.AddonSession? = null,
) {
    val activePlayer = controller.activePlayer
    val mediaStartedAtMs = remember(url, reloadToken) { SystemClock.elapsedRealtime() }
    val currentUrl = rememberUpdatedState(url)
    val currentOnState = rememberUpdatedState(onState)
    val currentOnError = rememberUpdatedState(onError)
    val currentOnIsPlayingChanged = rememberUpdatedState(onIsPlayingChanged)
    val currentMediaStartedAtMs = rememberUpdatedState(mediaStartedAtMs)

    LaunchedEffect(controller) {
        onPlayerReady(controller.localPlayer)
    }

    LaunchedEffect(url, title, subtitle, reloadToken, headers) {
        DiagnosticsLogger.log(
            "player",
            "media_loading",
            mapOf("title" to title, "subtitle" to subtitle, "url_hash" to url.hashCode().toString()),
        )
        controller.setMedia(url, title, subtitle, reloadToken = reloadToken, headers = headers, resumePlayback = resumePlayback, subtitles = subtitles, progressKey = progressKey, progressAliases = progressAliases, session = session)
        // Um pedido idempotente não emite outro READY: preserve o estado real
        // ao recriar a superfície em vez de deixar um spinner artificial.
        when (controller.activePlayer.playbackState) {
            Player.STATE_READY -> currentOnState.value(PlayerState.PLAYING)
            Player.STATE_BUFFERING -> currentOnState.value(PlayerState.BUFFERING)
            else -> Unit // IDLE/ENDED não representam sinal reproduzindo.
        }
    }

    DisposableEffect(activePlayer) {
        val listener = object : Player.Listener {
            override fun onPlaybackStateChanged(state: Int) {
                when (state) {
                    Player.STATE_BUFFERING -> {
                        currentOnState.value(PlayerState.BUFFERING)
                        DiagnosticsLogger.log("player", "buffering", mapOf("url_hash" to currentUrl.value.hashCode().toString()))
                    }
                    Player.STATE_READY -> {
                        currentOnState.value(PlayerState.PLAYING)
                        controller.attempts.ready()
                        DiagnosticsLogger.log(
                            "player",
                            "ready",
                            mapOf(
                                "url_hash" to currentUrl.value.hashCode().toString(),
                                "first_ready_ms" to (SystemClock.elapsedRealtime() - currentMediaStartedAtMs.value).toString(),
                            ),
                        )
                    }
                    else -> {}
                }
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                currentOnIsPlayingChanged.value(isPlaying)
            }

            override fun onPlayerError(error: PlaybackException) {
                if (controller.isRecovered(error)) {
                    DiagnosticsLogger.log(
                        "player",
                        "playback_recovered",
                        mapOf("code" to error.errorCodeName, "url_hash" to currentUrl.value.hashCode().toString()),
                    )
                    return
                }
                currentOnState.value(PlayerState.ERROR)
                controller.attempts.failed(error.errorCodeName)
                if (controller.hasAddonSession) {
                    DiagnosticsLogger.log("player", "playback_error", mapOf("code" to error.errorCodeName))
                } else DiagnosticsLogger.logError(
                    "player",
                    "playback_error",
                    error,
                    mapOf("code" to error.errorCodeName, "url_hash" to currentUrl.value.hashCode().toString()),
                )
                currentOnError.value(playbackErrorMessage(error))
            }
        }
        // Fim ou travamento que não gerou erro do player, e a fonte não voltou.
        val lost = {
            currentOnState.value(PlayerState.ERROR)
            DiagnosticsLogger.log("player", "live_lost", mapOf("url_hash" to currentUrl.value.hashCode().toString()))
            currentOnError.value("A transmissão desta fonte caiu e não voltou. Tente outra fonte.")
        }
        controller.onLiveLost = lost
        activePlayer.addListener(listener)
        // A troca local/Cast pode ocorrer depois do evento READY do destino.
        listener.onPlaybackStateChanged(activePlayer.playbackState)
        listener.onIsPlayingChanged(activePlayer.isPlaying)
        activePlayer.playerError?.let(listener::onPlayerError)
        onDispose {
            if (controller.onLiveLost === lost) controller.onLiveLost = null
            activePlayer.removeListener(listener)
        }
    }

    NativePlayerSurface(activePlayer, modifier)

}

private fun playbackErrorMessage(error: PlaybackException): String =
    playbackErrorMessage(error.errorCodeName)

/**
 * Texto curto para quem está no sofá. O detalhe técnico (nome do código e
 * causa) vai para o DiagnosticsLogger; antes a tela mostrava a mensagem crua
 * do ExoPlayer, com a lista inteira de extratores (caixa MXQ, 2026-12-05).
 */
internal fun playbackErrorMessage(codeName: String): String = when {
    codeName.contains("DRM") ->
        "Stream protegido por DRM sem servidor de licença acessível. Tente outra fonte."
    codeName.contains("BEHIND_LIVE_WINDOW") ->
        "Sinal ao vivo dessincronizado. Recarregue o canal."
    codeName.contains("IO_BAD_HTTP_STATUS") || codeName.contains("IO_NO_PERMISSION") ->
        "A fonte recusou o pedido. Ela pode estar fora do ar ou exigir outro acesso. Tente outra fonte."
    codeName.contains("IO_NETWORK") || codeName.contains("TIMEOUT") ->
        "Sem resposta da fonte. Verifique a conexão ou tente outra fonte."
    codeName.contains("PARSING") ->
        "A fonte respondeu, mas não entregou vídeo. Tente outra fonte."
    codeName.contains("DECODER") || codeName.contains("DECODING") ->
        "Este aparelho não decodifica o formato desta fonte. Tente outra fonte."
    else -> "Não foi possível reproduzir esta fonte ($codeName). Tente outra fonte."
}
