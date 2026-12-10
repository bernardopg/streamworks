package com.streamworks.android

import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Text
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.assertIsNotFocused
import androidx.compose.ui.test.isFocused
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.ui.CatalogDrawer
import com.streamworks.android.ui.FormFactor
import com.streamworks.android.ui.LocalFormFactor
import com.streamworks.android.ui.PlayerSettingsSheet
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.TvFocusIndication
import com.streamworks.android.ui.focusHalo
import kotlinx.coroutines.launch
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * ATV-04: ajustes do player e gaveta de navegação com o controle remoto. As
 * teclas entram pela janela, como as do D-pad (ver [TvFocusTest]).
 */
@RunWith(AndroidJUnit4::class)
class TvOverlayFocusTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun key(code: Int, times: Int = 1) {
        repeat(times) {
            InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(code)
            compose.waitForIdle()
        }
    }

    @Composable
    private fun Tv(content: @Composable () -> Unit) {
        StreamworksTheme {
            CompositionLocalProvider(
                LocalFormFactor provides FormFactor.TV,
                LocalIndication provides TvFocusIndication,
            ) { content() }
        }
    }

    @Composable
    private fun FocusButton(label: String, modifier: Modifier = Modifier, onClick: () -> Unit = {}) {
        Text(label, modifier.padding(8.dp).focusHalo(8).clickable(onClick = onClick).padding(8.dp))
    }

    private val channel: ChannelGroup = run {
        val variants = listOf(
            ChannelVariant(id = "fhd", title = "Canal FHD", url = "https://fixture.invalid/fhd.m3u8", source = "fonte-a", quality = "FHD"),
            ChannelVariant(id = "hd", title = "Canal HD", url = "https://fixture.invalid/hd.m3u8", source = "fonte-b", quality = "HD"),
            ChannelVariant(id = "sd", title = "Canal SD", url = "https://fixture.invalid/sd.m3u8", source = "fonte-c", quality = "SD"),
        )
        ChannelGroup(
            key = "canal",
            display_name = "Canal Fixture",
            brand = "Canal",
            group = "Esportes",
            variant_count = variants.size,
            primary = variants.first(),
            variants = variants,
        )
    }

    @Test
    fun playerSettingsOpenOnCurrentQualityAndBackReturnsToGear() {
        var open by mutableStateOf(false)
        var picked = ""
        compose.setContent {
            Tv {
                Column(Modifier.fillMaxSize()) {
                    FocusButton("Engrenagem") { open = true }
                    FocusButton("Outro controle")
                }
                if (open) {
                    PlayerSettingsSheet(
                        player = null,
                        group = channel,
                        currentUrl = "https://fixture.invalid/hd.m3u8",
                        onPickVariant = { picked = it; open = false },
                        onReport = {},
                        onDismiss = { open = false },
                    )
                }
            }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Engrenagem").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertTrue(open) }
        // O foco abre na qualidade que está tocando, não fica atrás da folha.
        compose.onNodeWithText("HD").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("SD").assertIsFocused()
        // A folha é outra janela: a engrenagem segue marcada na janela de trás.
        // O que prova o confinamento é o foco continuar numa linha da folha.
        key(KeyEvent.KEYCODE_DPAD_UP)
        compose.onNodeWithText("HD").assertIsFocused()
        for (code in listOf(KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_LEFT)) {
            key(code)
            compose.onNodeWithText("FHD").assertIsFocused()
        }
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle {
            assertFalse(open)
            assertEquals("https://fixture.invalid/fhd.m3u8", picked)
        }
        compose.onNodeWithText("Engrenagem").assertIsFocused()

        // Voltar fecha a folha e devolve o foco à engrenagem.
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithText("HD").assertIsFocused()
        key(KeyEvent.KEYCODE_BACK)
        compose.runOnIdle { assertFalse(open) }
        compose.onNodeWithText("Engrenagem").assertIsFocused()
    }

    @Test
    fun drawerTakesFocusTrapsDpadAndBackReturnsToMenu() {
        var opened = false
        var picked = ""
        compose.setContent {
            Tv {
                val drawer = rememberDrawerState(DrawerValue.Closed)
                val scope = rememberCoroutineScope()
                val menu = remember { FocusRequester() }
                ModalNavigationDrawer(
                    drawerState = drawer,
                    drawerContent = {
                        CatalogDrawer(
                            categories = emptyList(), selectedCategory = null, homeFocus = null,
                            onHome = { picked = "home"; scope.launch { drawer.close() } },
                            onCategory = {}, onFavorites = { picked = "favoritos" }, onRecents = {},
                            onConnection = {}, onSync = {}, onDiagnostics = {},
                            open = drawer.isOpen,
                            onClose = { scope.launch { drawer.close() } },
                            returnFocus = menu,
                        )
                    },
                ) {
                    // À direita, fora da gaveta aberta, no celular (~412 dp) e na
                    // TV (1280 dp). Com um recuo fixo de 400 dp o menu ficava
                    // fora da tela do celular e não recebia foco.
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopEnd) {
                        Column {
                            FocusButton("Menu", Modifier.focusRequester(menu)) {
                                opened = true
                                scope.launch { drawer.open() }
                            }
                            FocusButton("Cartão")
                        }
                    }
                }
            }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Menu").assertIsFocused()
        // Fechada, a gaveta fica fora da tela e não recebe o foco.
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        compose.onNodeWithText("Início").assertIsNotFocused()
        compose.onNode(isFocused()).assertExists()

        compose.onNodeWithText("Menu").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertTrue(opened) }
        compose.waitForIdle()
        compose.onNodeWithText("Início").assertIsFocused()
        for (code in listOf(
            KeyEvent.KEYCODE_DPAD_RIGHT, KeyEvent.KEYCODE_DPAD_RIGHT, KeyEvent.KEYCODE_DPAD_UP,
            KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_RIGHT,
        )) {
            key(code)
            compose.onNodeWithText("Menu").assertIsNotFocused()
            compose.onNodeWithText("Cartão").assertIsNotFocused()
        }
        // Voltar fecha a gaveta e o foco volta ao botão de menu.
        key(KeyEvent.KEYCODE_BACK)
        compose.waitForIdle()
        compose.onNodeWithText("Menu").assertIsFocused()
        assertEquals("", picked)
    }
}
