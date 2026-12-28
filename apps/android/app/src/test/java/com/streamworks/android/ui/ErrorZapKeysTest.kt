package com.streamworks.android.ui

import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Row
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.performSemanticsAction
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.pressKey
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ErrorZapKeysTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun channelKeysLeaveTheFailedChannelAndTheButtonsStillWork() {
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().setInTouchMode(false)
        compose.runOnUiThread { compose.activity.window.decorView.requestFocusFromTouch() }
        val steps = mutableListOf<Int>()
        var closed = 0
        compose.setContent {
            StreamworksTheme {
                Row(Modifier.errorZapKeys { steps += it }) {
                    PlayerTextButton(Icons.Filled.Refresh, "Tentar de novo", primary = false) {}
                    PlayerTextButton(Icons.Filled.Close, "Fechar", primary = false) { closed++ }
                }
            }
        }
        compose.onNodeWithText("Tentar de novo").performSemanticsAction(SemanticsActions.RequestFocus)
        listOf(
            KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN,
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_RIGHT,
        ).forEach { pressKey(it); compose.waitForIdle() }
        assertEquals(listOf(1, -1, 1, -1), steps)
        compose.onNodeWithText("Fechar").assertIsFocused()
        pressKey(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals(1, closed) }
    }
}
