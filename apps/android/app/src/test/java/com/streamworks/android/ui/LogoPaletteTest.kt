package com.streamworks.android.ui

import androidx.compose.ui.graphics.luminance
import org.junit.Assert.*
import org.junit.Test

class LogoPaletteTest {
    @Test fun transparentBorderDoesNotOutvoteOpaqueLogo() {
        val red = 0xffff0000.toInt()
        val blue = 0xff0000ff.toInt()
        assertEquals(LogoPalette(red, blue), logoPalette(IntArray(64) + intArrayOf(blue, red, red)))
        assertNull(logoPalette(IntArray(64)))
        assertNotEquals(red, logoPalette(intArrayOf(red))!!.secondary)
    }

    @Test fun onlyCutOutDarkLogoAsksForALightPlate() {
        val black = 0xff000000.toInt()
        val white = 0xffffffff.toInt()
        val clear = IntArray(8)
        val cutOut = logoPalette(clear + IntArray(8) { black })!!
        assertTrue(cutOut.darkInk)
        assertTrue(cutOut.plate().all { it.luminance() > .5f })
        // O fundo de quem recebe texto claro continua escuro.
        assertTrue(cutOut.backdrop().all { it.luminance() < .1f })
        // Tinta clara, ou fundo preto próprio: nada muda.
        assertFalse(logoPalette(clear + IntArray(8) { white })!!.darkInk)
        assertFalse(logoPalette(IntArray(16) { black })!!.darkInk)
        assertTrue(logoPalette(IntArray(16) { white })!!.plate().all { it.luminance() < .1f })
    }

    @Test fun recentUrlSurvivesEviction() {
        val cache = PaletteCache(2)
        val colors = LogoPalette(1, 2)
        cache["a"] = colors
        cache["b"] = colors
        assertEquals(colors, cache["a"])
        cache["c"] = colors
        assertNull(cache["b"])
        assertEquals(colors, cache["a"])
    }
}
