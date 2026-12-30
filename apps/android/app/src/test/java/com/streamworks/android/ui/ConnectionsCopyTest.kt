package com.streamworks.android.ui

import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.pressKey
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ConnectionsCopyTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @org.junit.Before fun dpad() {
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().setInTouchMode(false)
        compose.runOnUiThread { compose.activity.window.decorView.requestFocusFromTouch() }
    }
    private var url by mutableStateOf("https://tv.invalid")
    private var error by mutableStateOf<String?>(null)
    private var phase by mutableStateOf(SyncPhase.DONE)
    private var saved = ""

    private fun open(device: FormFactor = FormFactor.TV) {
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides device) {
                    Column(Modifier.verticalScroll(rememberScrollState())) {
                        ControlRoomPanel(url, false, error, { address, _, _ -> saved = address }, { url = "" }, true)
                        ConnectionPanel(
                            url, CatalogSnapshot(1, 1, 1, emptyList(), emptyMap(), emptyMap(), origin = "published"),
                            SyncProgress(phase), preferencesSync = error, onCinema = {},
                            checkServer = { _, _ ->
                                kotlinx.coroutines.delay(500)
                                com.streamworks.android.data.serverResponseLabel(200)
                            },
                        )
                    }
                }
            }
        }
        compose.mainClock.advanceTimeBy(200)
    }

    /** Na caixa, o catálogo ficou pronto no meio da digitação e o endereço se perdeu. */
    @Test fun readyCatalogWaitsForTheOpenConnectionForm() {
        // Sem rede validada, a sincronização espera os 20 s de NETWORK_WAIT_MS antes
        // de baixar, e o prazo de 30 s abaixo estourava num runner lento.
        val connectivity = compose.activity.getSystemService(android.net.ConnectivityManager::class.java)
        val network = org.robolectric.shadows.ShadowNetworkCapabilities.newInstance()
        org.robolectric.Shadows.shadowOf(network).addCapability(android.net.NetworkCapabilities.NET_CAPABILITY_INTERNET)
        org.robolectric.Shadows.shadowOf(network).addCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        org.robolectric.Shadows.shadowOf(connectivity).setNetworkCapabilities(connectivity.activeNetwork, network)
        val gate = java.util.concurrent.CountDownLatch(1)
        mockwebserver3.MockWebServer().use { server ->
            server.dispatcher = object : mockwebserver3.Dispatcher() {
                override fun dispatch(request: mockwebserver3.RecordedRequest): mockwebserver3.MockResponse {
                    gate.await(30, java.util.concurrent.TimeUnit.SECONDS)
                    return mockwebserver3.MockResponse.Builder().code(200)
                        .body("#EXTM3U\n#EXTINF:-1 group-title=\"Notícias\",Canal Local\nhttps://fixture.invalid/l.m3u8\n").build()
                }
            }
            server.start()
            val source = com.streamworks.android.catalog.SourceSpec(
                name = "lista", url = server.url("/lista.m3u").toString(), group = "brasil",
            )
            val vm = compose.runOnUiThread { CatalogViewModel(compose.activity.application, null) { listOf(source) } }
            try {
                compose.setContent {
                    StreamworksTheme { CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) { StreamworksRoot(vm) } }
                }
                compose.onNodeWithText("Sem servidor", substring = true).performClick()
                compose.onNodeWithText("Endereço do servidor").performScrollTo().performClick()
                compose.onNodeWithText("7").performClick()
                compose.onNodeWithText("Concluir").performClick()
                gate.countDown()
                compose.waitUntil(30_000) { vm.snapshot.value != null }
                compose.onNodeWithText("Endereço do servidor · 7").assertExists()
                compose.onNodeWithText("Catálogo pronto.", substring = true).assertExists()
                compose.runOnUiThread { compose.activity.onBackPressedDispatcher.onBackPressed() }
                compose.waitForIdle()
                compose.onNodeWithText("Endereço do servidor · 7").assertDoesNotExist()
                compose.onNodeWithText("Catálogo pronto.", substring = true).assertDoesNotExist()
                compose.onNodeWithText("Ao vivo").assertExists()
            } finally {
                gate.countDown()
            }
        }
    }

    @Test fun savedServerAndLocalModeShowWhatTheAppUses() {
        open()
        compose.onNodeWithText("Servidor salvo · tv.invalid").assertExists()
        compose.onNodeWithText("Catálogo baixado do servidor. Para saber se ele está disponível agora, teste a conexão.").assertExists()
        val disconnect = compose.onNodeWithText("Usar sem servidor")
        disconnect.performSemanticsAction(SemanticsActions.RequestFocus)
        disconnect.assertIsFocused()
        pressKey(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.mainClock.advanceTimeBy(200)
        compose.onNodeWithText("Sem servidor · o app monta o catálogo neste aparelho").assertExists()
        compose.onNodeWithText("Conectar").assertIsFocused()
        compose.onNodeWithText("Testar conexão").assertDoesNotExist()
    }

    @Test fun onlyAnExplicitSuccessfulCheckShowsConnected() {
        open()
        compose.onNodeWithText("Conectado.", substring = true).assertDoesNotExist()
        compose.onNodeWithText("Testar conexão").performSemanticsAction(SemanticsActions.RequestFocus)
        compose.mainClock.autoAdvance = false
        pressKey(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.mainClock.advanceTimeBy(160)
        compose.onNodeWithText("Testando conexão…").assertIsFocused()
        compose.mainClock.advanceTimeBy(600)
        compose.mainClock.autoAdvance = true
        compose.onNodeWithText("Testar conexão").assertIsFocused()
        compose.onNodeWithText("Último teste: Conectado. O catálogo está liberado para este aparelho.").assertExists()
    }

    @Test fun errorsGiveNextStepsAndHideTechnicalDetails() {
        error = "HTTP 502 java.io.IOException"
        phase = SyncPhase.ERROR
        open()
        compose.onNodeWithText("Não foi possível atualizar o catálogo. Confira a internet e tente de novo.").assertExists()
        compose.onNodeWithText("Confira o endereço do servidor. Ele deve começar com https:// ou http://.").assertExists()
        compose.onNodeWithText("Não foi possível atualizar os favoritos. Confira o acesso ao servidor e tente de novo.").assertExists()
        compose.onNodeWithText("HTTP", substring = true).assertDoesNotExist()
    }

    @Test fun eachTvActionAcceptsFocus() {
        open()
        for (label in listOf("Conectar", "Abrir Tailscale ou ajustes de VPN", "Testar conexão", "Verificar canais",
            "Atualizar favoritos com o Hub", CINEMA_BUTTON, "Estado do servidor")) {
            compose.onNodeWithText(label).performSemanticsAction(SemanticsActions.RequestFocus).assertIsFocused()
            compose.mainClock.advanceTimeBy(200)
        }
    }

    @Test fun phoneKeepsEditableAddressAndSaveAction() {
        open(FormFactor.PHONE)
        compose.onNodeWithText(url).performTextReplacement("https://novo.invalid")
        compose.onNodeWithText("Conectar").performClick()
        compose.runOnIdle { assertEquals("https://novo.invalid", saved) }
    }
}
