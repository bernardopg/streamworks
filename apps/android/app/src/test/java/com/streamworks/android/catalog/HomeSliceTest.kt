package com.streamworks.android.catalog

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HomeSliceTest {
    private fun group(key: String): ChannelGroup {
        val v = ChannelVariant(id = "$key-1", title = key, url = "https://example.invalid/$key.m3u8")
        return ChannelGroup(key = key, display_name = key, brand = key, primary = v, variants = listOf(v))
    }

    @Test
    fun `recorte mantém categorias e contagens e corta cada fileira`() {
        // ATV-09 (caixa MXQ, 2026-12-05): ler o cache inteiro levava ~17 s.
        val big = (1..100).map { group("c$it") }
        val snap = CatalogSnapshot(
            builtAt = 1L,
            sourceCount = 3,
            channelCount = 46006,
            categories = listOf(Category("esportes", "Esportes", 100), Category("noticias", "Notícias", 2)),
            groupsByCategory = mapOf("esportes" to big, "noticias" to big.take(2)),
            brandsByCategory = mapOf("esportes" to listOf(Brand("ESPN", 4))),
            runId = "run-1",
            origin = "published",
        )
        val slice = homeSliceOf(snap)
        assertEquals(HOME_SLICE_GROUPS, slice.groupsByCategory.getValue("esportes").size)
        assertEquals(big.take(HOME_SLICE_GROUPS), slice.groupsByCategory.getValue("esportes"))
        assertEquals(2, slice.groupsByCategory.getValue("noticias").size)
        assertEquals(snap.categories, slice.categories)
        assertEquals(46006, slice.channelCount)
        assertEquals("run-1", slice.runId)
        assertTrue(slice.brandsByCategory.isEmpty())
        assertFalse(slice.partial)
    }

    @Test
    fun `marca de recorte não vai para o disco`() {
        val snap = CatalogSnapshot(1L, 0, 0, emptyList(), emptyMap(), emptyMap(), partial = true)
        val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
        val text = json.encodeToString(CatalogSnapshot.serializer(), snap)
        assertFalse(text.contains("partial"))
        assertFalse(json.decodeFromString(CatalogSnapshot.serializer(), text).partial)
    }
}
