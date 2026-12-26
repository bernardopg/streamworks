package com.streamworks.android

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.player.LiveDrop
import com.streamworks.android.player.LiveRecovery
import com.streamworks.android.player.LiveSample
import com.streamworks.android.player.LiveStep
import com.streamworks.android.ui.LIVE_ROUND_DELAY_MS
import com.streamworks.android.ui.LIVE_SOURCE_REST_MS
import com.streamworks.android.ui.LiveFallback
import com.streamworks.android.ui.SourceChoice
import com.streamworks.android.ui.liveFallback
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveRecoveryTest {
    private fun ts(position: Long = 0, buffered: Long = 5_000, buffering: Boolean = false, play: Boolean = true, duration: Long = LiveSample.UNKNOWN) =
        LiveSample(buffering, play, position, buffered, durationMs = duration)

    /** Janela HLS de 5 segmentos de 6 s: o Media3 abre a 18 s da borda (12 s na janela). */
    private fun hls(position: Long, buffered: Long = 12_000, buffering: Boolean = false) =
        LiveSample(buffering, true, position, buffered, liveWindow = true, durationMs = 30_000, defaultPositionMs = 12_000)

    private fun onAir(sample: LiveSample = ts()) = LiveRecovery().apply { begin(); ready(0, sample) }

    @Test
    fun droppedChannelReopensAtOnceWhateverTheFormat() {
        for (sample in listOf(ts(), hls(12_000))) {
            val live = onAir(sample)
            assertEquals(LiveStep.Reopen(0), live.failed(60_000, hasAlternative = true))
            assertTrue(live.recovering)
            live.reopened()
            assertEquals(LiveStep.None, live.ready(61_000, sample))
            assertFalse(live.recovering)
        }
    }

    @Test
    fun recordedFileInTheLiveCatalogMayEnd() {
        val live = onAir(ts(duration = 40 * 60_000L))
        assertTrue(live.finite)
        assertFalse(onAir().finite)
        assertEquals(LiveStep.None, live.failed(60_000, hasAlternative = true))
        assertEquals(LiveStep.None, live.tick(90_000, ts(buffering = true), true))
    }

    /** O HLS que volta já com ENDLIST parece arquivo curto; continua sendo o canal. */
    @Test
    fun liveChannelStaysLiveAfterReopeningOnAnEndedPlaylist() {
        val live = onAir(hls(12_000))
        live.failed(60_000, false)
        live.reopened()
        live.ready(61_000, ts(duration = 20 * 60_000L))
        assertTrue(live.failed(62_000, false) is LiveStep.Reopen)
    }

    /** Abrir a lista encerrada tocaria de novo os últimos segundos. */
    @Test
    fun endedPlaylistOnReopenIsNotPlayedAgain() {
        val live = onAir(hls(12_000))
        val ended = ts(duration = 6_000)
        // No ar, o fim marcado ainda tem buffer para tocar.
        assertFalse(live.endedAtOrigin(ended))
        live.failed(60_000, false)
        live.reopened()
        assertTrue(live.endedAtOrigin(ended))
        assertFalse(live.endedAtOrigin(hls(12_000)))
        // Fonte que sempre foi lista com fim (canal em laço) reabre do começo.
        val looped = onAir(ended).apply { failed(60_000, false); reopened() }
        assertFalse(looped.endedAtOrigin(ended))
    }

    @Test
    fun switchesSourceAfterAFewQuickFailuresOrWhenTimeRunsOut() {
        val quick = onAir()
        assertEquals(LiveStep.Reopen(0), quick.failed(20_000, true))
        assertEquals(LiveStep.Reopen(500), quick.failed(20_100, true))
        assertEquals(LiveStep.Reopen(1_500), quick.failed(20_800, true))
        assertEquals(LiveStep.GiveUp, quick.failed(22_500, true))
        assertFalse(quick.recovering)

        val slow = onAir()
        assertEquals(LiveStep.Reopen(0), slow.failed(20_000, true))
        assertEquals(LiveStep.GiveUp, slow.failed(20_001 + LiveRecovery.SWITCH_AFTER_MS, true))
    }

    @Test
    fun onlySourceKeepsTryingWithGrowingWaitUntilTheLimit() {
        val live = onAir()
        val waits = (0 until 8).map { (live.failed(20_000L + it, false) as LiveStep.Reopen).delayMs }
        assertEquals(listOf(0L, 500L, 1_500L, 3_000L, 3_000L, 3_000L, 3_000L, 3_000L), waits)
        assertEquals(LiveStep.Reopen(LiveRecovery.LATE_DELAY_MS), live.failed(20_001 + LiveRecovery.LATE_MS, false))
        assertEquals(LiveStep.GiveUp, live.failed(20_001 + LiveRecovery.PERSIST_MS, false))
    }

    @Test
    fun stablePlaybackForgivesOldFailuresButFlappingDoesNot() {
        val live = onAir()
        var now = 0L
        // Painel que fecha a cada 16 s: cada volta é na hora, até ficar claro que não para.
        repeat(LiveRecovery.MAX_FLAPS) {
            now += LiveRecovery.STABLE_MS + 1_000
            assertEquals(LiveStep.Reopen(0), live.failed(now, true))
            live.reopened()
            live.ready(now, ts())
        }
        assertEquals(LiveStep.GiveUp, live.failed(now + LiveRecovery.STABLE_MS, true))
    }

    /** Quadro seguido de silêncio não é vídeo estável, mesmo com a espera da travada. */
    @Test
    fun stallTimeDoesNotCountAsVideoOnAir() {
        val live = onAir()
        live.tick(10_000, ts(position = 10_000), false)
        live.tick(11_000, ts(position = 10_000, buffering = true), false)
        assertTrue(live.tick(19_000, ts(position = 10_000, buffering = true), false) is LiveStep.Reopen)
        assertEquals(LiveDrop(11_000, stable = false), live.drop)
        live.failed(20_000, false)
        assertNull(live.drop)
        assertEquals(true, onAir().apply { failed(LiveRecovery.STABLE_MS, false) }.drop?.stable)
    }

    @Test
    fun sourceThatNeverPlayedIsLeftToTheScreen() {
        val live = LiveRecovery().apply { begin() }
        assertEquals(LiveStep.None, live.tick(0, ts(buffering = true), true))
        assertEquals(LiveStep.None, live.tick(60_000, ts(buffering = true), true))
        repeat(3) { assertTrue(live.failed(60_000, false) is LiveStep.Reopen) }
        assertEquals(LiveStep.GiveUp, live.failed(60_000, false))
    }

    @Test
    fun stallAndFrozenPictureCountAsADrop() {
        val stalled = onAir()
        assertEquals(LiveStep.None, stalled.tick(1_000, ts(buffering = true), true))
        assertEquals(LiveStep.None, stalled.tick(8_000, ts(buffering = true), true))
        assertEquals(LiveStep.Reopen(0), stalled.tick(9_000, ts(buffering = true), true))

        val frozen = onAir()
        assertEquals(LiveStep.None, frozen.tick(1_000, ts(position = 500), true))
        assertEquals(LiveStep.None, frozen.tick(5_000, ts(position = 500), true))
        assertEquals(LiveStep.Reopen(0), frozen.tick(9_000, ts(position = 500), true))
    }

    @Test
    fun pauseIsNotAStall() {
        val live = onAir()
        live.tick(1_000, ts(position = 500), true)
        assertEquals(LiveStep.None, live.tick(2_000, ts(position = 500, play = false), true))
        assertEquals(LiveStep.None, live.tick(600_000, ts(position = 500, play = false), true))
        assertEquals(LiveStep.None, live.tick(600_500, ts(position = 500), true))
    }

    @Test
    fun rebufferLeavingTheChannelBehindJumpsToTheEdge() {
        val live = onAir(hls(12_000))
        live.tick(1_000, hls(12_000, buffering = true), true)
        assertEquals(LiveStep.ToLiveEdge, live.ready(4_000, hls(1_000)))
        // Dentro de um segmento da posição normal não há o que saltar.
        live.tick(5_000, hls(8_000, buffering = true), true)
        assertEquals(LiveStep.None, live.ready(6_000, hls(8_000)))
        // Quem pausou escolheu o atraso.
        live.hold()
        live.tick(7_000, hls(1_000, buffering = true), true)
        assertEquals(LiveStep.None, live.ready(8_000, hls(1_000)))
    }

    @Test
    fun accumulatedDelayIsSpentWithSpeedNotWithACut() {
        val live = onAir()
        assertEquals(LiveStep.Speed(LiveRecovery.CHASE_SPEED), live.tick(1_000, ts(1, buffered = 20_000), true))
        assertEquals(LiveStep.None, live.tick(2_000, ts(2, buffered = 9_000), true))
        assertEquals(LiveStep.Speed(1f), live.tick(3_000, ts(3, buffered = 6_000), true))

        val window = onAir(hls(12_000))
        assertEquals(LiveStep.Speed(LiveRecovery.CHASE_SPEED), window.tick(1_000, hls(1_000, buffered = 20_000), true))
        assertEquals(LiveStep.Speed(1f), window.tick(2_000, hls(7_000, buffered = 20_000), true))
        // Pouco buffer: acelerar trocaria atraso por travada.
        assertEquals(LiveStep.None, window.tick(3_000, hls(1_001, buffered = 3_000), true))
        // Arquivo curto em laço enche o buffer sem estar atrasado.
        assertEquals(LiveStep.None, onAir(ts(duration = 60_000)).tick(1_000, ts(1, buffered = 40_000, duration = 60_000), true))
    }

    private fun v(url: String, quality: String, country: String = "BR") =
        ChannelVariant(id = url, title = "SporTV", url = url, country = country, quality = quality)

    private val variants = listOf(v("4k-1", "4K"), v("4k-2", "4K"), v("fhd", "FHD"), v("hd", "HD"), v("pt", "4K", "PT"))
    private val group = ChannelGroup(key = "SPORTV", display_name = "SporTV", brand = "SPORTV", primary = variants[0], variants = variants)

    @Test
    fun liveFallbackGoesRoundTheListAndPrefersTheSameQuality() {
        assertEquals("4k-1", SourceChoice.nextLive(group, "4k-2", emptySet())?.url)
        assertEquals("fhd", SourceChoice.nextLive(group, "4k-2", setOf("4k-1"))?.url)
        assertEquals("hd", SourceChoice.nextLive(group, "4k-2", setOf("4k-1", "fhd"))?.url)
        assertEquals("pt", SourceChoice.nextLive(group, "4k-2", setOf("4k-1", "fhd", "hd"))?.url)
        assertNull(SourceChoice.nextLive(group, "4k-2", setOf("4k-1", "fhd", "hd", "pt")))
        assertEquals("4k-1", SourceChoice.nextLive(group, "saiu-do-catalogo", emptySet())?.url)
    }

    @Test
    fun withEverySourceDownTheOldestFailureIsRetriedAfterAPause() {
        val now = 500_000L
        assertEquals(LiveFallback("4k-2", 0), liveFallback(group, "4k-1", mapOf("4k-1" to now), now))
        val failed = variants.mapIndexed { i, it -> it.url to now - 1_000L * (i + 1) }.toMap()
        assertEquals(LiveFallback("pt", LIVE_ROUND_DELAY_MS), liveFallback(group, "4k-1", failed, now))
        // Descansou: volta a valer na hora.
        assertEquals(LiveFallback("4k-2", 0), liveFallback(group, "4k-1", failed + ("4k-2" to now - LIVE_SOURCE_REST_MS), now))
        val single = group.copy(variants = variants.take(1))
        assertEquals(LiveFallback("4k-1", LIVE_ROUND_DELAY_MS), liveFallback(single, "4k-1", mapOf("4k-1" to now), now))
    }
}
