package com.streamworks.android

import com.streamworks.android.data.MemoryPreferences
import com.streamworks.android.ui.VodSourceHistory
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodPage
import com.streamworks.android.data.VodSource
import com.streamworks.android.data.VodTitle
import com.streamworks.android.player.Kind
import com.streamworks.android.player.detectKind
import com.streamworks.android.ui.RemoteHubState
import com.streamworks.android.ui.SourceChoice
import com.streamworks.android.data.AddonStream
import com.streamworks.android.data.toPlaybackGroup
import com.streamworks.android.ui.addonEntry
import com.streamworks.android.ui.addonTitleId
import com.streamworks.android.ui.appendTitles
import com.streamworks.android.ui.asGroup
import com.streamworks.android.ui.autoNextUrl
import com.streamworks.android.ui.nextVariantUrl
import com.streamworks.android.ui.openingLabel
import com.streamworks.android.ui.subtitleLine
import com.streamworks.android.ui.titleEntry
import com.streamworks.android.ui.toPlaybackGroup
import com.streamworks.android.ui.withCurrentSources
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.InetSocketAddress

/** Filme com várias cópias: um pôster, todas as fontes no player, uma de cada vez. */
class VodSourcesTest {
    private val movie = VodTitle(
        id = "vod_a", title = "Filme", url = "https://a.test/1.mp4", quality = "HD", genre = "Drama",
        genres = listOf("Drama", "Suspense", "Crime"),
        sources = listOf(
            VodSource("vod_a", "https://a.test/1.mp4", "a", "HD", "dublado"),
            VodSource("vod_b", "https://b.test/1.mp4", "b", "FHD", "legendado", mapOf("Referer" to "https://b.test")),
            VodSource("vod_c", "https://c.test/1.mp4", "c", "HD", "dual"),
            VodSource("vod_d", "https://d.test/1.mp4", "d"),
        ),
    )

    @Test
    fun offlineAndResumeDoNotCountAndARecoveredSourceWinsUntilExpiry() {
        var time = 1000L
        val history = VodSourceHistory(MemoryPreferences()) { time }
        val group = movie.toPlaybackGroup()
        val (a, b, c, d) = group.variants
        history.failed(group.key, a.url, online = false)
        history.advanced(group.key, b.url, 42000, 42000)
        assertEquals(group, history.ordered(group))
        history.failed(group.key, a.url, online = true)
        assertTrue(history.needsRefresh(group))
        assertEquals(listOf(b, c, d, a), history.ordered(group).variants)
        assertEquals(a, history.ordered(group.copy(key = "vod:episode2")).primary)
        time += 6 * 3600000L
        assertEquals(group, history.ordered(group))
        history.failed(group.key, c.url, online = true)
        history.advanced(group.key, c.url, 0, 500)
        assertEquals(c, history.ordered(group).primary)
        history.advanced(group.key, b.url, 0, 500)
        assertEquals(listOf(b, a, c, d), history.ordered(group).variants)
        history.failed(group.key, b.url, online = true)
        assertEquals(listOf(a, c, d, b), history.ordered(group).variants)
        history.advanced(group.key, d.url, 0, 500)
        time += 30 * 24 * 3600000L
        assertEquals(group, history.ordered(group))
    }

    @Test
    fun evenTheFifthSourceIsTriedWhenAllFailed() {
        val history = VodSourceHistory(MemoryPreferences())
        val group = movie.copy(sources = movie.sources + VodSource("e", "https://e.test", "e")).toPlaybackGroup()
        group.variants.forEach { history.failed(group.key, it.url, true) }
        val ordered = history.ordered(group)
        assertEquals(group.variants, ordered.variants)
        assertEquals("https://e.test", autoNextUrl(ordered, group.variants[3].url, 3))
        assertNull(autoNextUrl(ordered, "https://e.test", 4))
    }

    @Test
    fun storageEvictsOldestAndPrunesExpiredFailures() {
        var time = 1L
        val prefs = MemoryPreferences()
        val history = VodSourceHistory(prefs) { time++ }
        val group = movie.toPlaybackGroup()
        history.failed(group.key, group.primary.url, true)
        repeat(256) { history.failed("vod:$it", group.primary.url, true) }
        assertEquals(256, prefs.values.size)
        assertEquals(group, history.ordered(group))
        time += 6 * 3600000L
        history.advanced(group.key, group.primary.url, 0, 1000)
        assertEquals(1, prefs.values.size)
    }

