package com.streamworks.android

import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.lifecycle.Lifecycle
import androidx.test.ext.junit.rules.ActivityScenarioRule
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.PlaybackEvent
import com.streamworks.android.data.PlaybackEventQueue
import com.streamworks.android.data.PlaybackReporter
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.ui.PlayerOverlay
import com.streamworks.android.ui.StreamworksTheme
import kotlinx.coroutines.runBlocking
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
    @get:Rule val compose = createComposeRule()

    private val channel = LiveChannelUnderTest { compose.waitForIdle() }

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
        channel.report("outra fonte: parou após $held ms, tocou em $took ms")
        assertEquals("${channel.origin}/b/index.m3u8", channel.url)
        assertTrue("levou $took ms", took < 9_000)
        close()
        channel.session().let {
            assertEquals("uma queda, uma travada: $it", 1, it.stalls)
            assertEquals("trocou de fonte uma vez: $it", 1, it.switches)
        }
    }

    /** Queda durante a pausa espera o play, e o play reabre o canal. */
    @Test
    fun dropDuringPauseWaitsForPlay() {
        open("pausa/live.ts")
        channel.onMain { channel.controller!!.localPlayer.pause() }
        set("pausa", "ended")
        SystemClock.sleep(5_000)
        set("pausa", "on")
        SystemClock.sleep(10_000)
        assertEquals("tocou sem o play", -1L, channel.position())
        channel.onMain { channel.controller!!.localPlayer.play() }
        val took = waitFor(playing = true, 20_000)
        channel.report("pausa: tocou $took ms depois do play")
        assertTrue("levou $took ms", took < 9_000)
        close()
        // Os 15 s pausados não são travada; a reabertura depois do play é.
        channel.session().let { assertTrue("$it", it.stalled_ms!! < 9_000 && it.switches == 0) }
    }

    private fun comesBack(path: String, mode: String, limit: Long) {
        val name = path.substringBefore('/')
        open(path)
        set(name, mode)
        val held = waitFor(playing = false, 30_000)
        SystemClock.sleep(6_000)
        compose.onAllNodesWithText("Tentar", substring = true).fetchSemanticsNodes().let {
            assertTrue("tela de erro durante a queda", it.isEmpty())
        }
        set(name, "on")
        val took = waitFor(playing = true, 40_000)
        channel.report("$path $mode: parou após $held ms, voltou $took ms depois da origem")
        assertTrue("levou $took ms", took < limit)
        close()
        channel.session().let {
            assertEquals("uma queda, uma travada: $it", 1, it.stalls)
            assertEquals("$it", 0, it.switches)
            assertTrue("a origem ficou 6 s fora: $it", it.stalled_ms!! in 4_000..60_000)
            assertTrue("tocou ao menos 16 s antes: $it", it.watched_ms!! >= 16_000)
        }
    }

    private fun open(vararg paths: String) {
        channel.prepare(*paths)
        compose.setContent { channel.Content() }
        channel.settle()
    }

    private fun set(name: String, mode: String) = channel.set(name, mode)
    private fun waitFor(playing: Boolean, timeout: Long) = channel.waitFor(playing, timeout)

    /** Desmonta a tela na main thread antes do encerramento da regra do Compose. */
    private fun close() {
        channel.stop()
        compose.runOnIdle { channel.shown = false }
        compose.waitForIdle()
    }
}

/**
 * O mesmo canal numa atividade comum. A regra do Compose usa um relógio de teste
 * que só anda com a tela em uso, e aqui o app está em segundo plano.
 */
class LiveRecoveryBackgroundTest {
    @get:Rule val activity = ActivityScenarioRule(ComponentActivity::class.java)

    private val channel = LiveChannelUnderTest()

    /** Com a tela apagada nada se recompõe, e a troca de fonte tem de acontecer assim mesmo. */
    @Test
    fun changesSourceWithoutTheScreen() {
        channel.prepare("fundo/index.m3u8", "reserva/index.m3u8")
        activity.scenario.onActivity { it.setContent { channel.Content() } }
        channel.settle()
        activity.scenario.moveToState(Lifecycle.State.CREATED)
        channel.set("fundo", "down")
        channel.waitFor(playing = false, 30_000)
        val took = channel.waitFor(playing = true, 20_000)
        assertEquals("${channel.origin}/reserva/index.m3u8", channel.url)
        // A reserva também cai: volta à primeira, que já está no ar.
        channel.set("fundo", "on")
        channel.set("reserva", "down")
        channel.waitFor(playing = false, 30_000)
        val back = channel.waitFor(playing = true, 40_000)
        assertEquals("${channel.origin}/fundo/index.m3u8", channel.url)
        channel.report("segundo plano: outra fonte em $took ms; com as duas caídas, voltou em $back ms")
        assertTrue("levou $took ms", took < 9_000)
        // A tela que volta adota o que toca, sem reabrir.
        val before = channel.position()
        activity.scenario.moveToState(Lifecycle.State.RESUMED)
        SystemClock.sleep(3_000)
        assertTrue("reabriu ao voltar: $before -> ${channel.position()}", channel.position() > before)
        channel.stop()
    }

