package com.streamworks.android

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.data.AddonClearKeyStore
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.PlayerState
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/**
 * ADD-18: DASH cifrado (cenc) com ClearKey, da chave guardada pelo addon ao
 * quadro na tela. O decodificador do aparelho só devolve 160x90 se decifrou.
 */
class ClearKeyPlaybackTest {
    @get:Rule val compose = createComposeRule()

    private val server = MockWebServer()

    @Before
    fun serveAssets() {
        val assets = InstrumentationRegistry.getInstrumentation().context.assets
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val name = request.url.encodedPath.trimStart('/')
                val body = runCatching { assets.open(name).use { it.readBytes() } }.getOrNull()
                    ?: return MockResponse.Builder().code(404).build()
                val type = if (name.endsWith(".mpd")) "application/dash+xml" else "video/mp4"
                val range = request.headers["Range"]?.let { Regex("""bytes=(\d+)-(\d*)""").find(it) }
                val from = range?.groupValues?.get(1)?.toInt() ?: 0
                val to = range?.groupValues?.get(2)?.toIntOrNull()?.coerceAtMost(body.size - 1) ?: (body.size - 1)
                return MockResponse.Builder()
                    .code(if (range == null) 200 else 206)
                    .addHeader("Content-Type", type)
                    .apply { if (range != null) addHeader("Content-Range", "bytes $from-$to/${body.size}") }
                    .body(Buffer().write(body, from, to - from + 1))
                    .build()
            }
        }
        server.start()
    }

    @After fun close() = server.close()

    @Test
    fun playsEncryptedDashWithTheKeyOfTheAddon() {
        val url = server.url("/clearkey.mpd").toString()
        AddonClearKeyStore.put(url, mapOf(KID to KID))
        var state by mutableStateOf(PlayerState.BUFFERING)
        var failure by mutableStateOf<String?>(null)
        var show by mutableStateOf(true)
        var captured: PlaybackController? = null
        compose.setContent {
            val controller = rememberPlaybackController()
            if (show) {
                captured = controller.require()
                StreamPlayer(controller.require(), url, "Canal cifrado", "Fixture", { state = it }, { failure = it })
            }
        }
        try {
            compose.waitUntil(30_000) {
                var ready = failure != null
                compose.runOnIdle { ready = ready || captured?.localPlayer?.videoSize?.width == 160 }
                ready
            }
            compose.runOnIdle {
                assertEquals("falha de reprodução", null, failure)
                assertEquals(160, captured?.localPlayer?.videoSize?.width)
            }
            compose.waitUntil(15_000) {
                var advanced = false
                compose.runOnIdle { advanced = (captured?.localPlayer?.currentPosition ?: 0) > 500 }
                advanced
            }
        } finally {
            compose.runOnIdle { captured?.stopAndClear(); show = false }
            compose.waitForIdle()
        }
    }

    private companion object {
        /** O vídeo sintético foi cifrado com o próprio identificador como chave. */
        const val KID = "00112233445566778899aabbccddeeff"
    }
}