    @Test
    fun reopeningAfterTwoDeadSourcesStartsWithTheOneThatPlayed() {
        val prefs = MemoryPreferences()
        val history = VodSourceHistory(prefs)
        val group = movie.toPlaybackGroup()
        val (a, b, c, d) = group.variants
        history.failed(group.key, a.url, online = true)
        history.failed(group.key, b.url, online = true)
        history.advanced(group.key, c.url, 42000, 43000)
        val restored = VodSourceHistory(prefs)
        val saved = movie.copy(sources = movie.sources.take(1)).toPlaybackGroup()
        assertTrue(restored.needsRefresh(saved))
        val reopened = restored.ordered(saved.withCurrentSources(movie.sources))
        assertEquals(c, reopened.primary)
        assertEquals(reopened.variants.map { it.url }, restored.ordered(group).variants.map { it.url })
        assertTrue(!restored.needsRefresh(reopened))
        assertEquals(listOf(c, d, a, b), reopened.variants)
        assertEquals(d.url, autoNextUrl(reopened, c.url, 0))
        assertEquals(group.key, reopened.key)
        assertTrue(prefs.values.toString().contains("https://").not())
    }

    @Test
    fun everySourceGoesToThePlayerInServerOrder() {
        val group = movie.toPlaybackGroup()
        assertEquals("vod:vod_a", group.key)
        assertEquals(movie.sources.map { it.url }, group.variants.map { it.url })
        assertEquals("https://b.test", group.variants[1].headers["Referer"])
        assertEquals(
            listOf("Dublado · HD · Fonte 1", "Legendado · FHD · Fonte 2", "Dual áudio · HD · Fonte 3", "Fonte 4"),
            group.variants.map { SourceChoice.rowLabel(group.variants, it) },
        )
        // Para um canal valeria a mesma qualidade (c); num filme vale a ordem do servidor.
        assertEquals("https://b.test/1.mp4", nextVariantUrl(group, "https://a.test/1.mp4"))
        assertEquals("https://c.test/1.mp4", nextVariantUrl(group, "https://b.test/1.mp4"))
        assertNull(nextVariantUrl(group, "https://d.test/1.mp4"))
        assertEquals("Drama, Suspense", movie.subtitleLine())
    }

    @Test
    fun automaticFallbackOfAMovieStopsLikeTheHub() {
        val group = movie.toPlaybackGroup()
        assertEquals("https://b.test/1.mp4", autoNextUrl(group, "https://a.test/1.mp4", 0))
        assertEquals("https://b.test/1.mp4", autoNextUrl(group, "https://a.test/1.mp4", 2))
        assertNull(autoNextUrl(group, "https://a.test/1.mp4", 3))
        // Canal ao vivo segue até a última fonte, como sempre.
        assertEquals("https://c.test/1.mp4", autoNextUrl(group.copy(key = "canal"), "https://a.test/1.mp4", 9))
    }

    @Test
    fun olderServerStillPlaysItsSingleSource() {
        val group = movie.copy(sources = emptyList(), genres = emptyList()).toPlaybackGroup()
        assertEquals(listOf("https://a.test/1.mp4"), group.variants.map { it.url })
        assertEquals("HD", group.quality)
        assertNull(nextVariantUrl(group, "https://a.test/1.mp4"))
    }

    @Test
    fun savedTitleKeepsItsUrlFirstAndGainsTheCurrentSources() {
        val saved = movie.copy(url = "https://antiga.test/1.mp4", sources = emptyList()).toPlaybackGroup()
        val fresh = saved.withCurrentSources(movie.sources)
        assertEquals(listOf("https://antiga.test/1.mp4") + movie.sources.map { it.url }, fresh.variants.map { it.url })
        assertEquals(saved.key, fresh.key)
        assertSame(saved.primary, fresh.primary)
        assertEquals("https://a.test/1.mp4", nextVariantUrl(fresh, "https://antiga.test/1.mp4"))
        // A guardada ainda existe: não aparece duas vezes.
        val same = movie.copy(sources = emptyList()).toPlaybackGroup().withCurrentSources(movie.sources)
        assertEquals(4, same.variants.size)
        assertSame(saved, saved.withCurrentSources(emptyList()))
    }

    @Test
    fun historyEntryIsTheTitleWithTheOtherSourcesToFindItLater() {
        val group = movie.toPlaybackGroup()
        val entry = titleEntry(group, group.variants[1], saved = null)
        assertEquals("vod:vod_a", entry.id)
        assertEquals("https://b.test/1.mp4", entry.url)
        assertEquals(listOf("vod:vod_b", "vod:vod_c", "vod:vod_d"), entry.source_ids)
        // Aberto do histórico: uma fonte só, com o id do título; as guardadas ficam.
        val reopened = movie.copy(sources = emptyList()).toPlaybackGroup()
        val again = titleEntry(reopened, reopened.primary, entry.copy(progress_key = "vod_z"))
        assertEquals(entry.source_ids, again.source_ids)
        assertEquals("vod_z", again.progress_key)
        val many = group.copy(variants = (1..12).map { group.primary.copy(id = "vod:vod_$it") })
        assertEquals(6, titleEntry(many, many.variants[0], null).source_ids.size)
    }

