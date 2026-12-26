package com.streamworks.android

import android.app.Activity
import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DecoderCounters
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.ui.PlayerView
import com.streamworks.android.player.PlaybackOwner
import com.streamworks.android.player.PlaybackController

/** Usa a mesma sessão da aplicação. A bancada faz force-stop antes de cada ensaio. */
@UnstableApi
class BenchActivity : Activity(), AnalyticsListener {
    private lateinit var playback: PlaybackController
    private lateinit var surface: PlayerView
    private var start = 0L
    private var first: Long? = null
    private var decoder = ""
    private var sample = ""
    private var current: DecoderCounters? = null
    private var completedDrops = 0

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val url = intent.getStringExtra("stream").orEmpty()
        sample = intent.getStringExtra("sample").orEmpty()
        if (!sample.matches(Regex("[0-9]+")) || !(url.startsWith("http://") || url.startsWith("https://"))) {
            finish()
            return
        }
        playback = PlaybackOwner.acquireUi(this)
        surface = PlayerView(this).apply {
            useController = false
            keepScreenOn = true
            player = playback.localPlayer
        }
        setContentView(surface)
        playback.localPlayer.addAnalyticsListener(this)
        start = SystemClock.elapsedRealtime()
        playback.setMedia(url, "Bancada", "")
    }

    override fun onVideoDecoderInitialized(
        eventTime: AnalyticsListener.EventTime, decoderName: String,
        initializedTimestampMs: Long, initializationDurationMs: Long,
    ) {
        decoder = decoderName
    }

    override fun onRenderedFirstFrame(eventTime: AnalyticsListener.EventTime, output: Any, renderTimeMs: Long) {
        if (first != null) return
        first = renderTimeMs - start
        report.run()
    }

    override fun onVideoEnabled(eventTime: AnalyticsListener.EventTime, counters: DecoderCounters) {
        current = counters
    }

    override fun onVideoDisabled(eventTime: AnalyticsListener.EventTime, counters: DecoderCounters) {
        counters.ensureUpdated()
        completedDrops += counters.droppedBufferCount
        if (current === counters) current = null
    }

    // O callback de perdas agrupa vários quadros. Lemos o contador mesmo abaixo do limiar.
    private val report = object : Runnable {
        override fun run() {
            current?.ensureUpdated()
            val total = completedDrops + (current?.droppedBufferCount ?: 0)
            val size = playback.localPlayer.videoSize
            // Aviso, não informação: a ROM da caixa de referência descarta o nível I.
            Log.w("SWBench", "$sample $first $decoder $total ${size.width} ${size.height}")
            surface.postDelayed(this, 1000)
        }
    }

    override fun onDestroy() {
        if (::playback.isInitialized) {
            surface.removeCallbacks(report)
            playback.localPlayer.removeAnalyticsListener(this)
            surface.player = null
            playback.stopAndClear()
            PlaybackOwner.releaseUi()
        }
        super.onDestroy()
    }
}
