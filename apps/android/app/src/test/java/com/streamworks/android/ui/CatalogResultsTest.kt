package com.streamworks.android.ui

import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import org.junit.Assert.*
import org.junit.Test

class CatalogResultsTest {
    private val results = CatalogResults()
    private fun card(name: String, quality: String = "HD", brand: String = "Marca"): ChannelGroup {
        val v = ChannelVariant(name, name, "https://example.invalid", source = "Origem")
        return ChannelGroup(name, name, brand, group = "Futebol", qualities = listOf(quality), primary = v, variants = listOf(v))
    }

    @Test fun accentRankingDeduplicationFuzzyAndQuality() {
        val groups = listOf(card("Canal Ação"), card("Ação TV", "SD"), card("Ação"), card("Outro", brand = "Ação"))
        val index = SearchIndex(CatalogSnapshot(1, 1, 4, emptyList(), mapOf("a" to groups, "b" to groups), emptyMap()))
        fun search(q: String, quality: String? = null) = results.searchGroups(index, q, quality).map { it.key }
        assertEquals(listOf("Ação", "Ação TV", "Outro", "Canal Ação"), search("ACAO"))
        assertEquals(listOf("Ação TV"), search("ação", "SD"))
        assertEquals(listOf("Canal Ação"), search("cnl"))
        assertEquals(4, search("futebol").size)
        assertEquals(4, search("origem").size)
        assertTrue(search(" ").isEmpty())
        assertTrue(search("xy").isEmpty())
        assertTrue(search("inexistente").isEmpty())
    }

    @Test fun sectionOrderAndSnapshotInvalidation() {
        val groups = listOf(card("Outro"), card("UFC"), card("ESPN 2"))
        val sections = results.sectionsFor("esportes", groups)
        assertEquals(listOf("ESPN", "UFC", "Futebol"), sections.map { it.first })
        assertSame(sections, results.sectionsFor("esportes", groups))
        assertEquals(listOf("Futebol" to groups.take(1)), results.sectionsFor("esportes", groups.take(1)))
        assertEquals(listOf("" to groups), results.sectionsFor("outro", groups))
    }
}
