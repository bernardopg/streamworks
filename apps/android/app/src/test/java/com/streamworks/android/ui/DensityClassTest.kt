package com.streamworks.android.ui

import com.streamworks.android.ui.theme.DensityClass
import com.streamworks.android.ui.theme.densityClassFor
import org.junit.Assert.assertEquals
import org.junit.Test

class DensityClassTest {
    @Test
    fun touchUsesAvailableWidth() {
        for (width in listOf(0, 320, 599)) {
            assertEquals(DensityClass.COMPACT, densityClassFor(width, FormFactor.PHONE))
        }
        for (width in listOf(600, 601, 840, 1100)) {
            assertEquals(DensityClass.MEDIUM, densityClassFor(width, FormFactor.PHONE))
        }
    }

    @Test
    fun tvTakesPrecedenceEvenInPictureInPicture() {
        for (width in listOf(0, 320, 599, 600, 601, 1280)) {
            assertEquals(DensityClass.TV, densityClassFor(width, FormFactor.TV))
        }
    }
}
