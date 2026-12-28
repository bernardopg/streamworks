package com.streamworks.android.ui

import android.os.Looper
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.mutableStateOf
import androidx.media3.common.Player
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelected
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.CategoryPages
import com.streamworks.android.catalog.ChannelIndexClient
import com.streamworks.android.catalog.IndexCatalog
import com.streamworks.android.catalog.IndexCategories
import com.streamworks.android.catalog.IndexResult
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodPage
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import okhttp3.OkHttpClient
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.VodEpisodes
import com.streamworks.android.data.VodTitle
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.pressKey
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import okio.Buffer
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.time.Duration

@RunWith(AndroidJUnit4::class)
@Config(qualifiers = "w960dp-h540dp-mdpi")
class CatalogFeedbackTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val source = ChannelVariant(id = "canal", title = "Canal", url = "https://fixture.invalid/a.m3u8", source = "fixture")
    private val card = ChannelGroup(key = "canal", display_name = "Canal", brand = "", group = "TV", primary = source, variants = listOf(source))
    private val categories = List(20) { Category("c$it", "Categoria $it", 1) } + Category("radio", "Rádio", 1)
    private val snap = CatalogSnapshot(1, 1, 1, categories, mapOf("destaque" to listOf(card), "radio" to listOf(card)), emptyMap())

    private var controller: PlaybackController? = null

    private fun catalog(category: String? = null, snapshot: CatalogSnapshot = snap): CatalogViewModel {
        val vm = compose.runOnUiThread {
            CatalogViewModel(compose.activity.application, snapshot).apply { selectCategory(category) }
        }
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) {
                    val request = vm.nowPlaying.collectAsState().value
                    OverlayFocusHost(request != null) { CatalogScreen(vm, snapshot, "", false, null, request != null) }
                    request?.let {
                        val active = rememberPlaybackController().require()
                        controller = active
                        PlayerOverlay(
                            controller = active, group = it.group, currentUrl = it.variant.url,
                            reloadToken = it.reloadToken, onPickVariant = {}, onRetry = {},
                            onReportBadSource = {}, onClose = vm::closePlayer,
                        )
                    }
                }
            }
        }
        compose.mainClock.advanceTimeBy(300)
        return vm
    }

    @Test fun lastChipIsVisibleOnEntryAndReturn() {
        val vm = catalog("radio")
        compose.onNode(hasText("Rádio") and isSelected()).assertIsDisplayed()
        compose.runOnIdle { vm.selectCategory(null) }
        compose.mainClock.advanceTimeBy(300)
        compose.onNodeWithText("Ao vivo").assertIsDisplayed()
        compose.runOnIdle { vm.selectCategory("radio") }
        compose.mainClock.advanceTimeBy(300)
        compose.onNode(hasText("Rádio") and isSelected()).assertIsDisplayed()
    }

    @Test fun homeToHeroToPlaybackTakesThreeKeys() {
        // Áudio mudo em PCM, sem codec externo nem serviço real.
        val size = 60 * 8_000
        val wav = Buffer().writeUtf8("RIFF").writeIntLe(size + 36).writeUtf8("WAVEfmt ").writeIntLe(16)
            .writeShortLe(1).writeShortLe(1).writeIntLe(8000).writeIntLe(8000).writeShortLe(1).writeShortLe(8)
            .writeUtf8("data").writeIntLe(size).write(ByteArray(size) { 0x80.toByte() }).readByteString()
        MockWebServer().use { server ->
            // Canal que chega ao fim é reaberto: todo pedido precisa de resposta.
            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest) =
                    MockResponse.Builder().code(200).body(Buffer().write(wav)).build()
            }
            server.start()
            val channel = source.copy(url = server.url("/canal.wav").toString())
            val hero = card.copy(primary = channel, variants = listOf(channel))
            val vm = catalog(snapshot = snap.copy(groupsByCategory = mapOf("destaque" to listOf(hero))))
            fun key(code: Int) {
                pressKey(code)
                compose.mainClock.advanceTimeBy(300)
                compose.waitForIdle()
            }
            try {
                compose.onNodeWithText("Ao vivo").assertIsFocused()
                key(KeyEvent.KEYCODE_DPAD_CENTER)
                key(KeyEvent.KEYCODE_DPAD_DOWN)
                compose.onNodeWithText("Assistir").assertIsFocused()
                key(KeyEvent.KEYCODE_DPAD_CENTER)
                compose.runOnIdle { assertEquals(channel.url, vm.nowPlaying.value?.variant?.url) }
                // O áudio do Robolectric pode consumir o WAV inteiro num quadro.
                val player = requireNotNull(controller).localPlayer
                // ExoPlayer publica as mudanças no Looper do Android, separado
                // do relógio de quadros do Compose. A leitura da rede corre em
                // outra thread, no tempo real: o prazo também é real.
                val main = shadowOf(Looper.getMainLooper())
                val deadline = System.nanoTime() + Duration.ofSeconds(30).toNanos()
                while (System.nanoTime() < deadline) {
                    compose.mainClock.advanceTimeByFrame()
                    main.idleFor(Duration.ofMillis(16))
                    compose.waitForIdle()
                    if (player.isPlaying || player.playbackState == Player.STATE_ENDED || player.playerError != null) break
                    Thread.sleep(5)
                }
                assertEquals(channel.url, controller?.openUrl)
                assertTrue(
                    "estado=${player.playbackState}, erro=${player.playerError}, pedidos=${server.requestCount}",
                    player.playerError == null && (player.isPlaying || player.playbackState == Player.STATE_ENDED),
                )
            } finally {
                compose.runOnUiThread { controller?.stopAndClear(); vm.closePlayer() }
            }
        }
    }

    private fun notice(after: CatalogSnapshot, progress: SyncProgress, expected: String) {
        val request = CatalogRefresh()
        val visible = mutableStateOf(true)
        compose.mainClock.autoAdvance = false
        compose.setContent { StreamworksTheme { if (visible.value) RefreshNotice(request) { visible.value = false } } }
        request.finish(snap, after, progress)
        compose.mainClock.advanceTimeBy(200)
        compose.onNodeWithText("Atualizando…").assertIsDisplayed()
        compose.mainClock.advanceTimeBy(600)
        compose.onNodeWithText(expected).assertIsDisplayed()
        compose.mainClock.advanceTimeBy(4_000)
        compose.onNodeWithText(expected).assertDoesNotExist()
    }

    @Test fun changed() = notice(snap.copy(builtAt = 2), SyncProgress(SyncPhase.DONE), "Atualizado agora")
    @Test fun unchanged() = notice(snap, SyncProgress(SyncPhase.DONE), "Nada mudou")
    @Test fun failed() = notice(
        snap, SyncProgress(SyncPhase.ERROR, error = "O servidor não respondeu a tempo.", serverUnavailable = true),
        "O servidor não respondeu a tempo.",
    )

    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }

    private fun series(body: String): RemoteHubState {
        val result = json.decodeFromString<VodEpisodes>(body)
        val state = RemoteHubState(kind = "series", series = VodTitle("s", "Minha Série")).showEpisodes(result)
        val vm = compose.runOnUiThread { RemoteHubViewModel(compose.activity.application) }
        compose.setContent {
            StreamworksTheme {
                // Coil em prévia: nenhuma consulta ao TMDB durante os testes.
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV, LocalInspectionMode provides true) {
                    CinemaScreen(state, vm, {}, {})
                }
            }
        }
        compose.mainClock.advanceTimeBy(300)
        return state
    }

    @Test fun episodePageUsesServerPosterAndExplicitName() {
        val state = series("""{
            "series":{"id":"s","title":"Minha Série","meta":{"poster_path":"/capa-da-serie.jpg"}},
            "items":[{"id":"e","title":"Minha Série S01E01","episode":1,"episode_title":"A Chegada"}]
        }""")
        assertEquals("https://image.tmdb.org/t/p/w342/capa-da-serie.jpg", detailPoster(requireNotNull(state.series), null))
        compose.onNodeWithContentDescription("Capa de Minha Série").assertIsDisplayed()
        compose.onNodeWithText("A Chegada").assertIsDisplayed()
    }

    @Test fun nullNameIgnoresTechnicalTitleAndMissingPosterUsesGeneratedArt() {
        series("""{"items":[{"id":"e","title":"Minha Série S02E01","episode":1,"episode_title":null}]}""")
        compose.onNodeWithContentDescription("Iniciais de Minha Série").assertIsDisplayed()
        compose.onNodeWithText("Episódio 1").assertIsDisplayed()
    }

    @Test fun olderServerKeepsSourceNameAndLogo() {
        val state = series("""{
            "series":{"id":"s","title":"Minha Série","logo":"https://fixture.invalid/capa.jpg"},
            "items":[{"id":"e","title":"Minha Série S01E02 - A volta","episode":2}]
        }""")
        assertEquals("https://fixture.invalid/capa.jpg", detailPoster(requireNotNull(state.series), null))
        compose.onNodeWithText("A volta").assertIsDisplayed()
    }

    @Test fun countryOnlyWhenFilteredAndCountsFollowScope() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = ChannelIndexClient(OkHttpClient(), { server.url("/").toString() }, { "" })
            for (country in listOf("", "BR")) {
                server.enqueue(MockResponse.Builder().body("""{"ok":true,"source":"channel_index","run_id":"r",
                    "categories":[{"slug":"radio","title":"Rádio","count":14}]}""").build())
                val response = api.categories(country = country) as IndexResult.Ok<IndexCategories>
                assertEquals(14, response.value.categories.single().count)
                assertEquals(country.ifBlank { null }, server.takeRequest().url.queryParameter("country"))
            }
        }
        var count = 12
        val index = IndexCatalog(this, { true }, {}) {
            IndexResult.Ok(IndexCategories("r", listOf(Category("radio", "Rádio", count))))
        }
        index.onCatalogSynced(true, "BR")
        yield()
        assertEquals(12, index.categories.value.single().count)
        count = 30
        index.onCatalogSynced(true, "")
        yield()
        assertEquals(30, index.categories.value.single().count)
    }

    @Test fun titleOrderOnlyWhenSupportedAndKeptAcrossPages() {
        val legacy = RemoteHubState().appendTitles(VodPage(sort = "title"))
        assertFalse(legacy.canSort)
        val featured = RemoteHubState().appendTitles(VodPage(sort = "featured"))
        val state = mutableStateOf(legacy)
        val vm = compose.runOnUiThread { RemoteHubViewModel(compose.activity.application) }
        compose.setContent { StreamworksTheme { CinemaScreen(state.value, vm, {}, {}) } }
        compose.onNodeWithText("A–Z").assertDoesNotExist()
        compose.runOnIdle { state.value = featured }
        compose.mainClock.advanceTimeBy(200)
        compose.onNode(hasText("Destaques") and isSelected()).assertIsDisplayed()
        compose.onNodeWithText("A–Z").assertIsDisplayed()
        MockWebServer().use { server ->
            server.start()
            val client = RemoteHubClient(server.url("/").toString())
            for (kind in listOf("movies", "series", "recordings")) {
                server.enqueue(MockResponse.Builder().body("""{"ok":true,"available":true,"sort":"title"}""").build())
                val page = runBlocking { client.titles(kind, "", 40, alphabetical = true) }
                val request = server.takeRequest()
                assertEquals("/api/vod/$kind", request.url.encodedPath)
                assertEquals("title", request.url.queryParameter("sort"))
                val sorted = featured.copy(alphabetical = true).appendTitles(page)
                assertTrue(sorted.canSort && sorted.alphabetical)
                compose.runOnIdle { state.value = sorted }
            }
        }
        compose.mainClock.advanceTimeBy(200)
        compose.onNode(hasText("A–Z") and isSelected()).assertIsDisplayed()
    }

    @Test fun closedChipUsesSameCountAsOpenPage() {
        val mobile = snap.copy(categories = listOf(Category("radio", "Rádio", 40)))
        val indexed = listOf(Category("radio", "Rádio", 12))
        val selected = mutableStateOf<String?>(null)
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) {
                    val page = selected.value?.let { CategoryPages(it, loaded = true, total = 12) }
                    CategoryChips(mobile, indexed, page, selected.value, true, false, null, {}) { selected.value = it }
                }
            }
        }
        val chip = hasText("Rádio") and hasText("12")
        compose.onNode(chip).assertIsDisplayed().performClick()
        compose.mainClock.advanceTimeBy(200)
        compose.onNode(chip and isSelected()).assertIsDisplayed()
    }
}
