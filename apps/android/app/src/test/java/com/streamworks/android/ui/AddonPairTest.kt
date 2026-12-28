package com.streamworks.android.ui

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import com.streamworks.android.data.AddonPairCode
import com.streamworks.android.data.AddonPairService
import com.streamworks.android.data.AddonPairStatus
import com.streamworks.android.data.RemoteHubClient
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class AddonPairTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val url = "https://cinema.invalid/manifest.json"
    private val finishes = mutableListOf<Boolean>()
    private val installed = mutableListOf<String>()
    private var refreshed = 0
    private var starts = 0
    private var polls = 0
    private var page = "https://hub.invalid/app/#/addon-code/KTR4X9"
    private var seconds = 300
    private val service = object : AddonPairService {
        override suspend fun startPair(): AddonPairCode {
            starts++
            return AddonPairCode("KTR4X9", "bilhete", page, seconds, 3)
        }
        override suspend fun pairStatus(ticket: String): AddonPairStatus {
            assertEquals("bilhete", ticket)
            polls++
            return if (polls == 1) AddonPairStatus("waiting") else AddonPairStatus("received", url)
        }
        override suspend fun finishPair(ticket: String, installed: Boolean) {
            finishes += installed
        }
    }

    private fun show(refuse: Boolean = false) {
        compose.mainClock.autoAdvance = false
        compose.setContent {
            AddonPairContent(service, { if (refuse) error("recusado") else installed += it }, { refreshed++ }, {})
        }
        compose.mainClock.advanceTimeBy(120)
    }

    @Test fun waitsForTheCodeAndAcknowledgesOnlyAfterInstall() {
        show()
        compose.onNodeWithText("KTR4X9").assertExists()
        compose.onNodeWithContentDescription("QR para enviar o addon").assertExists()
        compose.onNodeWithText("bilhete", substring = true).assertDoesNotExist()
        assertEquals(0, polls)
        compose.mainClock.advanceTimeBy(3100)
        assertEquals(1, polls)
        assertTrue(installed.isEmpty())
        compose.mainClock.advanceTimeBy(3100)
        compose.onNodeWithText("Addon instalado.").assertExists()
        compose.onNodeWithText(url, substring = true).assertDoesNotExist()
        assertEquals(listOf(url), installed)
        assertEquals(listOf(true), finishes)
        assertEquals(1, refreshed)
    }

    @Test fun expiresEvenWithoutPageAndOffersANewCode() {
        seconds = 1
        page = ""
        show()
        compose.onNodeWithContentDescription("QR para enviar o addon").assertDoesNotExist()
        compose.onNodeWithText("KTR4X9").assertExists()
        compose.mainClock.advanceTimeBy(1100)
        compose.onNodeWithText("Código expirado.").assertExists()
        // A segunda sessão tem o prazo normal. Deixe a regra processar o
        // clique e recompor antes de consultar a nova sessão.
        seconds = 300
        compose.mainClock.autoAdvance = true
        compose.onNodeWithText("Gerar novo código").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("KTR4X9").assertExists()
        assertEquals(2, starts)
        assertEquals(0, polls)
    }

    @Test fun rejectsInstallationAndDoesNotRefresh() {
        show(refuse = true)
        compose.mainClock.advanceTimeBy(6200)
        compose.onNodeWithText("Instalação recusada.").assertExists()
        assertEquals(listOf(false), finishes)
        assertEquals(0, refreshed)
    }

    @Test fun postsSecretsOnlyInTheBodyAndAcceptsMissingOptionalFields() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val client = RemoteHubClient(server.url("/catalog/").toString())
            for (body in listOf(
                """{"ok":true,"code":"KTR4X9","ticket":"bilhete","expires_in":300}""",
                """{"ok":true,"status":"received","url":"$url"}""",
                """{"ok":true}""",
                """{"ok":true,"status":"installed"}""",
            )) server.enqueue(MockResponse.Builder().body(body).build())
            val code = client.startPair()
            assertEquals("", code.page_url)
            val result = client.pairStatus(code.ticket)
            client.addonInstall(result.url)
            client.finishPair(code.ticket, true)
            val calls = List(4) { server.takeRequest() }
            assertTrue(calls.all { it.method == "POST" && it.url.query == null })
            assertEquals(listOf("/pair", "/pair/status", "", "/pair/finish").map { "/catalog/api/addons$it" },
                calls.map { it.url.encodedPath })
            assertEquals("""{"ticket":"bilhete"}""", calls[1].body?.utf8())
            assertTrue(calls[3].body?.utf8().orEmpty().contains(""""installed":true"""))
        }
    }
}
