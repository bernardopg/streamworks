package com.streamworks.android.ui

import androidx.activity.ComponentActivity
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.LaunchedEffect
import kotlinx.coroutines.delay
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import com.streamworks.android.addons.AddonNet
import com.streamworks.android.addons.LocalAddonBackend
import com.streamworks.android.addons.LocalAddonRegistry
import com.streamworks.android.addons.LocalListStore
import com.streamworks.android.data.*
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class AddonRetryTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun retryKeepsTheSuccessfulRowAndTheOffset() {
        val calls = mutableListOf<String>()
        val api = object : AddonBackend by RemoteHubClient("https://example.invalid") {
            override suspend fun addonCatalogs() = AddonCatalogs(true, listOf(
                AddonCatalogRow("a", "movie", "1", "Cinema"),
                AddonCatalogRow("b", "movie", "2", "Lento"),
            ))
            override suspend fun addonCatalog(row: AddonCatalogRow): AddonPage {
                calls += row.id
                if (row.id == "2" && calls.count { it == "2" } == 1) throw java.net.SocketTimeoutException()
                return AddonPage(true, listOf(AddonItem(row.id, "movie", row.id)))
            }
        }
        val vm = RemoteHubViewModel(compose.activity.application) { api }
        compose.runOnIdle { vm.connect("", "cinema") }
        compose.setContent {
            val state = vm.state.collectAsState().value
            AddonRetry(state.missingRows, state.loading, vm::retryAddon)
        }
        compose.onNodeWithText("Lento: não respondeu").assertExists()
        compose.onNodeWithText("Tentar de novo").performClick()
        compose.onNodeWithText("Lento: não respondeu").assertDoesNotExist()
        compose.runOnIdle {
            assertEquals(listOf("1", "2"), vm.state.value.items.map { it.title })
            assertEquals(2, vm.state.value.offset)
            assertEquals(listOf("1", "2", "2"), calls)
            vm.disconnect()
        }
    }

    @Test fun fastResultsAppearBeforeTheSlowCallFinishes() {
        val calls = mutableListOf<String>()
        val api = object : AddonBackend by RemoteHubClient("https://example.invalid") {
            override suspend fun addonCatalog(row: AddonCatalogRow): AddonPage {
                calls += row.id
                if (row.id == "2") delay(10_000)
                return AddonPage(true, listOf(AddonItem(row.id, "movie", row.id)))
            }
        }
        val rows = listOf(AddonCatalogRow("a", "movie", "1"), AddonCatalogRow("b", "movie", "2"))
        val results = mutableListOf<AddonBatch>()
        compose.mainClock.autoAdvance = false
        compose.setContent {
            LaunchedEffect(Unit) { results += fetchAddonBatch(api, rows) { results += it } }
        }
        compose.mainClock.advanceTimeBy(8200)
        compose.runOnIdle {
            assertEquals("1", results.single().titles.single().title)
            assertEquals("b", results.single().missing.single().addon)
        }
        compose.mainClock.advanceTimeBy(2200)
        compose.runOnIdle {
            assertEquals(listOf("1", "2"), results.last().titles.map { it.title })
            assertEquals(listOf("1", "2"), calls)
        }
    }

    @Test fun pendingRowsAreCheckedAfterTheDelay() {
        compose.mainClock.autoAdvance = false
        val calls = mutableListOf<Boolean>()
        compose.setContent { AddonRetry(listOf(AddonCatalogRow("a", "movie", "1", pending = true)), false) { calls += it } }
        compose.mainClock.advanceTimeBy(1000)
        assertEquals(emptyList<String>(), calls)
        compose.mainClock.advanceTimeBy(2200)
        compose.runOnIdle { assertEquals(listOf(true), calls) }
    }

    @Test fun serverRetriesOnlyTheMissingSearchWithItsQuery() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = RemoteHubClient(server.url("/").toString())
            server.enqueue(MockResponse.Builder().body("""{"ok":true,"unanswered":[{"addon":"abc","addon_name":"Lento","pending":true,"catalogs":[{"type":"movie","id":"filmes"}]}]}""").build())
            server.enqueue(MockResponse.Builder().body("""{"ok":true,"items":[{"id":"1","type":"movie","name":"Lua"}]}""").build())
            val row = api.addonSearch("Lua").unanswered.single().rows("Lua").single()
            assertEquals(true, row.pending)
            assertEquals("Lua", fetchAddonBatch(api, listOf(row)).titles.single().title)
            server.takeRequest()
            val retry = server.takeRequest()
            assertEquals("/api/addons/catalog/abc/movie/filmes", retry.url.encodedPath)
            assertEquals("Lua", retry.url.queryParameter("q"))
        }
    }

    @Test fun pausedRowsWaitForDiscoveryAndOnlyTheReturningOneIsRead() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = RemoteHubClient(server.url("/").toString())
            val paused = """{"ok":true,"unanswered":[{"addon":"x","addon_name":"Cinema","status":"circuit","reason":"em pausa","catalogs":[{"type":"movie","id":"filmes"}]}]}"""
            val fresh = """{"ok":true,"catalogs":[{"addon":"y","type":"movie","id":"antigo"},{"addon":"x","type":"movie","id":"filmes"}]}"""
            for (body in listOf(paused, paused, fresh, """{"ok":true,"items":[{"id":"1","type":"movie","name":"Lua"}]}""")) {
                server.enqueue(MockResponse.Builder().body(body).build())
            }
            val rows = api.addonCatalogs().unanswered.single().rows()
            assertEquals("Cinema: em pausa · Outro: não respondeu", missingMessage(rows + AddonCatalogRow("z", "movie", "1", "Outro")))
            assertEquals(rows, retryMissing(api, rows).missing)
            assertEquals("Lua", retryMissing(api, rows).titles.single().title)
            assertEquals(4, server.requestCount)
            repeat(3) { assertEquals("/api/addons/catalogs", server.takeRequest().url.encodedPath) }
            assertEquals("/api/addons/catalog/x/movie/filmes", server.takeRequest().url.encodedPath)
        }
    }

    @Test fun localFailureIdentifiesTheAddonAndRecovers() = runBlocking {
        val root = Files.createTempDirectory("addon-retry").toFile()
        try {
            MockWebServer().use { server ->
                server.start()
                val api = LocalAddonBackend(LocalAddonRegistry(MemoryPreferences()), LocalListStore(File(root, "listas")) { 0L },
                    AddonNet({ true }), { true }, File(root, "subs"), this@runBlocking)
                server.enqueue(MockResponse.Builder().body("""{"id":"org.invalid.lento","name":"Lento","description":"Teste","version":"1.0.0","types":["movie"],"resources":["catalog"],"catalogs":[{"type":"movie","id":"filmes","name":"Filmes"}]}""").build())
                api.addonInstall(server.url("/addon/manifest.json").toString())
                server.enqueue(MockResponse.Builder().code(503).build())
                val failed = fetchAddonBatch(api, api.addonCatalogs().catalogs)
                assertEquals("Lento", failed.missing.single().addon_name)
                server.enqueue(MockResponse.Builder().body("""{"metas":[{"id":"tt1","type":"movie","name":"Lua"}]}""").build())
                assertEquals("Lua", fetchAddonBatch(api, failed.missing).titles.single().title)
            }
        } finally {
            root.deleteRecursively()
        }
    }
}
