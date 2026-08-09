package com.streamworks.android.player

import android.content.Context
import android.view.ViewGroup
import android.os.SystemClock
import android.graphics.Rect
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.player.PipState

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

    var current: PlaybackController? = null
        private set

    /** Cria o controlador na primeira reprodução e reaproveita depois disso. */
    fun require(): PlaybackController =
        current ?: PlaybackController(appContext).also { current = it }

    /** No-op enquanto nada tiver sido reproduzido. */
    fun stopAndClear() {
        current?.stopAndClear()
    }

    fun release() {
        current?.release()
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
    showController: Boolean = true,
    onPlayerReady: (ExoPlayer) -> Unit = {},
    onIsPlayingChanged: (Boolean) -> Unit = {},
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

    LaunchedEffect(url, title, subtitle, reloadToken) {
        onState(PlayerState.BUFFERING)
        DiagnosticsLogger.log(
            "player",
            "media_loading",
            mapOf("title" to title, "subtitle" to subtitle, "url_hash" to url.hashCode().toString()),
        )
        controller.setMedia(url, title, subtitle, forceReload = reloadToken > 0)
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
                currentOnState.value(PlayerState.ERROR)
                DiagnosticsLogger.logError(
                    "player",
                    "playback_error",
                    error,
                    mapOf("code" to error.errorCodeName, "url_hash" to currentUrl.value.hashCode().toString()),
                )
                currentOnError.value(playbackErrorMessage(error))
            }
        }
        activePlayer.addListener(listener)
        onDispose { activePlayer.removeListener(listener) }
    }

    AndroidView(
        modifier = modifier,
        factory = { ctx ->
            PlayerView(ctx).apply {
                layoutParams = ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT,
                )
                setBackgroundColor(Color.Black.value.toInt())
                setShowBuffering(PlayerView.SHOW_BUFFERING_NEVER)
                useController = showController
                player = activePlayer
            }
        },
        update = {
            it.useController = showController
            if (it.player !== activePlayer) it.player = activePlayer
            val sourceRect = Rect()
            if (it.getGlobalVisibleRect(sourceRect)) PipState.sourceRect = sourceRect
        },
    )
}

private fun playbackErrorMessage(error: PlaybackException): String {
    val name = error.errorCodeName
    val cause = error.cause?.message
    return when {
        name.contains("DRM") ->
            "Stream protegido por DRM sem servidor de licença acessível. Tente outra fonte."
        name.contains("BEHIND_LIVE_WINDOW") ->
            "Sinal ao vivo dessincronizado. Recarregue o canal."
        name.contains("IO_NETWORK") || name.contains("TIMEOUT") ->
            "Sem resposta da fonte. Verifique a conexão ou tente outra fonte."
        cause != null -> "Falha na reprodução: $cause"
        else -> "Falha na reprodução ($name)."
    }
}
