package com.streamworks.android.ui

import com.streamworks.android.data.VodMeta
import com.streamworks.android.data.VodTitle
import org.junit.Assert.assertEquals
import org.junit.Test

class CinemaLabelsTest {
    @Test
    fun `episódio não repete o nome da série nem o código SxxEyy`() {
        // Caixa MXQ, 2026-12-05: a lista mostrava "#blackAF S01E02" em todas as linhas.
        assertEquals("Episódio 2", episodeLabel(VodTitle(id = "e", title = "#blackAF S01E02", episode = 2), "#blackAF"))
        assertEquals("O começo", episodeLabel(VodTitle(id = "e", title = "#blackAF - S01E01 - O começo", episode = 1), "#blackAF"))
        for (title in listOf("Império_ O Inicio S01E03", "Império - O Início S01E03", "IMPÉRIO O Início S01 E03")) {
            assertEquals("Episódio 3", episodeLabel(VodTitle(id = "e", title = title, episode = 3), "Império: O Início"))
        }
        assertEquals("Piloto", episodeLabel(VodTitle(id = "e", title = "Piloto", episode = 1), "Série X"))
        assertEquals("Episódio ?", episodeLabel(VodTitle(id = "e", title = "Série X s2e10"), "Série X"))
    }

    @Test
    fun `títulos repetidos entre fontes aparecem uma vez`() {
        val a = VodTitle(id = "1", title = "#Comvocê: Volume 2", year = 2021)
        val b = VodTitle(id = "2", title = "#ComVocê: Volume 2", year = 2021, source = "outra")
        val c = VodTitle(id = "3", title = "#Comvocê: Volume 2", year = 2022)
        val d = VodTitle(id = "4", title = "x", meta = VodMeta(title = "#Comvocê: Volume 2", year = 2021))
        assertEquals(listOf("1", "3"), withoutRepeatedTitles(emptyList(), listOf(a, b, c, d)).map { it.id })
        assertEquals(emptyList<String>(), withoutRepeatedTitles(listOf(a), listOf(b)).map { it.id })
    }

    @Test
    fun `subtítulo e imagem do TMDB`() {
        val t = VodTitle(id = "1", title = "x", genre = "Filmes", meta = VodMeta(year = 2024, genres = listOf("Terror", "Comédia", "Drama")))
        assertEquals("2024 · Terror, Comédia", t.subtitleLine())
        assertEquals("Filmes", VodTitle(id = "2", title = "y", genre = "Filmes").subtitleLine())
        assertEquals("https://image.tmdb.org/t/p/w342/a.jpg", tmdbImage("/a.jpg", "w342"))
        assertEquals(null, tmdbImage("", "w342"))
    }

    @Test
    fun `fonte aparece como Fonte N, não pelo id do pipeline`() {
        val a = com.streamworks.android.catalog.ChannelVariant(id = "a", title = "x", url = "https://a", source = "br-tenorioabs")
        val b = com.streamworks.android.catalog.ChannelVariant(id = "b", title = "x", url = "https://b", source = "disc26-branden-iptvfast")
        assertEquals("Fonte 1", variantName(listOf(a, b), a))
        assertEquals("Fonte 2", variantName(listOf(a, b), b))
        assertEquals("Fonte", variantName(listOf(a), b))
    }

    @Test
    fun `histórico não usa o id da fonte como marca`() {
        val group = com.streamworks.android.catalog.Channel(id = "c", title = "Desimpedidos", url = "https://c", source = "br-xkzin-vod-01", group = "Esportes").asGroup()
        assertEquals("", group.brand)
        assertEquals("Esportes", group.group)
    }
}
