package com.streamworks.android.ui

import com.streamworks.android.catalog.*
import org.junit.Assert.*
import org.junit.Test

class CategoryFiltersTest {
    private val defaults = categoryFilters("esportes", "BR")

    @Test fun combinedChoicesProduceTheHubQueryWithoutLosingTheCategory() {
        val fields = listOf("PT", "HD", "HLS", "instavel", "1", "Rede", "futebol")
        val selected = Dimension.entries.zip(fields).fold(defaults) { filters, (dim, value) ->
            dim.choose(filters, value)
        }
        assertEquals(fields, Dimension.entries.map { it.value(selected) })
        assertEquals(mapOf("category" to "esportes", "country" to "PT", "quality" to "HD",
            "format" to "HLS", "health" to "instavel", "adult" to "1", "brand" to "Rede", "sport" to "futebol"), selected.toQuery().toMap())
        val cleared = Dimension.entries.fold(selected) { f, dim -> dim.choose(f, null) }
        assertEquals(mapOf("category" to "esportes", "health" to "all", "adult" to "all"), cleared.toQuery().toMap())
    }

    @Test fun unknownCountryIsDifferentFromAllAndMissingSelectionCanBeRemoved() {
        val pages = CategoryPages("esportes", filters = defaults, facets = mapOf("country" to
            listOf(IndexFacetValue("", "", 4), IndexFacetValue("PT", "PT", 8))))
        assertEquals(listOf(null, "BR", "", "PT"), Dimension.COUNTRY.choices(pages))
        assertEquals("__UNKNOWN__", Dimension.COUNTRY.choose(defaults, "").toQuery().toMap()["country"])
        assertEquals("Sem país", Dimension.COUNTRY.label(""))
        assertEquals("Funcionando", Dimension.HEALTH.label(Dimension.HEALTH.value(defaults)))
        assertEquals("Livre", Dimension.RATING.label(Dimension.RATING.value(defaults)))
        assertEquals(defaults, Dimension.HEALTH.choose(defaults, "working"))
        assertEquals(defaults, Dimension.RATING.choose(defaults, "0"))
    }

    @Test fun customFiltersNeverShowUnfilteredLocalCardsWhileLoadingOrAfterFailure() {
        val source = ChannelVariant("id", "Teste", "https://example.test/stream", country = "BR", indexHealth = "instavel")
        val card = ChannelGroup("key", "Teste", "Marca", primary = source, variants = listOf(source))
        val pages = CategoryPages("esportes", filters = defaults.copy(formats = setOf("TS")), custom = true)
        assertTrue(categoryView("esportes", listOf(card), pages).cards.isEmpty())
        assertTrue(categoryView("esportes", listOf(card), pages.copy(failed = true)).cards.isEmpty())
        assertEquals(listOf(card), categoryView("esportes", listOf(card), null).cards)
        assertEquals("BR · SD · Instável · Fonte 1", SourceChoice.rowLabel(listOf(source), source))
        assertNull(SourceChoice.healthLabel("desconhecido"))
    }
}
