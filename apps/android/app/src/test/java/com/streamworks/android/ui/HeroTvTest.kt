package com.streamworks.android.ui

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Herói da TV (ATV-05): quando o destaque pode trocar sozinho. */
class HeroTvTest {
    @Test
    fun lowTierNeverAutoAdvances() {
        // Caixa de 1 GB: sem crossfade periódico gastando quadros.
        assertFalse(heroAutoAdvance(DeviceTier.LOW, poolSize = 5, focusInside = false, pressed = false))
    }

    @Test
    fun focusOrTouchFreezesTheHero() {
        // Regressão: o canal trocava sob o foco e o OK abria outro canal.
        assertFalse(heroAutoAdvance(DeviceTier.MID, poolSize = 5, focusInside = true, pressed = false))
        assertFalse(heroAutoAdvance(DeviceTier.HIGH, poolSize = 5, focusInside = false, pressed = true))
    }

    @Test
    fun advancesOnlyWithMoreThanOneHighlight() {
        assertTrue(heroAutoAdvance(DeviceTier.MID, poolSize = 2, focusInside = false, pressed = false))
        assertFalse(heroAutoAdvance(DeviceTier.HIGH, poolSize = 1, focusInside = false, pressed = false))
    }
}
