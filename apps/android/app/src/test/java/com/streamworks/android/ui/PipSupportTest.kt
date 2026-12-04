package com.streamworks.android.ui

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PipSupportTest {
    @Test
    fun android7NeverOffersPipEvenIfFeatureIsDeclared() {
        // Regressão: no Android 7 o botão de PiP aparecia e não fazia nada.
        assertFalse(isPipSupported(sdkInt = 24, hasPipFeature = true))
        assertFalse(isPipSupported(sdkInt = 25, hasPipFeature = true))
    }

    @Test
    fun android8AndNewerNeedTheDeviceFeature() {
        assertTrue(isPipSupported(sdkInt = 26, hasPipFeature = true))
        assertTrue(isPipSupported(sdkInt = 37, hasPipFeature = true))
        assertFalse(isPipSupported(sdkInt = 30, hasPipFeature = false))
    }
}