    /** Reserva que aceita a conexão e não envia nada tem prazo também sem a tela. */
    @Test
    fun silentSpareGivesWayWithoutTheScreen() {
        channel.prepare("morta/index.m3u8", "muda/live.ts", "viva/index.m3u8")
        channel.set("muda", "stall")
        activity.scenario.onActivity { it.setContent { channel.Content() } }
        channel.settle()
        activity.scenario.moveToState(Lifecycle.State.CREATED)
        channel.set("morta", "down")
        channel.waitFor(playing = false, 30_000)
        val took = channel.waitFor(playing = true, 30_000)
        channel.report("segundo plano: passou pela reserva muda em $took ms")
        assertEquals("${channel.origin}/viva/index.m3u8", channel.url)
        channel.stop()
    }
}

/** Canal sintético na tela do player, com as fontes na ordem pedida. */
private class LiveChannelUnderTest(private val idle: () -> Unit = {}) {
    val origin = InstrumentationRegistry.getArguments().getString("liveOrigin").orEmpty()
    var controller: PlaybackController? = null
    var url by mutableStateOf("")
    var token by mutableStateOf(0L)
    var shown by mutableStateOf(true)
    private lateinit var group: ChannelGroup

    private val reports = InstrumentationRegistry.getInstrumentation().targetContext.cacheDir.resolve("relato-da-queda")

    fun prepare(vararg paths: String) {
        assumeTrue("Execute com liveOrigin", origin.isNotBlank())
        // Guarda os relatos numa pasta do teste; a porta 9 não responde e nada sai da fila.
        reports.deleteRecursively()
        PlaybackReporter.configure(reports, { "http://127.0.0.1:9" }, { "" }, television = false)
        paths.forEach { set(it.substringBefore('/'), "on") }
        val variants = paths.mapIndexed { i, path ->
            ChannelVariant(id = "v$i", title = "Canal", url = "$origin/$path", source = "fonte-$i", quality = "HD", country = "BR")
        }
        group = ChannelGroup(
            key = "canal", display_name = "Canal", brand = "Canal", variant_count = variants.size,
            primary = variants.first(), variants = variants,
        )
        url = variants.first().url
    }

    @Composable
    fun Content() {
        // Com Google Play Services o botão de Cast aparece e exige as cores do tema do app.
        LocalContext.current.setTheme(R.style.AppTheme)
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

    fun stop() = onMain { controller?.stopAndClear() }

    /** A sessão relatada ao fechar (PIPE-08); só pode haver uma. */
    fun session(): PlaybackEvent {
        runBlocking { PlaybackReporter.awaitPendingWritesForTests() }
        val event = PlaybackEventQueue(reports.resolve("playback-events.json")).all().single { it.outcome == "ended" }
        report("sessão: assistiu ${event.watched_ms} ms, parou ${event.stalled_ms} ms em ${event.stalls}, trocou ${event.switches}")
        return event
    }

    /** Espera tocar por tempo bastante para o canal contar como estável. */
    fun settle() {
        waitFor(playing = true, 30_000)
        SystemClock.sleep(16_000)
    }

    fun set(name: String, mode: String) {
        val connection = URL("$origin/ctl/$name/$mode").openConnection() as HttpURLConnection
        assertEquals(204, connection.responseCode)
        connection.disconnect()
    }

    /** Espera a posição avançar (ou parar) em três leituras seguidas. */
    fun waitFor(playing: Boolean, timeout: Long): Long {
        val start = SystemClock.elapsedRealtime()
        var last = position()
        var streak = 0
        while (streak < 3) {
            val elapsed = SystemClock.elapsedRealtime() - start
            assertTrue("o vídeo não ${if (playing) "voltou" else "parou"} em $timeout ms", elapsed < timeout)
            idle()
            SystemClock.sleep(200)
            val now = position()
            streak = if ((now - last in 50..1_000) == playing) streak + 1 else 0
            last = now
        }
        return SystemClock.elapsedRealtime() - start
    }

    fun position(): Long {
        var value = -1L
        onMain { value = controller?.localPlayer?.takeIf { it.isPlaying }?.currentPosition ?: -1L }
        return value
    }

    fun report(text: String) = InstrumentationRegistry.getInstrumentation().sendStatus(
        2, Bundle().apply { putString("liveRecovery", text) },
    )

    fun onMain(block: () -> Unit) = InstrumentationRegistry.getInstrumentation().runOnMainSync(block)
}
