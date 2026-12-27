package com.streamworks.android

import com.streamworks.android.catalog.Categorizer
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.M3uParser
import com.streamworks.android.catalog.Profile
import com.streamworks.android.catalog.PublishedCatalogEnvelope
import com.streamworks.android.catalog.SourceSpec
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.ui.SearchResults
import com.streamworks.android.ui.nextVariantUrl
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CatalogLogicTest {

    private val src = SourceSpec(name = "br-main", url = "http://x", group = "country/br")

    @Test
    fun parseExtinf_extractsAttrsAndTitle() {
        val line = """#EXTINF:-1 tvg-id="espn2.br" tvg-logo="http://l/e.png" group-title="Sports",ESPN 2 FHD"""
        val (attrs, title) = M3uParser.parseExtinf(line)
        assertEquals("espn2.br", attrs["tvg-id"])
        assertEquals("http://l/e.png", attrs["tvg-logo"])
        assertEquals("Sports", attrs["group-title"])
        assertEquals("ESPN 2 FHD", title)
    }

    @Test
    fun parseM3u_pairsExtinfWithUrl() {
        val content = """
            #EXTM3U
            #EXTINF:-1 tvg-name="Globo",Globo HD
            http://host/globo.m3u8
            #EXTINF:-1,SporTV
            http://host/sportv.ts
        """.trimIndent()
        val entries = M3uParser.parseM3u(content, src)
        assertEquals(2, entries.size)
        assertEquals("Globo HD", entries[0].title)
        assertEquals("http://host/globo.m3u8", entries[0].url)
        assertEquals("br-main", entries[0].source)
    }

    @Test
    fun normalize_rejectsBadSchemesAndDedups() {
        val entries = M3uParser.parseM3u(
            """
            #EXTINF:-1,JS
            javascript:alert(1)
            #EXTINF:-1,Good
            http://host/a.m3u8
            #EXTINF:-1,Dup
            http://host/a.m3u8
            #EXTINF:-1,Local
            http://localhost/x.m3u8
            """.trimIndent(),
            src,
        )
        val out = M3uParser.normalize(entries, emptyList())
        assertEquals(1, out.size)
        assertEquals("http://host/a.m3u8", out[0].url)
    }

    @Test
    fun baseName_groupsVariantsTogether() {
        // "ESPN2 HD" e "ESPN 2 FHD [ALTER]" → mesma chave "ESPN 2".
        assertEquals("ESPN 2", ChannelGrouping.channelBaseName("ESPN2 HD"))
        assertEquals("ESPN 2", ChannelGrouping.channelBaseName("ESPN 2 FHD [ALTER]"))
        assertEquals("ESPN", ChannelGrouping.channelBaseName("ESPN HD"))
    }

    @Test
    fun brand_stripsTrailingNumber() {
        assertEquals("ESPN", ChannelGrouping.channelBrand("ESPN 2 FHD"))
        assertEquals("SPORTV", ChannelGrouping.channelBrand("SporTV 3 HD"))
    }

    @Test
    fun quality_detectedFromTitle() {
        assertEquals("4K", ChannelGrouping.detectQuality("Canal UHD 2160"))
        assertEquals("FHD", ChannelGrouping.detectQuality("Globo 1080"))
        assertEquals("HD", ChannelGrouping.detectQuality("Globo HD"))
        assertEquals("SD", ChannelGrouping.detectQuality("Globo"))
    }

    @Test
    fun garbageTitle_filtersUserAgents() {
        assertTrue(ChannelGrouping.isGarbageTitle("Mozilla/5.0 Chrome/124.0"))
        assertFalse(ChannelGrouping.isGarbageTitle("ESPN 2"))
    }

    @Test
    fun stripAccents_viaBaseName() {
        assertEquals("NOTICIAS", ChannelGrouping.channelBaseName("Notícias"))
    }

    @Test
    fun buildGroups_collapsesAndSortsByQuality() {
        val chans = listOf(
            Channel(id = ChannelGrouping.channelId("u1"), title = "ESPN 2 HD", url = "u1", source = "a", quality = "HD"),
            Channel(id = ChannelGrouping.channelId("u2"), title = "ESPN2 FHD", url = "u2", source = "b", quality = "FHD"),
            Channel(id = ChannelGrouping.channelId("u3"), title = "ESPN HD", url = "u3", source = "a", quality = "HD"),
        )
        val groups = ChannelGrouping.buildChannelGroups(chans)
        assertEquals(2, groups.size)
        // A chave de grupo cola os espaços (igual ao backend): "ESPN 2" -> "ESPN2".
        val espn2 = groups.first { it.key == "ESPN2" }
        assertEquals(2, espn2.variant_count)
        // Primary = melhor qualidade (FHD).
        assertEquals("FHD", espn2.primary.quality)
    }

    @Test
    fun nextVariantUrl_advancesInDeclaredOrderAndStopsAtTheEnd() {
        val variants = listOf("u1", "u2", "u3").mapIndexed { index, url ->
            ChannelVariant(id = "v$index", title = "Canal", url = url)
        }
        val group = ChannelGroup(
            key = "CANAL",
            display_name = "Canal",
            brand = "CANAL",
            primary = variants.first(),
            variants = variants,
            variant_count = variants.size,
        )

        assertEquals("u2", nextVariantUrl(group, "u1"))
        assertEquals("u3", nextVariantUrl(group, "u2"))
        assertEquals(null, nextVariantUrl(group, "u3"))
        assertEquals(null, nextVariantUrl(group, "desconhecida"))
    }

    @Test
    fun searchResults_onlyMatchTheQueryAndFilterThatProducedThem() {
        val stale = SearchResults(query = "glob", quality = null, groups = emptyList())

        // Enquanto o debounce não roda, o resultado antigo não pode ser tratado
        // como resposta do termo atual — senão a tela pisca "nada encontrado".
        assertFalse(stale.matches("globo", null))
        assertFalse(stale.matches("glob", "HD"))
        assertTrue(stale.matches("glob", null))
        assertFalse(SearchResults.EMPTY.matches("globo", null))
        assertTrue(SearchResults.EMPTY.matches("", null))
    }

    @Test
    fun categorizer_assignsViaProfileAndDestaque() {
        val chans = listOf(
            Channel(id = "a1", title = "ESPN", url = "http://h/espn.m3u8", source = "br-main", quality = "HD", logo = "http://l/e.png"),
            Channel(id = "a2", title = "Globo News", url = "http://h/gn.m3u8", source = "br-news", quality = "HD", logo = "http://l/g.png"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", sources = listOf("br-main"), include = listOf("espn")),
            Profile(slug = "brasil-noticias", sources = listOf("br-news"), include = listOf("news", "globo")),
        )
        val result = Categorizer.build(chans, profiles)
        val slugs = result.categories.map { it.slug }
        assertTrue("esportes" in slugs)
        assertTrue("noticias" in slugs)
        // Destaque criado a partir das categorias com canais.
        assertTrue("destaque" in slugs)
        assertTrue(result.groupsByCategory["esportes"]!!.any { it.display_name.contains("ESPN") })
    }

    @Test
    fun profileLimitCountsTheCategoryAndLeftoversStayInTodos() {
        val channels = listOf(
            Channel(id = "all", title = "Canal Base", url = "http://h/base.m3u8", source = "base"),
            Channel(id = "community-1", title = "Canal Comunidade 1", url = "http://h/c1.m3u8", source = "community"),
            Channel(id = "community-2", title = "Canal Comunidade 2", url = "http://h/c2.m3u8", source = "community"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-todos", sources = listOf("base")),
            Profile(slug = "brasil-comunidade", sources = listOf("community"), max_entries = 1),
        )

        val result = Categorizer.build(channels, profiles)
        val titles = result.groupsByCategory["todos"].orEmpty().map { it.display_name }

        // Mesma regra do servidor: o teto olha os títulos já aceitos na
        // categoria, e quem fica de fora volta por "Todos". Nenhum canal some.
        assertEquals(listOf("Canal Base", "Canal Comunidade 1", "Canal Comunidade 2"), titles.sorted())
    }

    @Test
    fun normalizeRejectsProtocolsUnsupportedByTheEmbeddedPlayer() {
        val entries = M3uParser.parseM3u(
            """
            #EXTM3U
            #EXTINF:-1,HTTP
            https://host/channel.m3u8
            #EXTINF:-1,RTMP
            rtmp://host/channel
            """.trimIndent(),
            src,
        )

        val out = M3uParser.normalize(entries, emptyList())

        assertEquals(listOf("https://host/channel.m3u8"), out.map { it.url })
    }

    @Test
    fun publishedSnapshotContractKeepsRunIdAndRemainsBackwardCompatible() {
        val envelope = Json.decodeFromString<PublishedCatalogEnvelope>(
            """{
              "ok": true,
              "contract": "streamworks_catalog_snapshot_v1",
              "run_id": "run-123",
              "snapshot": {
                "builtAt": 1,
                "sourceCount": 1,
                "channelCount": 1,
                "categories": [],
                "groupsByCategory": {},
                "brandsByCategory": {}
              }
            }""".trimIndent(),
        )

        assertTrue(envelope.ok)
        assertEquals("run-123", envelope.run_id)
        val snapshot = envelope.snapshot!!
        assertEquals("embedded", snapshot.origin)
        assertEquals("", snapshot.runId)
    }
}
