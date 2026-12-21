package com.streamworks.android

import android.os.Bundle
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.media3.common.Player
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.PlayerState
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.ui.StreamworksTheme
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

/**
 * Soak de canais live reais: mede primeiro frame, travamentos e o caminho
 * usado (HLS negociado ou TS). Roda só com `liveChannels` (JSON
 * `[{"title","url"}]` em Base64) para não depender de rede no CI. As URLs
 * carregam credenciais: o log registra só título, host e métricas.
 */
class LiveSoakTest {
    @get:Rule val compose = createComposeRule()

    @Test
    fun liveChannelsPlayContinuously() {
        val args = InstrumentationRegistry.getArguments()
        val encoded = args.getString("liveChannels").orEmpty()
        assumeTrue("Execute com liveChannels para o soak de canais reais", encoded.isNotBlank())
        val soakSeconds = args.getString("soakSeconds")?.toIntOrNull() ?: 60
        // Em VOD de teste, confirme o salto antes de medir a continuidade.
        // Assim o avanço manual não entra em playedSeconds.
        val seekMs = args.getString("seekMs")?.toLongOrNull()
        val channels = JSONArray(String(Base64.decode(encoded, Base64.DEFAULT)))

        var index by mutableStateOf(-1)
        var state = PlayerState.BUFFERING
        var failure: String? = null
        var controller: PlaybackController? = null
        compose.setContent {
            StreamworksTheme {
                val playback = rememberPlaybackController()
                if (index >= 0) {
                    val channel = channels.getJSONObject(index)
                    val active = playback.require()
                    controller = active
                    StreamPlayer(
                        active, channel.getString("url"), channel.getString("title"), "Soak",
                        { state = it }, { failure = it }, reloadToken = index.toLong(),
                    )
                }
            }
        }

        val results = JSONArray()
        for (i in 0 until channels.length()) {
            val title = channels.getJSONObject(i).getString("title")
            val host = android.net.Uri.parse(channels.getJSONObject(i).getString("url")).host
            compose.runOnIdle {
                state = PlayerState.BUFFERING
                failure = null
                index = i
            }
            val row = JSONObject().put("title", title).put("host", host)
            val recovered = JSONArray()
            // Erros que o controlador recupera (HLS→TS, borda do live) não chegam
            // à UI; registrá-los mostra por que o caminho final mudou.
            val listener = object : Player.Listener {
                override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                    recovered.put("${error.errorCodeName}: ${error.cause?.javaClass?.simpleName} ${error.cause?.message?.take(80)}")
                }
            }
            compose.waitForIdle()
            onMain { controller?.localPlayer?.addListener(listener) }
            val started = SystemClock.elapsedRealtime()
            try {
                compose.waitUntil(30000) { state == PlayerState.PLAYING || failure != null }
            } catch (_: androidx.compose.ui.test.ComposeTimeoutException) {
                failure = "sem READY em 30 s"
            }
            if (failure != null) {
                onMain { controller?.localPlayer?.removeListener(listener) }
                results.put(row.put("error", failure).put("recovered", recovered))
                report(i, row)
                continue
            }
            row.put("firstReadyMs", SystemClock.elapsedRealtime() - started)
            if (seekMs != null) {
                require(seekMs > 0)
                onMain {
                    val player = controller!!.localPlayer
                    check(player.isCurrentMediaItemSeekable)
                    player.seekTo(seekMs)
                }
                compose.waitUntil(30000) {
                    var advanced = false
                    onMain {
                        val player = controller!!.localPlayer
                        advanced = player.isPlaying && player.currentPosition >= seekMs + 1000
                        if (advanced) row.put("afterSeekMs", player.currentPosition)
                    }
                    advanced
                }
            }
            var last = -1L
            var stalls = 0
            var longest = 0
            var run = 0
            var played = 0L
            repeat(soakSeconds) {
                SystemClock.sleep(1000)
                onMain {
                    val player = controller!!.localPlayer
                    val position = player.currentPosition
                    val moved = last >= 0 && position - last > 100
                    if (last >= 0 && moved) played += position - last
                    if (last >= 0 && !moved && player.playWhenReady) {
                        stalls++
                        run++
                        longest = maxOf(longest, run)
                    } else {
                        run = 0
                    }
                    last = position
                }
            }
            onMain {
                val player = controller!!.localPlayer
                val uri = player.currentMediaItem?.localConfiguration?.uri?.path.orEmpty()
                row.put("path", if (uri.endsWith(".m3u8")) "hls" else if (uri.endsWith(".ts")) "ts" else "other")
                    .put("stallSeconds", stalls)
                    .put("longestStall", longest)
                    .put("playedSeconds", played / 1000)
                    .put("ended", player.playbackState == Player.STATE_ENDED)
                    .put("width", player.videoSize.width)
                    .put("error", failure)
                    .put("recovered", recovered)
                player.removeListener(listener)
            }
            results.put(row)
            report(i, row)
        }
        onMain { controller?.stopAndClear() }
        // Desmonta o StreamPlayer na main thread antes do teardown da regra.
        compose.runOnIdle { index = -1 }
        compose.waitForIdle()
        // Cada canal termina tocando ou com erro explícito, nunca travado em silêncio.
        for (i in 0 until results.length()) {
            val row = results.getJSONObject(i)
            assertTrue("Canal $i sem resultado", row.has("firstReadyMs") || !row.isNull("error"))
            if (seekMs != null) {
                assertTrue("Falha após o salto no item $i", row.isNull("error") &&
                    row.optLong("afterSeekMs") >= seekMs + 1000 && row.optLong("playedSeconds") > 0)
            }
        }
    }

    // A ROM da MXQ descarta Log.i. O runner também recebe as métricas,
    // sem URL, host ou mensagens da origem que possam incluir credenciais.
    private fun report(index: Int, row: JSONObject) {
        Log.i(TAG, row.toString())
        val metrics = JSONObject()
            .put("index", index)
            .put("failed", !row.isNull("error"))
            .put("retries", row.optJSONArray("recovered")?.length() ?: 0)
        for (key in listOf("firstReadyMs", "afterSeekMs", "playedSeconds", "stallSeconds", "width", "path")) {
            if (row.has(key)) metrics.put(key, row.get(key))
        }
        InstrumentationRegistry.getInstrumentation().sendStatus(
            2, Bundle().apply { putString("liveMetrics", metrics.toString()) }
        )
    }

    // ExoPlayer exige a main thread; o runOnIdle do Compose v2 roda no thread do teste.
    private fun onMain(block: () -> Unit) = InstrumentationRegistry.getInstrumentation().runOnMainSync(block)

    private companion object {
        const val TAG = "LiveSoak"
    }
}
