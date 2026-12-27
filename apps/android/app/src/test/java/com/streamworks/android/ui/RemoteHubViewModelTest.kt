package com.streamworks.android.ui

import android.app.Application
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.awaitMain
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.data.AddonBackend
import com.streamworks.android.data.AddonCatalogRow
import com.streamworks.android.data.AddonCatalogs
import com.streamworks.android.data.AddonItem
import com.streamworks.android.data.AddonListInfo
import com.streamworks.android.data.AddonMeta
import com.streamworks.android.data.AddonNeedsConfiguration
import com.streamworks.android.data.AddonPage
import com.streamworks.android.data.AddonSearch
import com.streamworks.android.data.AddonSearchRow
import com.streamworks.android.data.AddonSection
import com.streamworks.android.data.AddonStream
import com.streamworks.android.data.AddonSubtitle
import com.streamworks.android.data.AddonVideo
import com.streamworks.android.data.AddonsInstalled
import com.streamworks.android.data.InstalledAddon
import com.streamworks.android.data.MAX_ADDON_ROWS
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.toVodTitle
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.io.IOException
import java.util.concurrent.CopyOnWriteArrayList

/** COV-09: Cinema, addons e estatísticas, com servidor local e sem servidor. */
@RunWith(AndroidJUnit4::class)
class RemoteHubViewModelTest {
    private val app = ApplicationProvider.getApplicationContext<Application>()
    private val server = MockWebServer()
    private val asked = CopyOnWriteArrayList<String>()
    private val answers = mutableMapOf<String, (RecordedRequest) -> MockResponse>()
    private val addons = FakeAddons()
    private val vm = RemoteHubViewModel(app) { addons }
    private val state get() = vm.state.value
    private val base get() = server.url("/").toString()