    @Test
    fun addonTitleKeepsOneHistoryCardForEverySource() {
        val title = VodTitle(id = "addon:movie:tt1", title = "Filme")
        val streams = listOf("https://a.test/1.mp4", "https://b.test/1.mp4").map { AddonStream(url = it, playable = true, addon_name = "Teste") }
        val group = streams.toPlaybackGroup(title, "Filme")!!
        val entries = group.variants.map { addonEntry(group, it) }
        assertEquals(listOf("addon:movie:tt1", "addon:movie:tt1"), entries.map { it.id })
        assertEquals("https://b.test/1.mp4", entries[1].url)
        // Reaberto do histórico: a chave do ponto onde parou é a mesma do título.
        assertEquals(group.key, entries[1].asGroup().key)
        // Item gravado por versão antiga, com o número da fonte.
        assertEquals("addon:movie:tt1", addonTitleId("addon:movie:tt1#3"))
        assertEquals("canal#3", addonTitleId("canal#3"))
    }

    @Test
    fun groupedPageKeepsHomonymsAndOlderPageStillJoinsCopies() {
        val items = listOf(VodTitle("1", "Drácula", year = 1992), VodTitle("2", "Drácula"), VodTitle("1", "Drácula", year = 1992))
        val page = VodPage(ok = true, available = true, total = 3, items = items)
        assertEquals(listOf("1", "2"), RemoteHubState().appendTitles(page.copy(view = "titles")).items.map { it.id })
        assertEquals(listOf("1"), RemoteHubState().appendTitles(page).items.map { it.id })
    }

    @Test
    fun manifestNamedTxtIsHls() {
        assertEquals(Kind.HLS, detectKind("https://a.test/hls/master.txt?x=1"))
        assertEquals(Kind.HLS, detectKind("https://a.test/live.m3u8"))
        assertEquals(Kind.PROGRESSIVE, detectKind("https://a.test/filme.mp4"))
        assertEquals(Kind.UNKNOWN, detectKind("https://a.test/filme"))
    }

    @Test
    fun clientAsksForTitlesAndForTheCurrentSources() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val paths = mutableListOf<String>()
        server.createContext("/") { exchange ->
            paths += exchange.requestURI.toString()
            val payload = """{"ok":true,"available":true,"view":"titles","total":1,"seasons":[],"items":[
                {"id":"vod_b","title":"Filme","url":"https://b.test/1.mp4","audio":"dublado","genres":["Drama"],
                 "sources":[{"id":"vod_b","title":"Filme","url":"https://b.test/1.mp4"}]}]}""".toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}") { "" }
            val page = api.titles("movies", "filme", 0)
            assertTrue(page.grouped)
            assertEquals("https://b.test/1.mp4", page.items.single().sources.single().url)
            api.episodes("serie_1", 2)
            assertEquals("vod_b", api.sources("vod_a").single().id)
            assertTrue(paths[0].contains("view=titles"))
            assertTrue(paths[1].startsWith("/api/vod/series/serie_1/episodes?") && "view=titles" in paths[1] && "season=2" in paths[1])
            assertEquals("/api/vod/sources?id=vod_a", paths[2])
            assertTrue(runCatching { api.sources("../x") }.isFailure)
            // O id do título saiu do catálogo: vale o da fonte que tocou.
            assertEquals("vod_b", api.sourcesOfAny(listOf("../x", "vod_b")).single().id)
            assertTrue(runCatching { api.sourcesOfAny(listOf("vod_b", "../x")) }.isSuccess)
            assertTrue(runCatching { api.sourcesOfAny(listOf("../x")) }.isFailure)
        } finally { server.stop(0) }
    }

    /** "Dead Ringers", com 20 fontes mortas, passou de 3 minutos trocando de fonte sozinho na caixa. */
    @Test
    fun addonTitleStopsAfterThreeSwitchesToo() {
        val group = movie.toPlaybackGroup().copy(key = "addon:filme")
        val (first, second) = group.variants
        assertEquals(second.url, autoNextUrl(group, first.url, 2))
        assertNull(autoNextUrl(group, first.url, 3))
        // Canal ao vivo continua percorrendo a lista inteira.
        assertNotNull(autoNextUrl(group.copy(key = "canal"), first.url, 3))

        // Depois de um 4K que não abriu, outra qualidade; só com 4K na lista, o seguinte.
        val heavy = group.copy(variants = group.variants.mapIndexed { i, v -> v.copy(quality = if (i < 2) "4K" else "FHD") })
        assertEquals(heavy.variants[2].url, autoNextUrl(heavy, first.url, 0))
        assertEquals(heavy.variants[3].url, autoNextUrl(heavy, heavy.variants[2].url, 1))
        assertEquals(second.url, autoNextUrl(heavy.copy(variants = heavy.variants.take(2)), first.url, 0))
    }

    @Test
    fun openingLabelCountsOnlyWhenThereIsAChoice() {
        val group = movie.toPlaybackGroup()
        assertEquals("Abrindo a fonte 2 de ${group.variants.size}…", openingLabel(group, group.variants[1].url))
        assertEquals("", openingLabel(group, "https://fora.test"))
        val single = group.copy(variants = group.variants.take(1), variant_count = 1)
        assertEquals("", openingLabel(single, single.primary.url))
    }
}
