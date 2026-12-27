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

    /** "Outros" só faz sentido ao lado de outra seção; sozinho, vale o nome da categoria. */
    @Test fun categoryWithoutKnownBrandHasNoOthersSection() {
        val unknown = listOf(card("Arena 1"), card("Arena 2")).map { it.copy(group = "Geral") }
        assertEquals(listOf("" to unknown), results.sectionsFor("esportes", unknown))
        val mixed = unknown + card("ESPN 2")
        assertEquals(listOf("ESPN", "Outros"), results.sectionsFor("esportes", mixed).map { it.first })
    }

    @Test fun categoryTitleFindsChannelsEvenWhenPlaylistUsesAnotherGroup() {
        val group = card("Arena")
        val categories = listOf(com.streamworks.android.catalog.Category("sport", "Esportes", 1))
        val index = SearchIndex(CatalogSnapshot(1, 1, 1, categories,
            mapOf("featured" to listOf(group), "sport" to listOf(group)), emptyMap()))
        assertEquals(listOf(group), results.searchGroups(index, "esportes", null))
    }

    @Test fun thirtyThousandChannelsOnWorker() = kotlinx.coroutines.runBlocking {
        val caller = Thread.currentThread()
        val cards = List(30_000) { card("Arena $it") }
        val index = SearchIndex(CatalogSnapshot(1, 1, cards.size, emptyList(), mapOf("a" to cards), emptyMap()))
        val samples = mutableListOf<Double>()
        repeat(12) { round ->
            val start = System.nanoTime()
            val matches = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Default) {
                assertNotSame(caller, Thread.currentThread())
                results.searchGroups(index, "arena", null)
            }
            val elapsed = (System.nanoTime() - start) / 1_000_000.0
            if (round >= 3) samples.add(elapsed)
            assertEquals(30_000, matches.size)
            assertSame(cards.last(), matches.last())
        }
        val median = samples.sorted()[samples.size / 2]
        println("Filtro de 30 mil canais: mediana $median ms")
        assertTrue("Mediana $median ms", median <= 100.0)
    }
}