    @Before
    fun setUp() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                asked += request.url.encodedPath + (request.url.encodedQuery?.let { "?$it" } ?: "")
                return answers[request.url.encodedPath]?.invoke(request) ?: MockResponse.Builder().code(404).build()
            }
        }
        server.start()
    }

    @After
    fun tearDown() {
        vm.disconnect()
        server.close()
    }

    private fun answer(path: String, body: String) {
        answers[path] = { MockResponse.Builder().code(200).body(body).build() }
    }

    private fun idle() = awaitMain("fim do carregamento") { !state.loading && !state.addonBusy && !state.resolving }

    private fun episode(id: String, season: Int, number: Int) =
        """{"id":"$id","title":"Episódio $number","url":"https://fixture.invalid/$id.mp4","season":$season,"episode":$number}"""

    /** Addons do aparelho, em memória. */
    private class FakeAddons : AddonBackend {
        var rows = emptyList<AddonCatalogRow>()
        var sections = emptyList<AddonSection>()
        val pages = mutableMapOf<String, List<AddonItem>>()
        var found = emptyList<AddonItem>()
        var meta: AddonMeta? = null
        var streams = emptyList<AddonStream>()
        var subtitles: () -> List<AddonSubtitle> = { emptyList() }
        var installed = AddonsInstalled(ok = true, can_manage = true)
        var refusal: Exception? = null
        val calls = mutableListOf<String>()

        private fun record(call: String) {
            calls += call
            refusal?.let { throw it }
        }

        override suspend fun addonCatalogs() = AddonCatalogs(true, rows, sections)
        override suspend fun addonCatalog(row: AddonCatalogRow): AddonPage {
            calls += "catalog ${row.id}"
            return AddonPage(true, pages[row.id] ?: throw IOException("addon fora do ar"))
        }
        override suspend fun addonSearch(query: String) = AddonSearch(true, listOf(AddonSearchRow(found)))
        override suspend fun addonMeta(type: String, id: String) = meta.also { calls += "meta $id" }
        override suspend fun addonStreams(type: String, id: String, audio: String, binge: String): List<AddonStream> {
            record("streams $id audio=$audio binge=$binge")
            return streams
        }
        override suspend fun addonSubtitles(type: String, id: String) = subtitles()
        override suspend fun subtitleTracks(originals: List<AddonSubtitle>) = originals.associate { it.url to it.url }
        override suspend fun addonsInstalled() = installed
        override suspend fun addonInstall(url: String) = record("install $url")
        override suspend fun addonConfigure(id: String): String {
            record("configure $id")
            return "https://fixture.invalid/configure"
        }
        override suspend fun addonListCreate(name: String, url: String) = record("list $name")
        override suspend fun addonAccountCreate(name: String, server: String, username: String, password: String) = record("account $name")
        override suspend fun addonSetEnabled(id: String, enabled: Boolean) = record("enabled $id $enabled")
        override suspend fun addonRemove(id: String) = record("remove $id")
    }

    private fun row(id: String, section: String = "") = AddonCatalogRow("a", "movie", id, section = section)
    private fun item(id: String, type: String = "movie") = AddonItem(id, type, "Título $id")

    // ---- Com servidor -------------------------------------------------------

    @Test
    fun cinemaLoadsPagesSearchesAndFindsTheAddonsTab() {
        answers["/api/vod/movies"] = { request ->
            val offset = request.url.queryParameter("offset")!!.toInt()
            val page = if (request.url.queryParameter("q") == "nada") "" else
                (offset until minOf(offset + 40, 50)).joinToString(",") { """{"id":"m$it","title":"Filme $it"}""" }
            val total = if (page.isEmpty()) 0 else 50
            MockResponse.Builder().code(200)
                .body("""{"ok":true,"available":true,"total":$total,"view":"titles","items":[$page]}""").build()
        }
        answer("/api/addons/catalogs", """{"ok":true,"catalogs":[{"addon":"a","type":"movie","id":"x"}],"sections":[{"id":"anime","label":"Anime"}]}""")

        vm.connect(base, "cinema")
        awaitMain("primeira página e addons") { state.items.size == 40 && state.hasAddons }
        assertEquals(50, state.total)
        assertEquals(listOf("anime"), state.sections.map { it.id })
        assertFalse(state.standalone)

        vm.loadMore()
        awaitMain("segunda página") { state.items.size == 50 }
        assertFalse(state.canLoadMore())
        val requests = asked.size
        vm.loadMore()
        idle()
        assertEquals("sem página nova não há pedido", requests, asked.size)

        vm.load("movies", "nada")
        idle()
        assertEquals("nada", state.query)
        assertTrue(state.items.isEmpty())
    }

    @Test
    fun cinemaSessionSurvivesTheReturnAndReloadsAfterAnError() {
        answer("/api/vod/series", """{"ok":true,"available":true,"total":1,"view":"titles","items":[{"id":"s","title":"Série"}]}""")
        vm.resumeCinema(base, "series")
        awaitMain("séries") { state.items.size == 1 }
        assertEquals("series", state.kind)
        val requests = asked.size

        vm.resumeCinema(base, "series")
        idle()
        assertEquals(requests, asked.size)

        // Outro destino é outra sessão, e um erro não fica guardado.
        vm.resumeCinema(base, "cinema")
        awaitMain("erro do filme") { state.error != null }
        assertEquals("Rota não disponível neste servidor (HTTP 404)", state.error)
        answer("/api/vod/movies", """{"ok":true,"available":true,"total":1,"view":"titles","items":[{"id":"m","title":"Filme"}]}""")
        vm.resumeCinema(base, "cinema")
        awaitMain("filmes depois do erro") { state.items.singleOrNull()?.id == "m" && state.error == null }
    }

    @Test
    fun seriesOpensEpisodesPlaysAndOffersTheNextSeason() {
        val seasons = """"seasons":[{"season":1,"episode_count":2},{"season":2,"episode_count":1}]"""
        answers["/api/vod/series/s/episodes"] = { request ->
            val body = if (request.url.queryParameter("season") == "2") """"season":2,"items":[${episode("e3", 2, 1)}]"""
                else """"season":1,"items":[${episode("e1", 1, 1)},${episode("e2", 1, 2)}]"""
            MockResponse.Builder().code(200).body("""{"ok":true,"available":true,$seasons,$body}""").build()
        }
        val series = VodTitle("s", "Série")
        // Vinda da busca: a série abre direto nos episódios.
        vm.connect(base, "series", searchSeries = series)
        awaitMain("episódios") { state.items.map { it.id } == listOf("e1", "e2") }
        assertEquals(series, state.series)

        val played = mutableListOf<ChannelGroup>()
        val next = mutableListOf<UpNext>()
        vm.playTitle(state.items[0], series, played::add, next::add)
        awaitMain("próximo da temporada") { next.size == 1 }
        assertEquals("vod:e1", played.single().key)
        assertEquals("e1", state.playing?.id)
        assertEquals("vod:e1", next[0].after)

        next[0].play()
        awaitMain("próximo da outra temporada") { next.size == 2 }
        next[1].play()
        assertEquals(listOf("vod:e1", "vod:e2", "vod:e3"), played.map { it.key })
        awaitMain("fim da série") { asked.count { "season=2" in it } >= 2 }
        assertEquals("a série acabou: nada a emendar", 2, next.size)
    }

    @Test
    fun statsShowTheResultOrTheReason() {
        answer("/api/stats", """{"ok":true,"stats":{"today":"2026-12-27"}}""")
        vm.connect(base, "stats")
        awaitMain("estatísticas") { state.stats != null }
        assertEquals("2026-12-27", state.stats?.today)

        answer("/api/stats", "[]")
        vm.loadStats()
        awaitMain("resposta incompatível") { state.error != null }
        assertEquals("Resposta do servidor incompatível", state.error)
        assertFalse(state.loading)
    }

    @Test
    fun invalidAddressIsRefusedBeforeAnyRequest() {
        vm.connect("ftp://fixture.invalid", "cinema")
        assertEquals("Endereço do servidor inválido", state.error)
        vm.load()
        vm.loadAddons()
        vm.loadStats()
        assertFalse(state.loading)
    }

    // ---- Sem servidor -------------------------------------------------------

    @Test
    fun standaloneExplainsWhatNeedsAServerAndWhatIsMissing() {
        vm.connect("", "stats")
        assertEquals("Configure o servidor em Conexões para ver as Estatísticas.", state.error)
        vm.connect("", "cinema")
        idle()
        assertTrue(state.standalone && state.hasAddons)
        assertEquals("Instale um addon ou adicione sua lista em Addons, no menu.", state.message)
    }

    @Test
    fun addonRowsArriveInBatchesAndABrokenAddonOnlyLosesItsRow() {
        addons.rows = (0..MAX_ADDON_ROWS).map { row("r$it", if (it == 0) "anime" else "movie") }
        addons.sections = listOf(AddonSection("anime", "Anime", 1))
        addons.rows.drop(2).forEach { addons.pages[it.id] = listOf(item("t${it.id}")) }
        addons.pages["r0"] = listOf(item("t0"))

        vm.connect("", "cinema")
        awaitMain("primeiro lote") { state.items.size == MAX_ADDON_ROWS - 1 }
        assertTrue(state.moreAddonRows)

        vm.loadMore()
        awaitMain("segundo lote") { state.items.size == MAX_ADDON_ROWS }
        assertFalse(state.moreAddonRows)

        vm.selectSection("anime")
        awaitMain("só a seção") { state.items.size == 1 && !state.loading }
        assertEquals("anime", state.section)
        vm.selectSection("anime")
        assertEquals("", state.section)

        addons.found = listOf(item("achado"))
        vm.load("addons", "ach")
        awaitMain("busca") { state.items.singleOrNull()?.title == "Título achado" }
    }

    @Test
    fun addonMovieResolvesStreamsOrSaysWhyNot() {
        val played = mutableListOf<ChannelGroup>()
        val movie = item("tt1").toVodTitle()
        vm.connect("", "cinema")
        idle()
        vm.setAddonAudio("dub")
        assertEquals("dub", state.addonAudio)

        vm.playTitle(movie, null, played::add) { }
        awaitMain("nenhum stream") { state.notice != null }
        assertTrue(played.isEmpty())
        vm.clearNotice()
        assertNull(state.notice)

        addons.streams = listOf(AddonStream(name = "Fonte", url = "https://fixture.invalid/1.mp4", playable = true, quality = "HD"))
        addons.subtitles = { throw IOException("sem legendas") }
        vm.playTitle(movie, null, played::add) { }
        awaitMain("stream do filme") { played.size == 1 }
        assertEquals("https://fixture.invalid/1.mp4", played.single().primary.url)
        assertTrue("streams tt1 audio=dub binge=" in addons.calls)
        assertFalse(state.resolving)

        addons.refusal = IOException("sem rede")
        vm.playTitle(movie, null, played::add) { }
        awaitMain("falha explicada") { state.notice != null }
        assertEquals(1, played.size)
    }

    @Test
    fun addonSeriesListsEpisodesKeepsTheReleaseAndReturnsToThePosters() {
        val series = item("tt2", "series").toVodTitle()
        addons.rows = listOf(row("r"))
        addons.pages["r"] = listOf(item("tt2", "series"))
        addons.meta = AddonMeta(
            "tt2", "series", "Série",
            videos = listOf(AddonVideo("tt2:1:1", "Piloto", 1, 1), AddonVideo("tt2:1:2", "Segundo", 1, 2), AddonVideo("tt2:2:1", "Volta", 2, 1)),
        )
        addons.streams = listOf(AddonStream(name = "Fonte", url = "https://fixture.invalid/e.mp4", playable = true, binge_group = "grupo-x"))
        vm.connect("", "cinema")
        awaitMain("pôster") { state.items.size == 1 }

        vm.episodes(series)
        awaitMain("temporada 1") { state.items.size == 2 }
        assertEquals(listOf(1, 2), state.seasons.map { it.season })
        val played = mutableListOf<ChannelGroup>()
        val next = mutableListOf<UpNext>()
        vm.playTitle(state.items[0], series, played::add, next::add)
        awaitMain("próximo do addon") { next.size == 1 }
        assertTrue(played.single().display_name, played.single().display_name.endsWith("· T1E1"))

        // O episódio seguinte pede primeiro o mesmo release.
        next[0].play()
        awaitMain("segundo episódio") { played.size == 2 }
        assertTrue(addons.calls.last { it.startsWith("streams") }.endsWith("binge=grupo-x"))

        vm.episodes(series, 2)
        awaitMain("temporada 2") { state.season == 2 && state.items.size == 1 }
        assertEquals("a ficha da série é lida uma vez só", 1, addons.calls.count { it == "meta tt2" })
        vm.backToPosters()
        assertNull(state.series)
        assertEquals(1, state.items.size)

        addons.meta = null
        vm.episodes(item("tt3", "series").toVodTitle())
        idle()
        assertEquals("O addon não listou episódios desta série.", state.message)
    }

    @Test
    fun managingAddonsReportsEachOutcomeWhereItWasAsked() {
        addons.installed = AddonsInstalled(
            true, listOf(InstalledAddon("a", "Addon"), InstalledAddon("l", "Lista")), can_manage = true,
            lists = mapOf("l" to AddonListInfo(live = 3)),
        )
        vm.connect("", "addons")
        awaitMain("instalados") { state.addons.size == 2 }
        assertTrue(state.canManageAddons)

        val steps = listOf<Triple<() -> Unit, String, String>>(
            Triple({ vm.installAddon("https://fixture.invalid/manifest.json") }, "Addon instalado.", "install"),
            Triple({ vm.addList("Minha", "https://fixture.invalid/l.m3u") }, "Lista adicionada.", "list"),
            Triple({ vm.addAccount("Conta", "https://fixture.invalid", "u", "s") }, "Conta adicionada.", "list"),
            Triple({ vm.setAddonEnabled("a", false) }, "Addon desabilitado.", "items"),
            Triple({ vm.setAddonEnabled("a", true) }, "Addon habilitado.", "items"),
            Triple({ vm.removeAddon("l") }, "Lista removida, com a credencial.", "items"),
            Triple({ vm.removeAddon("a") }, "Addon removido.", "items"),
        )
        for ((action, notice, at) in steps) {
            action()
            awaitMain(notice) { !state.addonBusy && state.addonNotice == notice }
            assertEquals(at, state.addonNoticeAt)
        }

        vm.configureAddon("a")
        awaitMain("página de configuração") { state.addonConfigureUrl == "https://fixture.invalid/configure" }
        assertFalse(state.addonConfigureNeeded)

        addons.refusal = AddonNeedsConfiguration("", "https://fixture.invalid/antes")
        vm.installAddon("https://fixture.invalid/manifest.json")
        awaitMain("configurar antes") { state.addonConfigureNeeded }
        assertEquals("https://fixture.invalid/antes", state.addonConfigureUrl)

        addons.refusal = IllegalStateException("manifesto com id inválido")
        vm.configureAddon("a")
        awaitMain("recusa") { !state.addonBusy && state.addonNotice != null }
        assertEquals("manifesto com id inválido", state.addonNotice)
        assertEquals(2, state.addons.size)
    }

    @Test
    fun localNetworkChoiceAndSystemNoticesAreKept() {
        vm.connect("", "addons")
        idle()
        vm.setAllowLocal(true)
        assertTrue(state.allowLocal)
        vm.connect("", "addons")
        assertTrue("a escolha vale na próxima abertura", state.allowLocal)
        vm.showAddonNotice("O Android negou a rede local.")
        assertEquals("O Android negou a rede local.", state.addonNotice)
        vm.addonLinkReceived()
        assertEquals("Link de addon recebido. Confira o endereço e toque em Instalar.", state.addonNotice)
    }
}
