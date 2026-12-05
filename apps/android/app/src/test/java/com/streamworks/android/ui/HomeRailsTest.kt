package com.streamworks.android.ui

import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.player.playbackErrorMessage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HomeRailsTest {
    private fun group(key: String): ChannelGroup {
        val v = ChannelVariant(id = "$key-1", title = key, url = "https://example.invalid/$key.m3u8")
        return ChannelGroup(key = key, display_name = key, brand = key, primary = v, variants = listOf(v))
    }

    @Test
    fun `fileiras da tela inicial não repetem os destaques`() {
        // Regressão (caixa, 2026-12-05): Esportes e Notícias começavam pelos
        // mesmos canais da fileira "Em Destaque".
        val rails = withoutFeaturedRepeats(
            mapOf(
                FEATURED_SLUG to listOf(group("pfl"), group("bandnews")),
                "esportes" to listOf(group("pfl"), group("nfl")),
                "noticias" to listOf(group("bandnews")),
            ),
        )
        assertEquals(listOf("pfl", "bandnews"), rails.getValue(FEATURED_SLUG).map { it.key })
        assertEquals(listOf("nfl"), rails.getValue("esportes").map { it.key })
        assertTrue(rails.getValue("noticias").isEmpty())
    }

    @Test
    fun `sem destaques as fileiras ficam como vieram`() {
        val original = mapOf("esportes" to listOf(group("pfl")))
        assertEquals(original, withoutFeaturedRepeats(original))
    }

    @Test
    fun `chip Todos conta os canais publicados, não a soma das categorias`() {
        // Regressão (caixa, 2026-12-05): o chip dizia 83066 com 46006 canais.
        val cats = listOf(Category("destaque", "Em Destaque", 31), Category("esportes", "Esportes", 701))
        val snap = CatalogSnapshot(1L, 2, 46006, cats, emptyMap(), emptyMap())
        assertEquals(46006, allChannelsCount(snap))
        assertEquals(732, allChannelsCount(snap.copy(channelCount = 0)))
    }

    @Test
    fun `erro de reprodução vira texto curto, sem o detalhe do ExoPlayer`() {
        // Regressão (caixa, 2026-12-05): a tela listava os 20 extratores.
        val parsing = playbackErrorMessage("ERROR_CODE_PARSING_CONTAINER_UNSUPPORTED")
        assertEquals("A fonte respondeu, mas não entregou vídeo. Tente outra fonte.", parsing)
        assertTrue(playbackErrorMessage("ERROR_CODE_IO_BAD_HTTP_STATUS").startsWith("A fonte recusou"))
        assertTrue(playbackErrorMessage("ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT").startsWith("Sem resposta"))
        assertTrue(playbackErrorMessage("ERROR_CODE_DECODING_FORMAT_UNSUPPORTED").startsWith("Este aparelho"))
        assertTrue(playbackErrorMessage("ERROR_CODE_DRM_UNSPECIFIED").contains("DRM"))
        val other = playbackErrorMessage("ERROR_CODE_UNSPECIFIED")
        assertTrue(other.contains("ERROR_CODE_UNSPECIFIED"))
        assertFalse(other.contains("Extractor"))
    }
}
