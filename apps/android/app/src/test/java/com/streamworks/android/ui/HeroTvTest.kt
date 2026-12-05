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

/** Iniciais do cartão sem logo. */
class InitialsTest {
    @Test
    fun skipsWordsThatStartWithPunctuation() {
        // Regressão (caixa, 2026-12-05): "ESPN (1080p)" aparecia como "E(".
        org.junit.Assert.assertEquals("E", initials("ESPN (1080p)"))
        org.junit.Assert.assertEquals("CH", initials("Canal [HD] Hoje"))
        org.junit.Assert.assertEquals("SN", initials("SBT News"))
        org.junit.Assert.assertEquals("SW", initials("  (( ))  "))
        org.junit.Assert.assertEquals("1T", initials("1 TV"))
    }

    @org.junit.Test
    fun `contagem de fontes concorda em número`() {
        // Regressão (caixa, 2026-12-05): o herói e a ficha mostravam "1 fonte(s)".
        org.junit.Assert.assertEquals("1 fonte", sourcesLabel(1))
        org.junit.Assert.assertEquals("2 fontes", sourcesLabel(2))
        org.junit.Assert.assertEquals("0 fontes", sourcesLabel(0))
    }
}
