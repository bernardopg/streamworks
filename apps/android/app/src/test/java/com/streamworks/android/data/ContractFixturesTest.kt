package com.streamworks.android.data

import com.streamworks.android.catalog.CatalogV2Chunk
import com.streamworks.android.catalog.CatalogV2Manifest
import com.streamworks.android.catalog.ChannelIndexMapper
import com.streamworks.android.catalog.PublishedCatalogEnvelope
import com.streamworks.android.catalog.V3Catalog
import com.streamworks.android.catalog.V3Manifest
import com.streamworks.android.catalog.WireBrands
import com.streamworks.android.catalog.WireCategories
import com.streamworks.android.catalog.WireGroupsPage
import com.streamworks.android.catalog.WireLookup
import com.sun.net.httpserver.HttpServer
import java.io.File
import java.net.InetSocketAddress
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Os mesmos corpos HTTP do Control Room que o Vitest lê, sem cópia no APK. */
class ContractFixturesTest {
    private val fixtures = generateSequence(File("").absoluteFile) { it.parentFile }
        .map { it.resolve("tests/fixtures/contracts") }.first { it.isDirectory }
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }

    private inline fun <reified T> read(name: String): T =
        json.decodeFromString(fixtures.resolve("$name.json").readText())

    @Test fun publishedGenerationsAgree() {
        val snapshot = requireNotNull(read<PublishedCatalogEnvelope>("catalog-snapshot").snapshot)
        val group = snapshot.groupsByCategory.getValue("todos").single()
        assertEquals("NEWS", group.key)
        val manifest = read<CatalogV2Manifest>("catalog-v2-manifest")
        val chunk = read<CatalogV2Chunk>("catalog-v2-chunks")
        assertEquals(manifest.chunks.single().category, chunk.category)
        assertEquals(group.primary.url, chunk.groups.single().primary.url)
        val v3 = read<V3Manifest>("catalog-v3-manifest")
        v3.validate("")
        val catalog = V3Catalog(v3)
        catalog.append(json, fixtures.resolve("catalog-v3-parts.json"), v3.parts.single())
        assertEquals(group.key, catalog.snapshot("teste").groupsByCategory.getValue("todos").single().key)
    }

    @Test fun searchAndFavoritesKeepTheSameChannel() {
        val categories = read<WireCategories>("categories")
        assertTrue(categories.categories.any { it.slug == "noticias" && it.count == 1 })
        assertEquals("noticias", read<WireBrands>("category-brands").category)
        val wire = read<WireGroupsPage>("channel-groups").groups.single()
        val group = requireNotNull(ChannelIndexMapper.toCard(wire)).group
        assertEquals("Jornal", group.display_name)
        assertEquals("news", group.primary.id)
        val lookup = read<WireLookup>("channel-groups-lookup")
        assertEquals(group.primary.url, lookup.groups.getValue("NEWS").variants.single().url)
        val document = read<JsonObject>("preferences").getValue("preferences").jsonObject
        assertEquals(group.primary.id, PreferencesDocument.parse(document).favorites.single().id)
    }

    /** ADD-10: sem declarar `remote=1`, o app recebe o motivo no lugar do caminho relativo. */
    @Test fun remoteServerStreamsAskForAnUpdate() {
        val streams = read<AddonStreams>("addons-streams-remote-older").streams
        assertEquals(listOf(false), streams.map { it.playable })
        assertEquals("", streams.single().url)
        assertTrue(streams.unplayableReason().contains("atualize o aplicativo"))
        val items = read<AddonPage>("addons-catalog-remote-older").items
        assertTrue(items.isNotEmpty() && items.all { it.poster.isEmpty() })
    }

    @Test fun clientReadsGuideEpisodesAndAddons() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/api/") { exchange ->
            val name = exchange.requestURI.path.removePrefix("/api/")
                .replace(Regex("^vod/series/[^/]+/episodes$"), "vod-series-episodes")
                .replace(Regex("^addons/(catalog|meta|streams|subtitles)/.+$")) { "addons-" + it.groupValues[1] }
                .replace('/', '-')
            val file = fixtures.resolve("$name.json")
            if (file.isFile) {
                val bytes = file.readBytes()
                exchange.sendResponseHeaders(200, bytes.size.toLong())
                exchange.responseBody.use { it.write(bytes) }
            } else {
                exchange.sendResponseHeaders(404, -1)
                exchange.close()
            }
        }
        server.start()
        try {
            val client = RemoteHubClient("http://127.0.0.1:${server.address.port}")
            assertEquals(1L, client.stats().metrics.live_channels)
            val live = client.guideNow(1).single()
            val id = live.groups.single().primary.tvg_id
            assertEquals("news.br", id)
            assertEquals("Jornal", live.guide.values.single().now?.title)
            assertEquals(live.guide.values.single().now, client.guide(listOf(id)).guide.getValue(id).now)
            assertEquals("Lua", client.titles("movies", "", 0).items.single().title)
            assertEquals("Jornal", client.titles("recordings", "", 0).items.single().title)
            val page = client.titles("series", "", 0)
            assertTrue(page.grouped)
            val series = page.items.single()
            assertEquals("Minha Série", series.title)
            val episode = client.episodes(series.id).items.single()
            assertEquals("https://vod.example/series/show/S01E01.mp4", client.sources(episode.id).single().url)
            val row = client.addonCatalogs().catalogs.single()
            assertEquals(client.addonsInstalled().addons.single().id, row.addon)
            val item = client.addonCatalog(row).items.single()
            assertEquals("Lua", item.name)
            assertEquals(item.id, client.addonSearch("Lua").rows.single().items.single().id)
            assertEquals(item.name, client.addonMeta(item.type, item.id)?.name)
            val stream = client.addonStreams(item.type, item.id, "", "").single()
            assertEquals("https://video.invalid/lua.mp4", stream.url)
            assertEquals("pt", client.addonSubtitles(item.type, item.id).single().lang)
        } finally {
            server.stop(0)
        }
    }
}
