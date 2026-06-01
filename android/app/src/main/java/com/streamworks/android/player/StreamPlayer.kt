package com.streamworks.android.player

import android.view.ViewGroup
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.dash.DashMediaSource
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.ui.PlayerView
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

private const val UA =
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

/** Tipo de mídia inferido da URL. */
private enum class Kind { HLS, DASH, MPEGTS, PROGRESSIVE, UNKNOWN }

private fun detectKind(url: String): Kind {
    val path = url.substringBefore('?').substringBefore('#').lowercase()
    return when {
        path.endsWith(".m3u8") || path.endsWith(".m3u") -> Kind.HLS
        path.endsWith(".mpd") -> Kind.DASH
        path.endsWith(".ts") || path.endsWith(".m2ts") || path.endsWith(".mpegts") -> Kind.MPEGTS
        path.endsWith(".mp4") || path.endsWith(".webm") || path.endsWith(".mkv") ||
            path.endsWith(".mov") || path.endsWith(".mpg") || path.endsWith(".m4v") -> Kind.PROGRESSIVE
        else -> Kind.UNKNOWN
    }
}

/**
 * Player nativo Media3/ExoPlayer. Suporta HLS, DASH (incl. Widevine quando o
 * stream traz license server), MPEG-TS e progressivo. Detecta o tipo pela
 * extensão e cai no comportamento padrão do ExoPlayer para casos desconhecidos.
 */
@Composable
fun StreamPlayer(
    url: String,
    onError: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current

    val okHttp = remember {
        OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .followRedirects(true)
            .followSslRedirects(true)
            .build()
    }

    val player = remember {
        val httpFactory = OkHttpDataSource.Factory(okHttp).setUserAgent(UA)
        val dataSourceFactory = DefaultDataSource.Factory(context, httpFactory)
        val mediaSourceFactory = DefaultMediaSourceFactory(dataSourceFactory)
        ExoPlayer.Builder(context)
            .setMediaSourceFactory(mediaSourceFactory)
            .build()
            .apply { playWhenReady = true }
    }

    DisposableEffect(url) {
        val httpFactory = OkHttpDataSource.Factory(okHttp).setUserAgent(UA)
        val dataSourceFactory = DefaultDataSource.Factory(context, httpFactory)
        val item = MediaItem.fromUri(url)

        val source: MediaSource? = when (detectKind(url)) {
            Kind.HLS -> HlsMediaSource.Factory(dataSourceFactory).createMediaSource(item)
            Kind.DASH -> DashMediaSource.Factory(dataSourceFactory).createMediaSource(item)
            Kind.PROGRESSIVE ->
                ProgressiveMediaSource.Factory(dataSourceFactory).createMediaSource(item)
            Kind.MPEGTS ->
                ProgressiveMediaSource.Factory(dataSourceFactory).createMediaSource(
                    MediaItem.Builder().setUri(url).setMimeType(MimeTypes.VIDEO_MP2T).build(),
                )
            Kind.UNKNOWN -> null // deixa o ExoPlayer inferir
        }

        if (source != null) player.setMediaSource(source) else player.setMediaItem(item)
        player.prepare()

        val listener = object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                onError(playbackErrorMessage(error))
            }
        }
        player.addListener(listener)

        onDispose {
            player.removeListener(listener)
            player.stop()
        }
    }

    DisposableEffect(Unit) {
        onDispose { player.release() }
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
                useController = true
                this.player = player
            }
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
        cause != null -> "Falha na reprodução: $cause"
        else -> "Falha na reprodução ($name)."
    }
}
