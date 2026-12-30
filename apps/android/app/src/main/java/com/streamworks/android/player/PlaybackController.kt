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
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.analytics.AnalyticsListener
import com.streamworks.android.ui.DeviceTier
import com.streamworks.android.ui.resolveDeviceProfile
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
import com.streamworks.android.data.AddonSession
import com.streamworks.android.data.forGateway
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.ControlRoomEndpoint
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.data.ExternalSubtitle
import com.streamworks.android.addons.LocalAddonBackend
import com.streamworks.android.data.validatedHttpToken
import com.streamworks.android.data.PlaybackAttemptTracker
import com.streamworks.android.data.PlaybackReporter
import com.streamworks.android.data.watchState
import androidx.media3.session.MediaSession
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

private const val UA =
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

private const val LIVE_TICK_MS = 1_000L
private const val OFFLINE_RETRY_MS = 3_000L
private const val SWITCH_POLL_MS = 250L
private const val BEHIND_OPEN_MS = 10_000L
private const val ADOPT_WINDOW_MS = 3_000L
private const val AWAKE_MS = 15_000L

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
     * decodifica. Fora desse caso, priorizamos hardware para vídeo.
     */
    private val preferredDecoders = androidx.media3.exoplayer.mediacodec.MediaCodecSelector { mimeType, secure, tunneling ->
        androidx.media3.exoplayer.mediacodec.MediaCodecSelector.DEFAULT
            .getDecoderInfos(mimeType, secure, tunneling)
            .sortedBy { decoderPriority(it.name, it.hardwareAccelerated, mimeType.startsWith("video/")) }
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
            .setMediaCodecSelector(preferredDecoders),
    )
        .apply {
            streamingWindow(resolveDeviceProfile(appContext, 0).tier == DeviceTier.LOW)?.let { (min, max) ->
                // Mantém os limiares de partida e retomada do Media3.
                setLoadControl(DefaultLoadControl.Builder().setBufferDurationsMsForStreaming(
                    min, max, DefaultLoadControl.DEFAULT_BUFFER_FOR_PLAYBACK_MS,
                    DefaultLoadControl.DEFAULT_BUFFER_FOR_PLAYBACK_AFTER_REBUFFER_MS,
                ).build())
            }
        }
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
            // Entre variantes adaptativas, sem impedir TS de resolução única.
            val display = androidx.media3.common.util.Util.getCurrentDisplayModeSize(appContext)
            val (width, height) = videoBounds(display.x, display.y)
            trackSelectionParameters = trackSelectionParameters.buildUpon()
                .setViewportSizeToPhysicalDisplaySize(true)
                .setMaxVideoSize(width, height)
                .build()
            addAnalyticsListener(object : AnalyticsListener {
                override fun onVideoDecoderInitialized(
                    eventTime: AnalyticsListener.EventTime, decoderName: String,
                    initializedTimestampMs: Long, initializationDurationMs: Long,
                ) {
                    DiagnosticsLogger.log("player", "video_decoder", mapOf("decoder" to decoderName))
                }

                override fun onVideoSizeChanged(eventTime: AnalyticsListener.EventTime, videoSize: androidx.media3.common.VideoSize) {
                    if (videoSize.width > 0) DiagnosticsLogger.log("player", "video_size", mapOf(
                        "width" to videoSize.width.toString(), "height" to videoSize.height.toString(),
                    ))
                }
            })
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
    private var addonSession: AddonSession? = null
    internal val hasAddonSession get() = addonSession != null

    internal fun finishAddon(session: AddonSession) {
        if (addonSession === session) stopAndClear() else session.close(0, 0)
    }

    private fun endAddon() {
        addonSession?.close(activePlayer.currentPosition, activePlayer.duration)
        addonSession = null
    }
    private var currentReloadToken: Long = 0
    private var currentHeaders: Map<String, String> = emptyMap()
    private var currentSubtitles: List<ExternalSubtitle> = emptyList()
    // TS original enquanto o HLS negociado da mesma origem ainda é tentado.
    private var fallbackTsUrl: String? = null
    private var currentKind = Kind.UNKNOWN
    private val live = LiveRecovery()
    /** Queda em curso num canal ao vivo: a tela espera em vez de mostrar erro. */
    private val recoveringState = androidx.compose.runtime.mutableStateOf(false)
    val isRecovering: Boolean get() = recoveringState.value
    /** O canal atual já mostrou vídeo nesta fonte. */
    val liveHasPlayed: Boolean get() = !resumable && live.hasPlayed
    /** Programa gravado publicado como canal: erro nele não é queda da transmissão. */
    val isRecording: Boolean get() = !resumable && live.finite
    /** URL publicada da fonte aberta, inclusive a que foi aberta com o app em segundo plano. */
    val openUrl: String? get() = currentUrl
    /** A tela diz se há outra fonte pronta. */
    var hasAlternativeSource: () -> Boolean = { false }
    /** Outra fonte que não caiu há pouco. */
    var hasFreshSource: () -> Boolean = { false }
    /** O canal saiu do ar; a tela conta o prazo geral a partir daí. */
    internal var onLiveDropped: ((LiveDrop) -> Unit)? = null
    /** A fonte não voltou a tempo; quem escuta troca de fonte ou mostra o erro. */
    var onLiveLost: (() -> Unit)? = null
    private var ownSeek = false
    private var lostAt = 0L
    private var tsNext = false
    @Volatile private var reopening = false
    // O Media3 repete cada pedido recusado por ~3 s antes de avisar. Reabrindo
    // um canal caído, o ritmo é o de LiveRecovery; tocando, vale o padrão.
    private val loadErrors = object : androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy() {
        override fun getMinimumLoadableRetryCount(dataType: Int): Int =
            if (reopening) 0 else super.getMinimumLoadableRetryCount(dataType)
    }
    private var recoveredError: PlaybackException? = null
    /** Falha que o controlador já está tratando: a tela não mostra erro. */
    fun isRecovered(error: PlaybackException): Boolean = recoveredError === error
    private val progressStore = PlaybackProgress(appContext)
    private var resumable = false
    // ADD-06: título de addon guarda o progresso pela chave do título
    // (`addon:tipo:id`), não pela URL: outra fonte do mesmo filme retoma do ponto.
    private var currentProgressKey: String? = null
    private var progressSources = emptyList<String>()
    private var lastPoint: Long? = null
    internal fun saveProgress(flush: Boolean = true) {
        // A do título primeiro; a da fonte reencontra o ponto se o título mudar de id.
        val keys = listOfNotNull(currentProgressKey, currentUrl.takeUnless { hasAddonSession }).ifEmpty { return }
        // Não sobrescreve o ponto anterior com o zero transitório de outro item
        // ou do receiver enquanto o destino ainda está carregando.
        val state = activePlayer.playbackState
        if (resumable && activePlayer.duration > 0 &&
            (state == Player.STATE_READY || state == Player.STATE_ENDED || (hasAddonSession && activePlayer.playerError != null && activePlayer.currentPosition > 0))) {
            // Sair de um player pausado não regrava por cima do que a TV acabou de ver.
            val position = activePlayer.currentPosition
            if (lastPoint != position) {
                progressStore.save(keys + progressSources, position, activePlayer.duration, flush)
                lastPoint = position
            } else if (flush && currentProgressKey?.let(::progressId) != null) SharedProgress.request(true)
        }
    }
    private val progressHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private var remoteTick = false
    private val progressTick = object : Runnable {
        override fun run() {
            if (resumable && activePlayer.isPlaying) {
                saveProgress(flush = false)
                // O servidor de origem recebe a cada duas gravações locais.
                remoteTick = !remoteTick
                if (!remoteTick) addonSession?.report("progress", activePlayer.currentPosition, activePlayer.duration)
                progressHandler.postDelayed(this, 5000)
            }
        }
    }
    private val progressListener = object : Player.Listener {
        override fun onIsPlayingChanged(isPlaying: Boolean) {
            progressHandler.removeCallbacks(progressTick)
            if (resumable && activePlayer.isPlaying) {
                remoteTick = false
                progressHandler.postDelayed(progressTick, 5000)
            } else {
                saveProgress(flush = !activePlayer.playWhenReady)
                if (!activePlayer.playWhenReady) addonSession?.report("pause", activePlayer.currentPosition, activePlayer.duration)
            }
        }
        override fun onPositionDiscontinuity(oldPosition: Player.PositionInfo, newPosition: Player.PositionInfo, reason: Int) {
            if (reason == Player.DISCONTINUITY_REASON_SEEK && !ownSeek) {
                live.hold()
                afterSeek = true
            }
            saveProgress(flush = !activePlayer.playWhenReady)
        }
        override fun onPlaybackStateChanged(playbackState: Int) {
            if (playbackState == Player.STATE_READY && recoverable()) {
                reopening = false
                val back = recoveringState.value
                apply(live.ready(liveNow(), sample()))
                recoveringState.value = false
                if (back) DiagnosticsLogger.log(
                    "player", "live_recovered",
                    mapOf("url_hash" to currentUrl.hashCode().toString(), "ms" to (liveNow() - lostAt).toString()),
                )
                startLiveTick()
            }
            if (playbackState == Player.STATE_ENDED) {
                saveProgress()
                recoverEnded()
            }
        }
        override fun onTimelineChanged(timeline: androidx.media3.common.Timeline, reason: Int) {
            if (!recoverable() || !live.endedAtOrigin(sample())) return
            // Para já: a espera até a próxima tentativa não pode tocar o trecho velho.
            activePlayer.stop()
            apply(liveFailed())
        }
        // Aqui, e não na superfície: o áudio em segundo plano não tem tela.
        override fun onPlayerError(error: PlaybackException) {
            recoveredError = error.takeIf(::recoverFrom)
        }
        override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
            if (!recoverable()) return
            if (!playWhenReady) live.hold()
            // Caiu durante a pausa: o canal volta no play, na borda.
            else if (dropWaitingState.value) {
                recoveringState.value = true
                reopenLive.run()
            }
            // A transmissão terminou durante a pausa: o play reabre o canal.
            else if (activePlayer.playbackState == Player.STATE_ENDED) recoverEnded()
        }
        // Depois dos outros avisos da mesma mudança: a recuperação já foi decidida.
        override fun onEvents(player: Player, events: Player.Events) = watch()
    }

    // ---- Travadas e trocas de fonte (PIPE-08) -------------------------------

    /** A espera em curso vem de um salto ou da ida para o Cast, não da transmissão. */
    private var afterSeek = false
    /** Fonte que a tela vai abrir sozinha; até lá o canal está parado, não encerrado. */
    private var automaticUrl: String? = null

    /** A tela vai abrir [url] sem ninguém pedir. Outra escolha no meio vale como pedido. */
    fun switchingTo(url: String) {
        automaticUrl = url
        watch()
    }

    private fun watch() {
        val player = activePlayer
        if (player.isPlaying) afterSeek = false
        attempts.watch(
            watchState(
                playing = player.isPlaying,
                playWhenReady = player.playWhenReady,
                recovering = recoveringState.value || automaticUrl != null,
                afterSeek = afterSeek,
                buffering = player.playbackState == Player.STATE_BUFFERING,
            ),
        )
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
        session: AddonSession? = null,
    ) {
        val cleanHeaders = StreamHeaders.sanitize(headers)
        val opened = openedBehindScreen && url == currentUrl && cleanHeaders == currentHeaders &&
            activePlayer.mediaItemCount > 0 && (activePlayer.playbackState != Player.STATE_IDLE || isRecovering || isWaitingForPlay)
        openedBehindScreen = false
        progressHandler.removeCallbacks(behindTimeout)
        if (opened) {
            currentReloadToken = reloadToken
            return
        }
        if (!shouldReplaceMedia(url, reloadToken, currentUrl, currentReloadToken, activePlayer.mediaItemCount > 0) && cleanHeaders == currentHeaders) return
        saveProgress()
        endAddon()
        if (isCasting && (cleanHeaders.isNotEmpty() || session != null)) {
            currentItem = null // Não recarrega a URL anterior com contexto do próximo item.
            switchTo(localPlayer)
            castNoticeState.value = "Esta fonte exige headers privados. Reprodução mantida no dispositivo; o receptor Cast padrão não aceita esses headers."
        } else castNoticeState.value = null
        currentHeaders = cleanHeaders
        addonSession = session
        currentSubtitles = if (session == null || session.subtitles.isEmpty()) subtitles else {
            session.subtitles.map { ExternalSubtitle(session.api.subtitleProxyUrl(it.url), it.lang, it.label) } +
                subtitles.filterNot { it.url.contains("%2Fapi%2Faddons%2Fremote%2F", ignoreCase = true) }
        }
        if (url == currentUrl && reloadToken != currentReloadToken) {
            activePlayer.stop()
            activePlayer.clearMediaItems()
        }
        val kind = if (resumePlayback) "vod" else "live"
        if (url == automaticUrl) attempts.beginAutomatic(kind, otherSource = url != currentUrl) else attempts.begin(kind)
        automaticUrl = null
        afterSeek = false
        currentUrl = url
        lastPoint = null
        progressSources = progressAliases.filter { progressId(it) != null }.take(6)
        currentProgressKey = progressKey?.takeIf { resumePlayback }
        currentReloadToken = reloadToken
        resumable = resumePlayback
        val metadata = MediaMetadata.Builder()
            .setTitle(title)
            .setArtist(subtitle)
            .build()
        cancelRecovery()
        live.begin()
        // Headers privados podem não valer no caminho HLS; mantém a URL publicada.
        val hlsCandidate = if (resumable || cleanHeaders.isNotEmpty()) null else xtreamHlsCandidate(url)
        fallbackTsUrl = hlsCandidate?.let { url }
        load(session?.url ?: hlsCandidate ?: url, metadata)
        // Em segundo plano o Android pode recusar; o serviço que já roda continua.
        runCatching { appContext.startService(android.content.Intent(appContext, MediaPlaybackService::class.java)) }
            .onFailure { DiagnosticsLogger.log("player", "service_start_refused", mapOf("reason" to it.javaClass.simpleName)) }
        if (resumable) activePlayer.seekTo(currentProgressKey?.let { progressStore.claim(it, progressAliases) } ?: progressStore.read(url))
        session?.report("start", activePlayer.currentPosition, activePlayer.duration)
    }

    private var openedBehindScreen = false
    private val forgetBehind = Runnable { openedBehindScreen = false }
    // O prazo de abertura da tela não corre em segundo plano, e uma reserva que
    // aceita a conexão e não envia nada seguraria o áudio mudo por minutos.
    private val behindTimeout: Runnable = object : Runnable {
        override fun run() {
            if (live.hasPlayed || activePlayer.playbackState != Player.STATE_BUFFERING) return
            if (!activePlayer.playWhenReady) {
                progressHandler.postDelayed(this, BEHIND_OPEN_MS)
                return
            }
            stopCurrent()
            onLiveLost?.invoke()
        }
    }

    /** A tela voltou. Ela adota em seguida o que foi aberto sem ela; depois, um novo pedido é de quem assiste. */
    fun screenReturned() {
        progressHandler.removeCallbacks(forgetBehind)
        if (openedBehindScreen) progressHandler.postDelayed(forgetBehind, ADOPT_WINDOW_MS)
    }

    /**
     * Abre a fonte de reserva com o app em segundo plano. A tela não se
     * recompõe ali; quando ela volta, o [setMedia] dela adota o que já toca.
     */
    fun openBehindScreen(url: String, title: String, subtitle: String, headers: Map<String, String>) {
        openedBehindScreen = false
        setMedia(url, title, subtitle, reloadToken = currentReloadToken + 1, headers = headers)
        openedBehindScreen = true
        progressHandler.removeCallbacks(forgetBehind)
        progressHandler.postDelayed(behindTimeout, BEHIND_OPEN_MS)
    }

    private fun load(playUrl: String, metadata: MediaMetadata, kind: Kind = detectKind(playUrl)) {
        val mime = when (kind) {
            Kind.HLS -> MimeTypes.APPLICATION_M3U8
            Kind.DASH -> MimeTypes.APPLICATION_MPD
            Kind.MPEGTS -> MimeTypes.VIDEO_MP2T
            else -> null
        }
        currentKind = kind
        if (activePlayer === localPlayer && localPlayer.playbackParameters.speed != 1f) localPlayer.setPlaybackSpeed(1f)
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
        dropWaitingState.value = false
    }

    /**
     * Recupera erros que têm caminho conhecido na mesma fonte. Retorna true
     * quando a falha foi tratada e a UI não deve mostrar erro.
     */
    private fun recoverFrom(error: PlaybackException): Boolean {
        // Painel sem HLS para este canal: volta ao TS publicado. Se o HLS já
        // tocou, a queda é da transmissão, e reabrir o próprio HLS vem antes.
        if (!live.hasPlayed && returnToPublishedTs()) return true
        // Alguns painéis redirecionam a URL .m3u8 diretamente para MPEG-TS.
        // O extrator progressivo inspeciona os bytes. O novo MIME impede um ciclo.
        val item = currentItem
        if (activePlayer === localPlayer && !resumable && !live.hasPlayed &&
            error.errorCode == PlaybackException.ERROR_CODE_PARSING_MANIFEST_MALFORMED &&
            item?.localConfiguration?.mimeType == MimeTypes.APPLICATION_M3U8
        ) {
            load(item.localConfiguration!!.uri.toString(), item.mediaMetadata, Kind.MPEGTS)
            return true
        }
        if (recoverLiveWindow(activePlayer, error.errorCode)) return true
        if (!recoverable() || !live.hasPlayed) return false
        val step = liveFailed()
        if (step is LiveStep.Reopen) apply(step) else recoveringState.value = false
        return step is LiveStep.Reopen
    }

    /** Sem outra fonte e com o HLS insistindo em cair, o TS da mesma fonte é o que resta. */
    private fun liveFailed(): LiveStep = afterFailure(live.failed(liveNow(), hasAlternativeSource()))

    private fun afterFailure(step: LiveStep): LiveStep {
        if (step !is LiveStep.Reopen && step != LiveStep.GiveUp) return step
        live.drop?.let { onLiveDropped?.invoke(it) }
        stayAwake()
        // Sem fonte descansada, o TS desta vem antes de voltar a uma que caiu há pouco.
        tsNext = fallbackTsUrl != null && !hasFreshSource() &&
            (step == LiveStep.GiveUp || step is LiveStep.Reopen && live.failures > LiveRecovery.MAX_FAILURES)
        return if (tsNext && step == LiveStep.GiveUp) LiveStep.Reopen(0) else step
    }

    // O player só segura o processador carregando ou tocando. Entre uma tentativa e
    // outra, com a tela apagada, o aparelho dormiria com o canal fora do ar.
    private val awake = runCatching {
        (appContext.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager)
            .newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "streamworks:live-recovery")
            .apply { setReferenceCounted(false) }
    }.getOrNull()

    private fun stayAwake() { runCatching { awake?.acquire(AWAKE_MS) } }

    /** Troca o HLS negociado pelo TS da mesma fonte, uma vez por canal aberto. */
    private fun returnToPublishedTs(): Boolean {
        val ts = fallbackTsUrl ?: return false
        fallbackTsUrl = null
        // Canal que estava no ar continua em recuperação, com o mesmo prazo.
        if (live.hasPlayed) {
            live.reopened()
            reopening = true
            startLiveTick()
        } else live.begin()
        load(ts, currentItem?.mediaMetadata ?: MediaMetadata.EMPTY)
        return true
    }

    // ---- Continuidade do ao vivo ------------------------------------------

    /**
     * Relógio dos prazos da recuperação, também da tela. Para enquanto não há o
     * que tentar: sem rede, ou com o canal pausado depois de cair.
     */
    fun liveNow(): Long = (heldAt ?: android.os.SystemClock.elapsedRealtime()) - heldFor
    private var heldAt: Long? = null
    private var heldFor = 0L

    private fun holdClock() {
        if (heldAt == null) heldAt = android.os.SystemClock.elapsedRealtime()
    }

    private fun releaseClock() {
        heldAt?.let { heldFor += android.os.SystemClock.elapsedRealtime() - it }
        heldAt = null
    }

    /**
     * Antes de a tela abrir outra fonte: espera a rede e respeita a pausa. A
     * troca feita com o canal pausado voltaria a tocar sozinha.
     */
    suspend fun awaitLiveSwitch() {
        stayAwake()
        try {
            while (!activePlayer.playWhenReady || !online()) {
                holdClock()
                kotlinx.coroutines.delay(SWITCH_POLL_MS)
            }
        } finally {
            releaseClock()
        }
    }

    /** O receptor Cast tem a própria recuperação; aqui só o player deste aparelho. */
    private fun recoverable() = !resumable && currentItem != null && activePlayer === localPlayer

    /** O canal caiu durante a pausa e reabre no play. */
    val isWaitingForPlay: Boolean get() = dropWaitingState.value
    private val dropWaitingState = androidx.compose.runtime.mutableStateOf(false)

    /** O fim de um canal ao vivo é queda em qualquer formato: painel fecha o TS com EOF limpo, e o HLS com ENDLIST. */
    private fun recoverEnded() {
        if (!recoverable() || !activePlayer.playWhenReady) return
        apply(liveFailed())
    }

    private fun sample(): LiveSample {
        val player = activePlayer
        val timeline = player.currentTimeline
        val window = if (timeline.isEmpty) null else timeline.getWindow(player.currentMediaItemIndex, androidx.media3.common.Timeline.Window())
        fun known(ms: Long?) = ms?.takeIf { it != C.TIME_UNSET } ?: LiveSample.UNKNOWN
        return LiveSample(
            buffering = player.playbackState == Player.STATE_BUFFERING,
            playWhenReady = player.playWhenReady,
            positionMs = player.currentPosition,
            bufferedMs = player.totalBufferedDuration,
            liveWindow = window?.isLive == true,
            durationMs = known(window?.durationMs),
            defaultPositionMs = known(window?.defaultPositionMs),
        )
    }

    private fun apply(step: LiveStep) {
        when (step) {
            LiveStep.None -> Unit
            is LiveStep.Reopen -> {
                if (!recoveringState.value) lostAt = liveNow()
                recoveringState.value = true
                progressHandler.removeCallbacks(reopenLive)
                progressHandler.postDelayed(reopenLive, step.delayMs)
            }
            LiveStep.ToLiveEdge -> {
                ownSeek = true
                activePlayer.seekToDefaultPosition()
                ownSeek = false
            }
            // O receptor Cast cuida da própria velocidade.
            is LiveStep.Speed -> if (activePlayer === localPlayer) localPlayer.setPlaybackSpeed(step.value)
            LiveStep.GiveUp -> {
                recoveringState.value = false
                cancelRecovery()
                activePlayer.stop()
                onLiveLost?.invoke()
            }
        }
    }

    private val reopenLive: Runnable = Runnable {
        val item = currentItem?.takeIf { recoverable() } ?: return@Runnable
        // Pausado no meio da queda: o play de quem assiste reabre.
        if (!activePlayer.playWhenReady) {
            recoveringState.value = false
            dropWaitingState.value = true
            holdClock()
            return@Runnable
        }
        dropWaitingState.value = false
        // Sem rede nenhuma fonte abre: espera ela voltar, sem gastar tentativa.
        if (!online()) {
            holdClock()
            awaitNetwork()
            return@Runnable
        }
        releaseClock()
        DiagnosticsLogger.log(
            "player", "live_reopened", mapOf("url_hash" to currentUrl.hashCode().toString(), "kind" to currentKind.name),
        )
        if (tsNext) {
            tsNext = false
            returnToPublishedTs()
            return@Runnable
        }
        live.reopened()
        reopening = true
        load(item.localConfiguration?.uri?.toString().orEmpty(), item.mediaMetadata, currentKind)
        startLiveTick()
    }

    private val liveTick = object : Runnable {
        override fun run() {
            if (!recoverable()) return
            val state = activePlayer.playbackState
            if (state == Player.STATE_READY || state == Player.STATE_BUFFERING) {
                apply(afterFailure(live.tick(liveNow(), sample(), hasAlternativeSource())))
            }
            if (currentItem != null) progressHandler.postDelayed(this, LIVE_TICK_MS)
        }
    }

    private fun startLiveTick() {
        progressHandler.removeCallbacks(liveTick)
        progressHandler.postDelayed(liveTick, LIVE_TICK_MS)
    }

    private val connectivity =
        appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as? android.net.ConnectivityManager
    private var networkCallback: android.net.ConnectivityManager.NetworkCallback? = null

    // Na dúvida, tenta: a resposta da fonte decide.
    private fun online(): Boolean = runCatching { connectivity == null || connectivity.activeNetwork != null }.getOrDefault(true)

    // Wi-Fi associado sem saída para a internet não é evidência contra a fonte.
    internal fun canAssessVodSource(): Boolean = runCatching {
        val manager = connectivity ?: return false
        val caps = manager.getNetworkCapabilities(manager.activeNetwork)
        caps?.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
    }.getOrDefault(false)

    private fun awaitNetwork() {
        if (networkCallback != null) return
        val callback = object : android.net.ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: android.net.Network) {
                progressHandler.post {
                    if (networkCallback == null) return@post
                    dropNetworkCallback()
                    reopenLive.run()
                }
            }
        }
        networkCallback = callback
        runCatching { connectivity?.registerDefaultNetworkCallback(callback) }.onFailure {
            networkCallback = null
            progressHandler.postDelayed(reopenLive, OFFLINE_RETRY_MS)
        }
    }

    private fun dropNetworkCallback() {
        networkCallback?.let { callback -> runCatching { connectivity?.unregisterNetworkCallback(callback) } }
        networkCallback = null
    }

    private fun cancelRecovery() {
        progressHandler.removeCallbacks(reopenLive)
        progressHandler.removeCallbacks(liveTick)
        dropNetworkCallback()
        progressHandler.removeCallbacks(behindTimeout)
        recoveringState.value = false
        reopening = false
        dropWaitingState.value = false
        releaseClock()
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
            OkHttpDataSource.Factory(addonSession?.api?.mediaClient(sourceClient) ?: sourceClient).setUserAgent(currentHeaders["User-Agent"] ?: UA)
                .setDefaultRequestProperties(currentHeaders),
        )
        return withSubtitles(when (kind) {
            Kind.HLS -> HlsMediaSource.Factory(OriginalUriDataSource.Factory(dataSourceFactory))
                .setAllowChunklessPreparation(true)
                .setLoadErrorHandlingPolicy(loadErrors)
                .createMediaSource(item)
            Kind.DASH -> {
                val factory = DashMediaSource.Factory(dataSourceFactory).setLoadErrorHandlingPolicy(loadErrors)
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
            Kind.PROGRESSIVE -> ProgressiveMediaSource.Factory(dataSourceFactory).setLoadErrorHandlingPolicy(loadErrors).createMediaSource(item)
            Kind.MPEGTS -> ProgressiveMediaSource.Factory(dataSourceFactory).setLoadErrorHandlingPolicy(loadErrors).createMediaSource(
                MediaItem.Builder().setUri(url).setMimeType(MimeTypes.VIDEO_MP2T)
                    .setMediaMetadata(metadata).build(),
            )
            Kind.UNKNOWN -> DefaultMediaSourceFactory(dataSourceFactory).setLoadErrorHandlingPolicy(loadErrors).createMediaSource(item)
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
        val token = runCatching { validatedHttpToken(CatalogCredentialStore(appContext).bearerToken(server)) }.getOrDefault("")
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
            val http = OkHttpDataSource.Factory(okHttp.forGateway(server, token)).setUserAgent(UA)
            val source: androidx.media3.datasource.DataSource.Factory = if (local) androidx.media3.datasource.FileDataSource.Factory() else http
            ProgressiveMediaSource.Factory(source, ExtractorsFactory { arrayOf(SubtitleExtractor(parsers.create(format), format)) })
                .createMediaSource(MediaItem.fromUri(subtitle.url))
        }
        return if (sources.isEmpty()) main else MergingMediaSource(main, *sources.toTypedArray())
    }

    fun switchTo(target: Player) {
        if (target === castPlayer && (currentHeaders.isNotEmpty() || hasAddonSession)) {
            castNoticeState.value = "Esta fonte exige headers privados. Use a reprodução local; o receptor Cast padrão não recebe credenciais da fonte."
            return
        }
        if (activePlayer === target) return
        val item = currentItem
        val position = activePlayer.currentPosition.coerceAtLeast(0)
        val play = activePlayer.playWhenReady
        // A reabertura agendada era do player que está saindo.
        if (item != null) cancelRecovery()
        activePlayer.pause()
        afterSeek = true
        live.reopened()
        activePlayerState.value = target
        castingState.value = target === castPlayer
        mediaSession.setPlayer(target)
        if (item != null) {
            // O ponto vai junto do item: até ler a fonte, o destino não aceita
            // salto, e o filme recomeçava do zero ao ir para o Cast ou voltar
            // dele. Canal ao vivo entra na borda, não na posição de outra janela.
            val start = if (resumable) position else C.TIME_UNSET
            if (target === localPlayer) {
                val url = item.localConfiguration?.uri?.toString().orEmpty()
                val source = localSource(url, item, item.mediaMetadata)
                if (source != null) localPlayer.setMediaSource(source, start) else localPlayer.setMediaItem(item, start)
            } else {
                target.setMediaItem(item, start)
            }
            target.prepare()
            target.playWhenReady = play
        }
    }

    /** Interrompe uma tentativa travada preservando o item para retry/fallback. */
    fun stopCurrent() {
        cancelRecovery()
        activePlayer.stop()
    }

    /** Stops hidden audio/video when the overlay is dismissed. */
    fun stopAndClear() {
        saveProgress()
        endAddon()
        attempts.end()
        automaticUrl = null
        resumable = false
        cancelRecovery()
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
        endAddon()
        attempts.end()
        progressHandler.removeCallbacks(progressTick)
        cancelRecovery()
        localPlayer.removeListener(progressListener)
        castPlayer?.removeListener(progressListener)
        mediaSession.release()
        releasePlayers(castPlayer, localPlayer)
    }
}

internal fun recoverLiveWindow(player: Player, errorCode: Int): Boolean {
    if (errorCode != PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW) return false
    player.seekToDefaultPosition()
    player.prepare()
    return true
}

internal fun releasePlayers(cast: Player?, local: Player) {
    try {
        cast?.release()
    } finally {
        local.release()
    }
}

internal fun decoderPriority(name: String, hardware: Boolean, video: Boolean): Int = when {
    name.startsWith("c2.goldfish.") -> 2
    video && hardware -> 0
    else -> 1
}

internal fun streamingWindow(low: Boolean) = if (low) 15_000 to 30_000 else null

// A tela do celular pode estar em pé quando a sessão de vídeo é criada.
internal fun videoBounds(x: Int, y: Int) = maxOf(x, y) to minOf(x, y)
