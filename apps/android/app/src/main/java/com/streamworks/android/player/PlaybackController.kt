package com.streamworks.android.player

import android.content.Context
import androidx.media3.cast.RemoteCastPlayer
import androidx.media3.cast.SessionAvailabilityListener
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.dash.DashMediaSource
import androidx.media3.exoplayer.drm.DefaultDrmSessionManager
import androidx.media3.exoplayer.drm.FrameworkMediaDrm
import androidx.media3.exoplayer.drm.LocalMediaDrmCallback
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.common.Format
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.extractor.ExtractorsFactory
import androidx.media3.extractor.text.DefaultSubtitleParserFactory
import androidx.media3.extractor.text.SubtitleExtractor
import com.streamworks.android.data.AddonClearKeyStore
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.ControlRoomEndpoint
import com.streamworks.android.data.ExternalSubtitle
import com.streamworks.android.addons.LocalAddonBackend
import com.streamworks.android.data.validatedHttpToken
import com.streamworks.android.data.PlaybackAttemptTracker
import com.streamworks.android.data.PlaybackReporter
import androidx.media3.session.MediaSession
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

private const val UA =
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

internal enum class Kind { HLS, DASH, MPEGTS, PROGRESSIVE, UNKNOWN }

internal fun detectKind(url: String): Kind {
    val path = url.substringBefore('?').substringBefore('#').lowercase()
    return when {
        // `.txt`: há servidor de filmes que dá esse nome ao manifesto HLS.
        path.endsWith(".m3u8") || path.endsWith(".m3u") || path.endsWith(".txt") -> Kind.HLS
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

    /** AUD-19: a tentativa em curso relata uma vez ao servidor se abriu. */
    val attempts = PlaybackAttemptTracker({ android.os.SystemClock.elapsedRealtime() }, PlaybackReporter)

    /**
     * Os decoders `c2.goldfish.*` do emulador falharam no meio de lives H.264
     * reais (2026-10-15, mesmo com -gpu host); o de software `c2.android.*`
     * decodifica. Em aparelho real esses nomes não existem e a ordem não muda.
     */
    private val emulatorDecodersLast = androidx.media3.exoplayer.mediacodec.MediaCodecSelector { mimeType, secure, tunneling ->
        androidx.media3.exoplayer.mediacodec.MediaCodecSelector.DEFAULT
            .getDecoderInfos(mimeType, secure, tunneling)
            .sortedBy { it.name.startsWith("c2.goldfish.") }
    }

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

    // Decoder que falha ao iniciar (perfil/resolução não suportados pelo SoC)
    // passa para o próximo, inclusive o de software. Falha no meio da
    // decodificação continua sendo erro de playback.
    val localPlayer: ExoPlayer = ExoPlayer.Builder(
        appContext,
        DefaultRenderersFactory(appContext)
            .setEnableDecoderFallback(true)
            .setMediaCodecSelector(emulatorDecodersLast),
    )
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
        .setCallback(object : MediaSession.Callback {
            override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult =
                if (controller.isTrusted || controller.packageName == appContext.packageName) super.onConnect(session, controller)
                else MediaSession.ConnectionResult.reject()
        })
        .build()

    private var currentItem: MediaItem? = null
    private var currentUrl: String? = null
    private var currentReloadToken: Long = 0
    private var currentHeaders: Map<String, String> = emptyMap()
    private var currentSubtitles: List<ExternalSubtitle> = emptyList()
    // TS original enquanto o HLS negociado da mesma origem ainda é tentado.
    private var fallbackTsUrl: String? = null
    private var liveTsReopens = 0
    private val progressStore = PlaybackProgress(appContext)
    private var resumable = false
    // ADD-06: título de addon guarda o progresso pela chave do título
    // (`addon:tipo:id`), não pela URL: outra fonte do mesmo filme retoma do ponto.
    private var currentProgressKey: String? = null
    private fun saveProgress() {
        // A do título primeiro; a da fonte reencontra o ponto se o título mudar de id.
        val keys = listOfNotNull(currentProgressKey, currentUrl).ifEmpty { return }
        // Não sobrescreve o ponto anterior com o zero transitório de outro item
        // ou do receiver enquanto o destino ainda está carregando.
        val state = activePlayer.playbackState
        if (resumable && activePlayer.duration > 0 && (state == Player.STATE_READY || state == Player.STATE_ENDED)) {
            progressStore.save(keys, activePlayer.currentPosition, activePlayer.duration)
        }
    }
    private val progressHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private val progressTick = object : Runnable {
        override fun run() {
            if (resumable && activePlayer.isPlaying) {
                saveProgress()
                progressHandler.postDelayed(this, 10000)
            }
        }
    }
    private val progressListener = object : Player.Listener {
        override fun onIsPlayingChanged(isPlaying: Boolean) {
            progressHandler.removeCallbacks(progressTick)
            if (resumable && activePlayer.isPlaying) progressHandler.postDelayed(progressTick, 10000)
            else saveProgress()
        }
        override fun onPositionDiscontinuity(oldPosition: Player.PositionInfo, newPosition: Player.PositionInfo, reason: Int) {
            saveProgress()
        }
        override fun onPlaybackStateChanged(playbackState: Int) {
            if (playbackState == Player.STATE_READY) liveTsReopens = 0
            if (playbackState == Player.STATE_ENDED) {
                saveProgress()
                reopenEndedLiveTs()
            }
        }
    }
    private val castNoticeState = androidx.compose.runtime.mutableStateOf<String?>(null)
    val castNotice: String? get() = castNoticeState.value

    init {
        localPlayer.addListener(progressListener)
        castPlayer?.addListener(progressListener)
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
        // Uma sessão pode já existir quando o controlador nasce de forma lazy.
        if (castPlayer?.isCastSessionAvailable == true) switchTo(castPlayer)
    }

    fun setMedia(
        url: String, title: String, subtitle: String, reloadToken: Long = 0, headers: Map<String, String> = emptyMap(),
        resumePlayback: Boolean = false, subtitles: List<ExternalSubtitle> = emptyList(), progressKey: String? = null,
        progressAliases: List<String> = emptyList(),
    ) {
        val cleanHeaders = StreamHeaders.sanitize(headers)
        if (!shouldReplaceMedia(url, reloadToken, currentUrl, currentReloadToken, activePlayer.mediaItemCount > 0) && cleanHeaders == currentHeaders) return
        saveProgress()
        if (isCasting && cleanHeaders.isNotEmpty()) {
            currentItem = null // Não recarrega a URL anterior com contexto do próximo item.
            switchTo(localPlayer)
            castNoticeState.value = "Esta fonte exige headers privados. Reprodução mantida no dispositivo; o receptor Cast padrão não aceita esses headers."
        } else castNoticeState.value = null
        currentHeaders = cleanHeaders
        currentSubtitles = subtitles
        if (url == currentUrl && reloadToken != currentReloadToken) {
            activePlayer.stop()
            activePlayer.clearMediaItems()
        }
        currentUrl = url
        attempts.begin(if (resumePlayback) "vod" else "live")
        currentProgressKey = progressKey?.takeIf { resumePlayback }
        currentReloadToken = reloadToken
        resumable = resumePlayback
        val metadata = MediaMetadata.Builder()
            .setTitle(title)
            .setArtist(subtitle)
            .build()
        liveTsReopens = 0
        // Headers privados podem não valer no caminho HLS; mantém a URL publicada.
        val hlsCandidate = if (resumable || cleanHeaders.isNotEmpty()) null else xtreamHlsCandidate(url)
        fallbackTsUrl = hlsCandidate?.let { url }
        load(hlsCandidate ?: url, metadata)
        appContext.startService(android.content.Intent(appContext, MediaPlaybackService::class.java))
        if (resumable) activePlayer.seekTo(currentProgressKey?.let { progressStore.claim(it, progressAliases) } ?: progressStore.read(url))
    }

    private fun load(playUrl: String, metadata: MediaMetadata, kind: Kind = detectKind(playUrl)) {
        val mime = when (kind) {
            Kind.HLS -> MimeTypes.APPLICATION_M3U8
            Kind.DASH -> MimeTypes.APPLICATION_MPD
            Kind.MPEGTS -> MimeTypes.VIDEO_MP2T
            else -> null
        }
        val item = MediaItem.Builder()
            .setUri(playUrl)
            .setMimeType(mime)
            .setMediaMetadata(metadata)
            .build()
        currentItem = item
        if (activePlayer === localPlayer) {
            val source = localSource(playUrl, item, metadata, kind)
            if (source != null) localPlayer.setMediaSource(source) else localPlayer.setMediaItem(item)
        } else {
            activePlayer.setMediaItem(item)
        }
        activePlayer.prepare()
        activePlayer.playWhenReady = true
    }

    /**
     * Recupera erros que têm caminho conhecido na mesma fonte. Retorna true
     * quando a falha foi tratada e a UI não deve mostrar erro.
     */
    fun recoverFrom(error: PlaybackException): Boolean {
        val ts = fallbackTsUrl
        if (ts != null) {
            // Painel sem HLS para este canal: volta ao TS publicado.
            fallbackTsUrl = null
            load(ts, currentItem?.mediaMetadata ?: MediaMetadata.EMPTY)
            return true
        }
        // Alguns painéis redirecionam a URL .m3u8 diretamente para MPEG-TS.
        // O extrator progressivo inspeciona os bytes. O novo MIME impede um ciclo.
        val item = currentItem
        if (activePlayer === localPlayer && !resumable &&
            error.errorCode == PlaybackException.ERROR_CODE_PARSING_MANIFEST_MALFORMED &&
            item?.localConfiguration?.mimeType == MimeTypes.APPLICATION_M3U8
        ) {
            load(item.localConfiguration!!.uri.toString(), item.mediaMetadata, Kind.MPEGTS)
            return true
        }
        if (error.errorCode == PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW) {
            // Live HLS ficou para trás da janela: volta para a borda.
            activePlayer.seekToDefaultPosition()
            activePlayer.prepare()
            return true
        }
        return false
    }

    /** Painel Xtream fecha o TS live com EOF limpo; reabre como mpv/VLC. */
    private fun reopenEndedLiveTs() {
        val item = currentItem ?: return
        val playUrl = item.localConfiguration?.uri?.toString().orEmpty()
        if (resumable || activePlayer !== localPlayer || detectKind(playUrl) != Kind.MPEGTS) return
        if (liveTsReopens >= MAX_LIVE_TS_REOPENS) return
        liveTsReopens += 1
        load(playUrl, item.mediaMetadata)
    }

    private fun localSource(url: String, item: MediaItem, metadata: MediaMetadata, kind: Kind = detectKind(url)): MediaSource? {
        // Factory por item; cookies não atravessam redirects/segmentos para
        // outra origem, porta ou downgrade de HTTPS. Referer/UA atendem CDNs.
        val sourceClient = if ("Cookie" in currentHeaders) okHttp.newBuilder()
            .addNetworkInterceptor { chain ->
                val request = chain.request()
                val scoped = if (StreamHeaders.sameOrigin(url, request.url.toString())) request
                    else request.newBuilder().removeHeader("Cookie").build()
                chain.proceed(scoped)
            }.build() else okHttp
        val dataSourceFactory = DefaultDataSource.Factory(appContext,
            OkHttpDataSource.Factory(sourceClient).setUserAgent(currentHeaders["User-Agent"] ?: UA)
                .setDefaultRequestProperties(currentHeaders),
        )
        return withSubtitles(when (kind) {
            Kind.HLS -> HlsMediaSource.Factory(OriginalUriDataSource.Factory(dataSourceFactory))
                .setAllowChunklessPreparation(true)
                .createMediaSource(item)
            Kind.DASH -> {
                val factory = DashMediaSource.Factory(dataSourceFactory)
                // ADD-18: fluxo DASH com ClearKey. A chave veio com o stream
                // (lista do Saimo, `license_key` do Kodi); não há servidor de
                // licença, então o pedido de chave é respondido localmente.
                val license = AddonClearKeyStore.license(AddonClearKeyStore.get(url))
                if (license.isNotEmpty()) {
                    val sessions = DefaultDrmSessionManager.Builder()
                        .setUuidAndExoMediaDrmProvider(C.CLEARKEY_UUID, FrameworkMediaDrm.DEFAULT_PROVIDER)
                        .build(LocalMediaDrmCallback(license.toByteArray()))
                    factory.setDrmSessionManagerProvider { sessions }
                }
                factory.createMediaSource(item)
            }
            Kind.PROGRESSIVE -> ProgressiveMediaSource.Factory(dataSourceFactory).createMediaSource(item)
            Kind.MPEGTS -> ProgressiveMediaSource.Factory(dataSourceFactory).createMediaSource(
                MediaItem.Builder().setUri(url).setMimeType(MimeTypes.VIDEO_MP2T)
                    .setMediaMetadata(metadata).build(),
            )
            Kind.UNKNOWN -> DefaultMediaSourceFactory(dataSourceFactory).createMediaSource(item)
        })
    }

    /**
     * Junta as legendas externas (ADD-06) à fonte. O servidor entrega cada uma
     * já em WebVTT; aqui elas são lidas como o Media3 lê uma legenda avulsa.
     * O bearer do aparelho só vai para o próprio servidor, nunca para a fonte.
     */
    private fun withSubtitles(main: MediaSource): MediaSource {
        val subtitles = currentSubtitles
        if (subtitles.isEmpty()) return main
        val server = ControlRoomEndpoint(appContext).url.value
        val token = runCatching { validatedHttpToken(CatalogCredentialStore(appContext).bearerToken()) }.getOrDefault("")
        val parsers = DefaultSubtitleParserFactory()
        // Standalone (ADD-05): a legenda já foi baixada, em UTF-8, para o cache do app.
        val cached = java.io.File(appContext.cacheDir, LocalAddonBackend.SUBTITLE_DIR).toURI().toString()
        val sources = subtitles.filter { StreamHeaders.sameOrigin(server, it.url) || it.url.startsWith(cached) }.map { subtitle ->
            val local = subtitle.url.startsWith(cached)
            val format = Format.Builder()
                .setSampleMimeType(if (local && subtitle.url.endsWith(".srt")) MimeTypes.APPLICATION_SUBRIP else MimeTypes.TEXT_VTT)
                .setLanguage(subtitle.lang)
                .setLabel(subtitle.label)
                .build()
            val http = OkHttpDataSource.Factory(okHttp).setUserAgent(UA)
            if (token.isNotBlank()) http.setDefaultRequestProperties(mapOf("Authorization" to "Bearer $token"))
            val source: androidx.media3.datasource.DataSource.Factory = if (local) androidx.media3.datasource.FileDataSource.Factory() else http
            ProgressiveMediaSource.Factory(source, ExtractorsFactory { arrayOf(SubtitleExtractor(parsers.create(format), format)) })
                .createMediaSource(MediaItem.fromUri(subtitle.url))
        }
        return if (sources.isEmpty()) main else MergingMediaSource(main, *sources.toTypedArray())
    }

    fun switchTo(target: Player) {
        if (target === castPlayer && currentHeaders.isNotEmpty()) {
            castNoticeState.value = "Esta fonte exige headers privados. Use a reprodução local; o receptor Cast padrão não recebe credenciais da fonte."
            return
        }
        if (activePlayer === target) return
        val item = currentItem
        val position = activePlayer.currentPosition.coerceAtLeast(0)
        val play = activePlayer.playWhenReady
        activePlayer.pause()
        activePlayerState.value = target
        castingState.value = target === castPlayer
        mediaSession.setPlayer(target)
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
        saveProgress()
        resumable = false
        currentProgressKey = null
        currentItem = null
        currentUrl = null
        currentReloadToken = 0
        fallbackTsUrl = null
        castPlayer?.apply {
            stop()
            clearMediaItems()
        }
        localPlayer.stop()
        localPlayer.clearMediaItems()
        // Continua respeitando uma sessão Cast conectada ao selecionar outro canal.
        val target = if (castPlayer?.isCastSessionAvailable == true) castPlayer else localPlayer
        activePlayerState.value = target
        castingState.value = target === castPlayer
        mediaSession.setPlayer(target)
        appContext.stopService(android.content.Intent(appContext, MediaPlaybackService::class.java))
    }

    fun release() {
        saveProgress()
        progressHandler.removeCallbacks(progressTick)
        localPlayer.removeListener(progressListener)
        castPlayer?.removeListener(progressListener)
        mediaSession.release()
        castPlayer?.release()
        localPlayer.release()
    }
}
