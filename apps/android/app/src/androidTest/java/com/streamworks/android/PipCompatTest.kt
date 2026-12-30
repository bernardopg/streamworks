package com.streamworks.android

import android.os.Build
import android.os.SystemClock
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.player.PipState
import com.streamworks.android.ui.enterPip
import com.streamworks.android.ui.isPipSupported
import com.streamworks.android.ui.updatePipEligibility
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * ATV-01: o mesmo APK roda do Android 7.0 (sem PictureInPictureParams) ao 17.
 * Abaixo da API 26 o PiP é no-op e não pode derrubar o app; a partir dela a
 * Activity real entra em PiP.
 */
@RunWith(AndroidJUnit4::class)
class PipCompatTest {
    @get:Rule val localNetwork = localNetworkGranted()

    @Test
    fun pipIsNoOpBelowApi26AndEntersPipFromApi26() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                updatePipEligibility(activity, true)
                enterPip(activity)
            }
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
                scenario.onActivity { activity ->
                    // O botão de PiP do player depende disto: some no Android 7.
                    assertFalse(isPipSupported(activity))
                    assertFalse(activity.isFinishing)
                    assertFalse(activity.isInPictureInPictureMode)
                }
            } else {
                var supported = false
                scenario.onActivity { supported = isPipSupported(it) }
                assertTrue("aparelho API ${Build.VERSION.SDK_INT} sem FEATURE_PICTURE_IN_PICTURE", supported)
                val deadline = SystemClock.uptimeMillis() + 10_000
                var inPip = false
                while (!inPip && SystemClock.uptimeMillis() < deadline) {
                    scenario.onActivity { inPip = it.isInPictureInPictureMode }
                    if (!inPip) SystemClock.sleep(200)
                }
                assertTrue("a Activity não entrou em PiP na API ${Build.VERSION.SDK_INT}", inPip)
            }
            scenario.onActivity { updatePipEligibility(it, false) }
        }
    }

    @Test
    fun leavingTheAppWithPlayerOpenNeverCrashesOnAnyApi() {
        // HOME com o player aberto chama onUserLeaveHint: no Android 7 ele não
        // pode tocar em PictureInPictureParams (não existe), no 8–11 pede PiP
        // e do 12 em diante o sistema entra sozinho.
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            PipState.eligible = true
            try {
                scenario.onActivity { activity ->
                    InstrumentationRegistry.getInstrumentation().callActivityOnUserLeaving(activity)
                    assertFalse(activity.isFinishing)
                }
            } finally {
                PipState.eligible = false
            }
        }
    }
}
