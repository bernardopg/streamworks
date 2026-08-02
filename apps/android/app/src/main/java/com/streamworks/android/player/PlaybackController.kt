package com.streamworks.android.player

import android.content.Context
import androidx.media3.cast.RemoteCastPlayer
import androidx.media3.cast.SessionAvailabilityListener
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.dash.DashMediaSource
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.session.MediaSession
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

private const val UA =
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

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

@androidx.annotation.OptIn(UnstableApi::class)
class PlaybackController(context: Context) {

    private val appContext = context.applicationContext

    private val okHttp = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .followRedirects(true)
        .followSslRedirects(true)
        .build()

    private val dataSourceFactory = DefaultDataSource.Factory(
        appContext,
        OkHttpDataSource.Factory(okHttp).setUserAgent(UA),
    )

    val localPlayer: ExoPlayer = ExoPlayer.Builder(appContext)
        .setMediaSourceFactory(DefaultMediaSourceFactory(dataSourceFactory))
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
                .build(),
            true,
        )
        .build()
        .apply {
            playWhenReady = true
            setHandleAudioBecomingNoisy(true)
        }

    private val playServicesAvailable = runCatching {
        com.google.android.gms.common.GoogleApiAvailability.getInstance()
            .isGooglePlayServicesAvailable(appContext) ==
            com.google.android.gms.common.ConnectionResult.SUCCESS
    }.getOrDefault(false)

    // LineageOS builds without GMS are supported. Avoid initializing Cast in
    // that case: the framework logs noisy missing-Play-Store warnings otherwise.
    // RemoteCastPlayer keeps the old Cast-only CastPlayer behavior without the
    // deprecated constructors; it resolves the Cast context internally.
    val castPlayer: RemoteCastPlayer? = if (playServicesAvailable) {
        runCatching { RemoteCastPlayer.Builder(appContext).build() }.getOrNull()
    } else {
        null
    }

    private val activePlayerState = androidx.compose.runtime.mutableStateOf<Player>(localPlayer)
    val activePlayer: Player get() = activePlayerState.value

    private val castingState = androidx.compose.runtime.mutableStateOf(false)
    val isCasting: Boolean get() = castingState.value

    val mediaSession: MediaSession = MediaSession.Builder(appContext, localPlayer)
        .setId("streamworks-main")
        .build()

    private var currentItem: MediaItem? = null
    private var currentUrl: String? = null

    init {
        castPlayer?.setSessionAvailabilityListener(
            object : SessionAvailabilityListener {
                override fun onCastSessionAvailable() {
                    switchTo(castPlayer)
                }

                override fun onCastSessionUnavailable() {
                    switchTo(localPlayer)
                }
            },
        )
    }

    fun setMedia(url: String, title: String, subtitle: String, forceReload: Boolean = false) {
        if (!forceReload && url == currentUrl && activePlayer.mediaItemCount > 0) return
        if (forceReload) {
            activePlayer.stop()
            activePlayer.clearMediaItems()
        }
        currentUrl = url
        val metadata = MediaMetadata.Builder()
            .setTitle(title)
            .setArtist(subtitle)
            .build()
        val item = MediaItem.Builder()
            .setUri(url)
            .setMediaMetadata(metadata)
            .build()
        currentItem = item
        if (activePlayer === localPlayer) {
            val source = localSource(url, item, metadata)
            if (source != null) localPlayer.setMediaSource(source) else localPlayer.setMediaItem(item)
        } else {
            activePlayer.setMediaItem(item)
        }
        activePlayer.prepare()
        activePlayer.playWhenReady = true
    }

    private fun localSource(url: String, item: MediaItem, metadata: MediaMetadata): MediaSource? =
        when (detectKind(url)) {
            Kind.HLS -> HlsMediaSource.Factory(dataSourceFactory)
                .setAllowChunklessPreparation(true)
                .createMediaSource(item)
            Kind.DASH -> DashMediaSource.Factory(dataSourceFactory).createMediaSource(item)
            Kind.PROGRESSIVE -> ProgressiveMediaSource.Factory(dataSourceFactory).createMediaSource(item)
            Kind.MPEGTS -> ProgressiveMediaSource.Factory(dataSourceFactory).createMediaSource(
                MediaItem.Builder().setUri(url).setMimeType(MimeTypes.VIDEO_MP2T)
                    .setMediaMetadata(metadata).build(),
            )
            Kind.UNKNOWN -> null
        }

    fun switchTo(target: Player) {
        if (activePlayer === target) return
        val item = currentItem
        val position = activePlayer.currentPosition.coerceAtLeast(0)
        val play = activePlayer.playWhenReady
        activePlayer.pause()
        activePlayerState.value = target
        castingState.value = target === castPlayer
        if (item != null) {
            if (target === localPlayer) {
                val url = item.localConfiguration?.uri?.toString().orEmpty()
                val source = localSource(url, item, item.mediaMetadata)
                if (source != null) localPlayer.setMediaSource(source) else localPlayer.setMediaItem(item)
            } else {
                target.setMediaItem(item)
            }
            target.prepare()
            if (position > 0 && target.isCommandAvailable(Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM)) {
                target.seekTo(position)
            }
            target.playWhenReady = play
        }
    }

    /** Interrompe uma tentativa travada preservando o item para retry/fallback. */
    fun stopCurrent() {
        activePlayer.stop()
    }

    /** Stops hidden audio/video when the overlay is dismissed. */
    fun stopAndClear() {
        currentItem = null
        currentUrl = null
        castPlayer?.apply {
            stop()
            clearMediaItems()
        }
        localPlayer.stop()
        localPlayer.clearMediaItems()
        activePlayerState.value = localPlayer
        castingState.value = false
    }

    fun release() {
        mediaSession.release()
        castPlayer?.release()
        localPlayer.release()
    }
}
