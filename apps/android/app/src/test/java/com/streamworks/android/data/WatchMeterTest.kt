package com.streamworks.android.data

import com.streamworks.android.data.WatchState.IDLE
import com.streamworks.android.data.WatchState.PLAYING
import com.streamworks.android.data.WatchState.STALLED
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WatchMeterTest {
    private var now = 5_000L
    private val meter = WatchMeter { now }

    private fun during(state: WatchState, ms: Long) {
        meter.set(state)
        now += ms
    }

    @Test fun watchedAndStalledTimeAreSeparate() {
        during(PLAYING, 10_000)
        during(STALLED, 2_000)
        during(PLAYING, 5_000)
        during(STALLED, 1_000)
        assertEquals(WatchSummary(15_000, 3_000, 2, 0), meter.finish())
        assertNull(meter.finish())
    }

    @Test fun nothingCountsBeforeTheFirstPicture() {
        during(STALLED, 9_000)
        during(IDLE, 3_000)
        assertNull(meter.finish())
        during(PLAYING, 1_000)
        assertEquals(WatchSummary(1_000, 0, 0, 0), meter.finish())
    }

    @Test fun pauseIsNeitherWatchedNorStalled() {
        during(PLAYING, 4_000)
        during(IDLE, 60_000)
        during(PLAYING, 1_000)
        assertEquals(WatchSummary(5_000, 0, 0, 0), meter.finish())
    }

    /** Buffer vazio, player parado, outra fonte carregando: uma travada só. */
    @Test fun oneDropIsOneStallWhateverThePlayerGoesThrough() {
        during(PLAYING, 4_000)
        during(STALLED, 700)
        during(IDLE, 0)
        during(STALLED, 1_300)
        meter.switched()
        during(PLAYING, 1_000)
        assertEquals(WatchSummary(5_000, 2_000, 1, 1), meter.finish())
    }

    @Test fun aHiccupNobodySeesIsWatchedTime() {
        during(PLAYING, 1_000)
        during(STALLED, WatchMeter.MIN_STALL_MS - 1)
        during(PLAYING, 1)
        assertEquals(WatchSummary(1_400, 0, 0, 0), meter.finish())
    }

    @Test fun clockGoingBackwardsAddsNothing() {
        during(PLAYING, -500)
        assertEquals(WatchSummary(0, 0, 0, 0), meter.finish())
    }

    @Test fun stateFollowsWhatTheViewerWaitsFor() {
        fun state(playing: Boolean = false, play: Boolean = true, recovering: Boolean = false, seek: Boolean = false, buffering: Boolean = false) =
            watchState(playing, play, recovering, seek, buffering)
        assertEquals(PLAYING, state(playing = true))
        assertEquals("sem dados", STALLED, state(buffering = true))
        assertEquals("queda", STALLED, state(recovering = true))
        assertEquals("queda depois do salto", STALLED, state(recovering = true, seek = true))
        assertEquals("salto", IDLE, state(seek = true, buffering = true))
        assertEquals("pausa na queda", IDLE, state(play = false, recovering = true, buffering = true))
        assertEquals("fim do filme ou tela de erro", IDLE, state())
    }
}
