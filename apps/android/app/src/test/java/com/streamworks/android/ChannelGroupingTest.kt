package com.streamworks.android

import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ChannelGroupingTest {

    @Test
    fun `channelId gera hash MD5 de 12 hex chars`() {
        val id = ChannelGrouping.channelId("http://stream.test/live")
        assertEquals(12, id.length)
        assertTrue(id.all { it in "0123456789abcdef" })
    }

    @Test
    fun `channelId é deterministico`() {
        val id1 = ChannelGrouping.channelId("http://stream.test/live")
        val id2 = ChannelGrouping.channelId("http://stream.test/live")
        assertEquals(id1, id2)
    }

    @Test
    fun `isGarbageTitle detecta contaminação por User-Agent`() {
        assertTrue(ChannelGrouping.isGarbageTitle("Canal chrome/149.0 Safari"))
        assertTrue(ChannelGrouping.isGarbageTitle("Canal tvg-id=abc"))
        assertTrue(ChannelGrouping.isGarbageTitle("Canal mozilla/5.0 gecko)"))
    }

    @Test
    fun `isGarbageTitle detecta titulo excessivamente longo`() {
        assertTrue(ChannelGrouping.isGarbageTitle("x".repeat(300)))
    }

    @Test
    fun `isGarbageTitle aceita titulo normal`() {
        assertFalse(ChannelGrouping.isGarbageTitle("Globo News"))
    }

    @Test
    fun `cleanTitle remove bullet e categoria pos-fixada`() {
        val cleaned = ChannelGrouping.cleanTitle("Globo News • categoria • br-main")
        assertEquals("Globo News", cleaned)
    }

    @Test
    fun `cleanTitle remove pipe com country code`() {
        val cleaned = ChannelGrouping.cleanTitle("Channel BR | US")
        assertEquals("Channel BR", cleaned)
    }

    @Test
    fun `cleanTitle remove sufixo HEVC`() {
        val cleaned = ChannelGrouping.cleanTitle("Canal HD (HEVC)")
        assertEquals("Canal HD", cleaned)
    }

    @Test
    fun `cleanTitle remove sufixo H265`() {
        val cleaned = ChannelGrouping.cleanTitle("Canal (H.265)")
        assertEquals("Canal", cleaned)
    }

    @Test
    fun `cleanTitle normaliza espacos multiplos`() {
        val cleaned = ChannelGrouping.cleanTitle("Canal    com     espacos")
        assertEquals("Canal com espacos", cleaned)
    }

    @Test
    fun `detectQuality identifica 4K`() {
        assertEquals("4K", ChannelGrouping.detectQuality("Canal 4K"))
        assertEquals("4K", ChannelGrouping.detectQuality("Canal UHD"))
        assertEquals("4K", ChannelGrouping.detectQuality("Canal 2160p"))
    }

    @Test
    fun `detectQuality identifica FHD`() {
        assertEquals("FHD", ChannelGrouping.detectQuality("Canal FHD"))
        assertEquals("FHD", ChannelGrouping.detectQuality("Canal 1080"))
    }

    @Test
    fun `detectQuality identifica HD`() {
        assertEquals("HD", ChannelGrouping.detectQuality("Canal HD"))
        assertEquals("HD", ChannelGrouping.detectQuality("Canal 720p"))
    }

    @Test
    fun `detectQuality default SD`() {
        assertEquals("SD", ChannelGrouping.detectQuality("Canal"))
    }

    @Test
    fun `channelBaseName remove qualidade e tags`() {
        val base = ChannelGrouping.channelBaseName("Globo HD [ALTER]")
        assertEquals("GLOBO", base)
    }

    @Test
    fun `channelBaseName preserva numero do canal`() {
        val base = ChannelGrouping.channelBaseName("Globo 5 HD")
        assertTrue(base.contains("5"))
    }

    @Test
    fun `channelBrand remove numero final`() {
        val brand = ChannelGrouping.channelBrand("Globo 5")
        assertEquals("GLOBO", brand)
    }

    @Test
    fun `channelDisplayName preserva acentos`() {
        val display = ChannelGrouping.channelDisplayName("São Paulo HD")
        assertTrue(display.contains("São Paulo"))
    }

    @Test
    fun `variantLabel inclui qualidade e fonte`() {
        val ch = Channel(
            id = "abc",
            title = "Globo HD [ALTER]",
            url = "http://x",
            quality = "HD",
            source = "br-main",
        )
        val label = ChannelGrouping.variantLabel(ch)
        assertTrue(label.contains("HD"))
        assertTrue(label.contains("br-main"))
    }

    @Test
    fun `buildChannelGroups agrupa por nome-base`() {
        val channels = listOf(
            Channel(id = "1", title = "Globo HD", url = "http://a", quality = "HD", source = "s1"),
            Channel(id = "2", title = "Globo FHD", url = "http://b", quality = "FHD", source = "s2"),
            Channel(id = "3", title = "SBT", url = "http://c", quality = "SD", source = "s1"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals(2, groups.size)
        val globo = groups.find { it.display_name.contains("Globo") }
        assertNotNull(globo)
        assertEquals(2, globo!!.variant_count)
    }

    @Test
    fun `buildChannelGroups ordena variantes por qualidade descendente`() {
        val channels = listOf(
            Channel(id = "1", title = "X SD", url = "http://a", quality = "SD", source = "s1"),
            Channel(id = "2", title = "X FHD", url = "http://b", quality = "FHD", source = "s2"),
            Channel(id = "3", title = "X HD", url = "http://c", quality = "HD", source = "s3"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals(listOf("FHD", "HD", "SD"), groups[0].variants.map { it.quality })
    }

    @Test
    fun `buildChannelGroups deduplica URLs iguais`() {
        val channels = listOf(
            Channel(id = "1", title = "X", url = "http://dup", source = "s1"),
            Channel(id = "2", title = "X", url = "http://dup", source = "s2"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals(1, groups[0].variant_count)
    }

    @Test
    fun `buildChannelGroups herda logo do primeiro com logo`() {
        val channels = listOf(
            Channel(id = "1", title = "X", url = "http://a", logo = "", source = "s1"),
            Channel(id = "2", title = "X", url = "http://b", logo = "http://logo.png", source = "s2"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals("http://logo.png", groups[0].logo)
    }
}
