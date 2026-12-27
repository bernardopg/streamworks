package com.streamworks.android.ui

import com.streamworks.android.data.VodSeason
import com.streamworks.android.data.VodTitle
import com.streamworks.android.player.CaptionSize
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Próximo episódio (UX-08): qual é e quando entra. */
class UpNextTest {
    private fun episode(number: Int?, season: Int = 1) = VodTitle(id = "s${season}e$number", title = "Episódio $number", season = season, episode = number)

    @Test
    fun countsDownDuringTheCreditsAndSwitchesAtTheEnd() {
        val clock = UpNextClock()
        val duration = 1_800_000L
        assertNull(clock.tick(0, 0, duration, ended = false))
        assertNull(clock.tick(0, duration - 20_001, duration, ended = false))
        assertEquals(20, clock.tick(0, duration - 20_000, duration, ended = false))
        assertEquals(1, clock.tick(19_600, duration - 400, duration, ended = false))
        // A posição alcança a duração antes de o player dizer que acabou.
        assertEquals(1, clock.tick(20_000, duration + 50, duration, ended = false))
        assertEquals(0, clock.tick(20_050, duration, duration, ended = true))
    }

    @Test
    fun jumpingStraightToTheEndStillLeavesTimeToCancel() {
        val clock = UpNextClock()
        assertNull(clock.tick(1_000, 60_000, 1_800_000, ended = false))
        assertEquals(8, clock.tick(2_000, 1_800_000, 1_800_000, ended = true))
        assertEquals(5, clock.tick(5_500, 1_800_000, 1_800_000, ended = true))
        assertEquals(0, clock.tick(10_000, 1_800_000, 1_800_000, ended = true))
    }

    @Test
    fun skippingThroughTheCreditsDoesNotSwitchAtOnce() {
        val clock = UpNextClock()
        // Avançou para 3 s antes do fim: a contagem não promete menos que o aviso mínimo.
        assertEquals(8, clock.tick(0, 1_797_000, 1_800_000, ended = false))
        assertEquals(5, clock.tick(3_000, 1_800_000, 1_800_000, ended = true))
        assertEquals(0, clock.tick(8_000, 1_800_000, 1_800_000, ended = true))
    }

    @Test
    fun seekingBackHidesTheCardAndRestartsTheCount() {
        val clock = UpNextClock()
        assertEquals(10, clock.tick(0, 1_790_000, 1_800_000, ended = false))
        assertNull(clock.tick(0, 900_000, 1_800_000, ended = false))
        assertEquals(8, clock.tick(50_000, 1_800_000, 1_800_000, ended = true))
    }

    @Test
    fun unknownOrShortDurationNeverCountsBeforeTheEnd() {
        val clock = UpNextClock()
        assertNull(clock.tick(0, 5_000, 0, ended = false))
        assertNull(clock.tick(0, 25_000, 30_000, ended = false))
    }

    @Test
    fun nextEpisodeSkipsGapsAndStopsAtTheEndOfTheSeason() {
        val items = listOf(episode(4), episode(1), episode(2), episode(null))
        assertEquals("s1e2", nextInSeason(items, episode(1))?.id)
        assertEquals("s1e4", nextInSeason(items, episode(2))?.id)
        assertNull(nextInSeason(items, episode(4)))
        assertNull(nextInSeason(items, episode(null)))
    }

    @Test
    fun nextSeasonIgnoresSpecials() {
        val seasons = listOf(VodSeason(3), VodSeason(1), VodSeason(0))
        assertEquals(3, nextSeason(seasons, 1))
        assertNull(nextSeason(seasons, 3))
        assertNull(nextSeason(seasons, 0))
        assertNull(nextSeason(seasons, null))
    }

    @Test
    fun unknownCaptionSizeFallsBackToMedium() {
        assertEquals(CaptionSize.LARGE, CaptionSize.of("l"))
        assertEquals(CaptionSize.MEDIUM, CaptionSize.of(""))
        assertEquals(CaptionSize.MEDIUM, CaptionSize.of("xl"))
    }
}
