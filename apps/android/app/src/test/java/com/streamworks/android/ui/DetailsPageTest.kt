package com.streamworks.android.ui

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.VodMeta
import com.streamworks.android.data.VodSource
import com.streamworks.android.data.VodTitle
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** UX-06: o que a página de detalhes mostra, sem depender da tela. */
class DetailsPageTest {
    private fun channel(key: String, category: String) =
        ChannelVariant(id = key, title = key, url = "https://fixture.invalid/$key.m3u8", source = "fonte-tecnica").let {
            ChannelGroup(key = key, display_name = key, brand = "", group = category, primary = it, variants = listOf(it))
        }

    private fun movie(id: String, vararg genres: String, episode: Int? = null) =
        VodTitle(id = id, title = id, genres = genres.toList(), episode = episode)

    @Test fun runtimeReadsLikeAProgrammeGuide() {
        assertEquals("1h 58min", runtimeLabel(118))
        assertEquals("45min", runtimeLabel(45))
        assertEquals("2h", runtimeLabel(120))
        assertNull(runtimeLabel(null))
        assertNull(runtimeLabel(0))
    }

    @Test fun titleFactsSkipWhatTheServerDoesNotKnow() {
        val known = movie("a", "Ação").copy(year = 2021, meta = VodMeta(runtime = 118, certification = "14"))
        assertEquals("2021 · Ação · 1h 58min · 14", titleFacts(known))
        assertEquals("Ação", titleFacts(movie("b", "Ação").copy(meta = VodMeta(certification = ""))))
        assertEquals("", titleFacts(movie("c")))
    }

    @Test fun similarTitlesPutMoreSharedGenresFirstAndNeverTheTitleItself() {
        val item = movie("alvo", "Ação", "Drama")
        val loaded = listOf(movie("um", "ação"), item, movie("dois", "Drama", "Ação"), movie("outro", "Comédia"))
        assertEquals(listOf("dois", "um"), similarTitles(item, loaded).map { it.id })
        assertTrue(similarTitles(movie("sem-genero"), loaded).isEmpty())
        // A página do episódio já tem a temporada por trás; parecidos não ajudam.
        assertTrue(similarTitles(movie("ep", "Ação", episode = 1), loaded).isEmpty())
    }

    @Test fun similarTitlesFallBackToTheGenreOfTheSource() {
        val item = VodTitle(id = "alvo", title = "alvo", genre = "Terror")
        assertEquals(listOf("par"), similarTitles(item, listOf(item, VodTitle(id = "par", title = "par", genre = "TERROR"))).map { it.id })
    }

    @Test fun similarChannelsStayInTheCategoryAndRespectTheLimit() {
        val target = channel("alvo", "Esportes")
        val indexed = listOf(target) + (1..30).map { channel("c$it", "Esportes") }
        val similar = similarChannels(target, indexed, null)
        assertEquals(SIMILAR_LIMIT, similar.size)
        assertFalse(similar.any { it.key == "alvo" })
        assertTrue(similarChannels(target, null, null).isEmpty())
        assertTrue(similarChannels(channel("sem", ""), null, null).isEmpty())
    }

    @Test fun sourceSummaryNeverShowsThePipelineId() {
        val variants = listOf(
            ChannelVariant(id = "a", title = "A", url = "https://fixture.invalid/a", source = "br-fonte-tecnica", quality = "FHD", indexHealth = "ok"),
            ChannelVariant(id = "b", title = "B", url = "https://fixture.invalid/b", source = "br-outra", quality = "HD"),
        )
        val rows = variants.map { SourceChoice.rowParts(variants, it) }
        assertEquals("FHD · Estável", sourceSummary(rows[0], reported = false))
        assertEquals("Fonte 1", rows[0].last())
        assertEquals("HD · Denunciada", sourceSummary(rows[1], reported = true))
    }

    @Test fun chosenSourceStartsAndTheOthersKeepTheServerOrder() {
        val item = movie("filme").copy(sources = listOf("a", "b", "c").map { VodSource(id = it, url = "https://fixture.invalid/$it") })
        assertEquals(listOf("c", "a", "b"), item.startingAt("https://fixture.invalid/c").sources.map { it.id })
        assertEquals("https://fixture.invalid/c", item.startingAt("https://fixture.invalid/c").toPlaybackGroup().primary.url)
    }
}
