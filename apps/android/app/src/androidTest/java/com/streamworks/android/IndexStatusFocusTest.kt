package com.streamworks.android

import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.catalog.IndexCapability
import com.streamworks.android.catalog.IndexError
import com.streamworks.android.catalog.NotOfferedReason
import com.streamworks.android.ui.FormFactor
import com.streamworks.android.ui.INDEX_RETRY_LABEL
import com.streamworks.android.ui.IndexStatus
import com.streamworks.android.ui.LocalFormFactor
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.TvFocusIndication
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * CAT-02: o estado do índice de canais no painel de conexões, com controle
 * remoto. As teclas entram pela janela da Activity, como as do D-pad.
 */
@RunWith(AndroidJUnit4::class)
class IndexStatusFocusTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun key(code: Int, times: Int = 1) {
        repeat(times) {
            InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(code)
            compose.waitForIdle()
        }
    }

    @Test
    fun statusTextTakesNoFocusAndTheButtonKeepsItWhileTheAnswerChanges() {
        var capability by mutableStateOf<IndexCapability?>(
            IndexCapability.MobileCatalog(IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING), permanent = true),
        )
        var probing by mutableStateOf(false)
        var categories by mutableStateOf(0)
        var retries = 0
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(
                    LocalFormFactor provides FormFactor.TV,
                    LocalIndication provides TvFocusIndication,
                ) {
                    Column {
                        OutlinedButton(onClick = {}) { Text("Antes") }
                        IndexStatus(capability, categories, probing) {
                            retries += 1
                            probing = true
                        }
                        OutlinedButton(onClick = {}) { Text("Depois") }
                    }
                }
            }
        }
        compose.onNodeWithText("Este servidor não tem o índice de canais. O app usa o catálogo do aparelho.")
            .assertExists()

        // Uma tecla para baixo cada: o texto do estado não é parada de foco.
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Antes").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText(INDEX_RETRY_LABEL).assertIsFocused()

        // OK pede a verificação; o botão continua no lugar e com o foco.
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        assertEquals(1, retries)
        compose.onNodeWithText("Verificando o índice de canais do servidor…").assertExists()
        compose.onNodeWithText(INDEX_RETRY_LABEL).assertIsFocused()

        // A resposta chega: o texto muda e o foco não se perde.
        compose.runOnUiThread {
            probing = false
            categories = 12
            capability = IndexCapability.Available("run-1")
        }
        compose.waitForIdle()
        compose.onNodeWithText("Índice de canais do servidor disponível · 12 categorias.").assertExists()
        compose.onNodeWithText(INDEX_RETRY_LABEL).assertIsFocused()

        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Depois").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_UP)
        compose.onNodeWithText(INDEX_RETRY_LABEL).assertIsFocused()
    }
}
