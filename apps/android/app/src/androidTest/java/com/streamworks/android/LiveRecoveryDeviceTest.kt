package com.streamworks.android

import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.lifecycle.Lifecycle
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.ui.PlayerOverlay
import com.streamworks.android.ui.StreamworksTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.net.HttpURLConnection
import java.net.URL

/**
 * Queda e volta de um canal ao vivo na tela do player, contra a origem
 * sintética de `apps/hub/e2e/liveOrigin.ts`:
 *
 *     node apps/hub/e2e/liveOrigin.ts 8766
 *     adb reverse tcp:8766 tcp:8766
 *     adb shell am instrument -w -e liveOrigin http://127.0.0.1:8766 \
 *       -e class com.streamworks.android.LiveRecoveryDeviceTest <teste>/<runner>
 *
 * Sem `liveOrigin` o teste é pulado.
 */
class LiveRecoveryDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val origin = InstrumentationRegistry.getArguments().getString("liveOrigin").orEmpty()
    private var controller: PlaybackController? = null
    private var url by mutableStateOf("")
    private var token by mutableStateOf(0L)
    private var shown by mutableStateOf(true)

    @Test fun endedPlaylistComesBack() = comesBack("um/index.m3u8", "ended", 9_000)

    @Test fun refusedPlaylistComesBack() = comesBack("dois/index.m3u8", "down", 9_000)

    @Test fun closedTransportStreamComesBack() = comesBack("tres/live.ts", "ended", 9_000)

    @Test fun silentTransportStreamComesBack() = comesBack("quatro/live.ts", "stall", 12_000)

    @Test
    fun deadSourceGivesWayToTheNext() {
        open("a/index.m3u8", "b/index.m3u8")
        set("a", "down")
        val held = waitFor(playing = false, 30_000)
        val took = waitFor(playing = true, 20_000)
        report("outra fonte: parou após $held ms, tocou em $took ms")
        assertEquals("$origin/b/index.m3u8", url)
        assertTrue("levou $took ms", took < 9_000)
        close()
    }

    /** Com a tela apagada ninguém troca de fonte: o player insiste na mesma. */
    @Test
    fun backgroundAudioComesBackWithoutTheScreen() {
        open("fundo/index.m3u8", "reserva/index.m3u8")
        compose.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        set("fundo", "down")
        waitFor(playing = false, 30_000)
        // Mais que os 8 s que, com a tela aberta, levariam à outra fonte.
        SystemClock.sleep(14_000)
        set("fundo", "on")
        val took = waitFor(playing = true, 20_000)
        report("segundo plano: voltou $took ms depois da origem")
        assertEquals("$origin/fundo/index.m3u8", url)
        assertTrue("levou $took ms", took < 9_000)
        compose.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        close()
    }

    /** Queda durante a pausa espera o play, e o play reabre o canal. */
    @Test
    fun dropDuringPauseWaitsForPlay() {
        open("pausa/live.ts")
        onMain { controller!!.localPlayer.pause() }
        set("pausa", "ended")
        SystemClock.sleep(5_000)
        set("pausa", "on")
        SystemClock.sleep(10_000)
        assertEquals("tocou sem o play", -1L, position())
        onMain { controller!!.localPlayer.play() }
        val took = waitFor(playing = true, 20_000)
        report("pausa: tocou $took ms depois do play")
        assertTrue("levou $took ms", took < 9_000)
        close()
    }

    private fun comesBack(path: String, mode: String, limit: Long) {
        val channel = path.substringBefore('/')
        open(path)
        set(channel, mode)
        val held = waitFor(playing = false, 30_000)
        SystemClock.sleep(6_000)
        compose.onAllNodesWithText("Tentar", substring = true).fetchSemanticsNodes().let {
            assertTrue("tela de erro durante a queda", it.isEmpty())
        }
        set(channel, "on")
        val took = waitFor(playing = true, 40_000)
        report("$path $mode: parou após $held ms, voltou $took ms depois da origem")
        assertTrue("levou $took ms", took < limit)
        close()
    }

    private fun open(vararg paths: String) {
        assumeTrue("Execute com liveOrigin", origin.isNotBlank())
        paths.forEach { set(it.substringBefore('/'), "on") }
        val variants = paths.mapIndexed { i, path ->
            ChannelVariant(id = "v$i", title = "Canal", url = "$origin/$path", source = "fonte-$i", quality = "HD", country = "BR")
        }
        val group = ChannelGroup(
            key = "canal", display_name = "Canal", brand = "Canal", variant_count = variants.size,
            primary = variants.first(), variants = variants,
        )
        url = variants.first().url
        compose.setContent {
            StreamworksTheme {
                val active = rememberPlaybackController().require()
                controller = active
                if (shown) PlayerOverlay(
                    controller = active, group = group, currentUrl = url, reloadToken = token,
                    onPickVariant = { url = it; token++ }, onRetry = { token++ },
                    onReportBadSource = {}, onClose = {},
                )
            }
        }
        waitFor(playing = true, 30_000)
        // Tempo bastante para o canal contar como estável.
        SystemClock.sleep(16_000)
    }

    private fun set(channel: String, mode: String) {
        val connection = URL("$origin/ctl/$channel/$mode").openConnection() as HttpURLConnection
        assertEquals(204, connection.responseCode)
        connection.disconnect()
    }

    /** Espera a posição avançar (ou parar) em três leituras seguidas. */
    private fun waitFor(playing: Boolean, timeout: Long): Long {
        val start = SystemClock.elapsedRealtime()
        var last = position()
        var streak = 0
        while (streak < 3) {
            val elapsed = SystemClock.elapsedRealtime() - start
            assertTrue("o vídeo não ${if (playing) "voltou" else "parou"} em $timeout ms", elapsed < timeout)
            if (compose.activityRule.scenario.state == Lifecycle.State.RESUMED) compose.waitForIdle()
            SystemClock.sleep(200)
            val now = position()
            streak = if ((now - last in 50..1_000) == playing) streak + 1 else 0
            last = now
        }
        return SystemClock.elapsedRealtime() - start
    }

    private fun position(): Long {
        var value = -1L
        onMain { value = controller?.localPlayer?.takeIf { it.isPlaying }?.currentPosition ?: -1L }
        return value
    }

    /** Desmonta a tela na main thread antes do encerramento da regra do Compose. */
    private fun close() {
        onMain { controller?.stopAndClear() }
        compose.runOnIdle { shown = false }
        compose.waitForIdle()
    }

    private fun report(text: String) = InstrumentationRegistry.getInstrumentation().sendStatus(
        2, Bundle().apply { putString("liveRecovery", text) },
    )

    private fun onMain(block: () -> Unit) = InstrumentationRegistry.getInstrumentation().runOnMainSync(block)
}
