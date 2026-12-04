package com.streamworks.android.ui

import android.content.res.Configuration
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TvModeTest {
    @Test
    fun uiModeTelevisionAloneMeansTv() {
        assertTrue(isTelevision(Configuration.UI_MODE_TYPE_TELEVISION, hasLeanback = false, hasLeanbackOnly = false))
    }

    @Test
    fun cheapBoxWithOnlyLeanbackOnlyFeatureIsTv() {
        // Caixa de referência: declara leanback_only e touchscreen, não leanback.
        assertTrue(isTelevision(Configuration.UI_MODE_TYPE_NORMAL, hasLeanback = false, hasLeanbackOnly = true))
    }

    @Test
    fun leanbackFeatureMeansTvEvenWithoutTelevisionUiMode() {
        assertTrue(isTelevision(Configuration.UI_MODE_TYPE_UNDEFINED, hasLeanback = true, hasLeanbackOnly = false))
    }

    @Test
    fun phoneAndTabletAreNotTv() {
        assertFalse(isTelevision(Configuration.UI_MODE_TYPE_NORMAL, hasLeanback = false, hasLeanbackOnly = false))
        assertFalse(isTelevision(Configuration.UI_MODE_TYPE_UNDEFINED, hasLeanback = false, hasLeanbackOnly = false))
        assertFalse(isTelevision(Configuration.UI_MODE_TYPE_CAR, hasLeanback = false, hasLeanbackOnly = false))
    }

    @Test
    fun leanbackOnlyFeatureNameMatchesPlatform() {
        assertEquals("android.software.leanback_only", FEATURE_LEANBACK_ONLY)
    }

    @Test
    fun focusVeilIsVisibleAndPressIsStronger() {
        // Véu de foco abaixo de 0,15 some sobre SW.Surface (o ripple padrão).
        assertTrue(TV_FOCUS_VEIL_ALPHA >= 0.15f)
        assertTrue(TV_PRESS_VEIL_ALPHA > TV_FOCUS_VEIL_ALPHA)
    }

    @Test
    fun tvIndicationIsStableSoComposeReusesTheNode() {
        // IndicationNodeFactory com equals instável recriaria o nó de foco a
        // cada recomposição (custo por tecla na caixa de 1 GB).
        assertTrue(TvFocusIndication == TvFocusIndication)
        assertEquals(TvFocusIndication.hashCode(), TvFocusIndication.hashCode())
        assertFalse(TvFocusIndication.equals(Any()))
    }

    @Test
    fun focusMemoryStartsEmpty() {
        val memory = FocusMemory()
        assertEquals(null, memory.last)
        assertEquals(null, memory.focused)
    }

    @Test
    fun focusReturnWaitsLongerThanItNeedsToBeStable() {
        assertTrue(FOCUS_RETURN_MAX_FRAMES > FOCUS_RETURN_STABLE_FRAMES)
        assertTrue(FOCUS_RETURN_STABLE_FRAMES >= 2)
    }
}
