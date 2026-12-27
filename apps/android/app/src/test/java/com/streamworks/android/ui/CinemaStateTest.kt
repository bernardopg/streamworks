package com.streamworks.android.ui

import com.streamworks.android.data.*
import kotlinx.serialization.json.Json
import org.junit.Assert.*
import org.junit.Test

class CinemaStateTest {
    private val first = VodTitle("a", "Filme", year = 2020)
    private val second = VodTitle("b", "Outro")
    private val start = RemoteHubState(loading = true)

    @Test fun paginationConsumesRawRowsEvenWhenAnEntirePageRepeats() {
        val page = start.appendTitles(VodPage(total = 5, items = listOf(first, first.copy(id = "a2"))))
        assertEquals(2, page.offset)
        assertEquals(listOf(first), page.items)
        val repeats = page.appendTitles(VodPage(total = 5, items = listOf(first, first)))
        assertEquals(4, repeats.offset)
        val end = repeats.appendTitles(VodPage(total = 5, items = listOf(second)))
        assertEquals(listOf(first, second), end.items)
        assertEquals(5, end.offset)
    }

    @Test fun duplicateKeysCannotCrashLazyGrid() {
        assertEquals(listOf(first), withoutRepeatedTitles(emptyList(), listOf(first, first.copy(title = "Nome corrigido"))))
    }

    @Test fun serverSeasonIsSelectedEvenIfItIsNotTheFirst() {
        val result = Json { ignoreUnknownKeys = true }.decodeFromString<VodEpisodes>(
            """{"season":2,"seasons":[{"season":1},{"season":2}],"items":[{"id":"ep","title":"Piloto"}]}""")
        val shown = start.showEpisodes(result)
        assertEquals(2, shown.season)
        assertEquals("ep", shown.items.single().id)
    }

    @Test fun episodeNameDoesNotLoseWordsContainingTheSeriesName() {
        assertEquals("O mundo de Ana", episodeLabel(VodTitle("ep", "Ana S02E01 - O mundo de Ana", episode = 1), "Ana"))
    }

    @Test fun pagingStopsOnEmptyPageAndSkipsEpisodesAndAddons() {
        val page = start.appendTitles(VodPage(available = true, total = 10, items = listOf(first)))
        assertTrue(page.canLoadMore())
        assertFalse(page.copy(loading = true).canLoadMore())
        assertFalse(page.copy(series = first).canLoadMore())
        assertFalse(page.copy(kind = "addons").canLoadMore())
        val end = page.appendTitles(VodPage(total = 10))
        assertFalse(end.canLoadMore())
        assertNull(end.message)
        assertEquals(listOf(first), end.items)
        assertNotNull(start.appendTitles(VodPage()).message)
    }

    @Test fun legacySeasonAndEmptyRetry() {
        val seasons = listOf(VodSeason(2))
        val empty = VodEpisodes(seasons = seasons)
        assertEquals(3, start.copy(season = 3).showEpisodes(empty).season)
        assertEquals(2, start.showEpisodes(empty).season)
        assertNotNull(start.showEpisodes(empty).message)
        assertNull(start.showEpisodes(VodEpisodes()).season)
        val episode = first.copy(season = 4)
        val shown = start.showEpisodes(empty.copy(items = listOf(episode, episode)))
        assertEquals(4, shown.season)
        assertEquals(listOf(episode), shown.items)
        assertEquals(1, shown.total)
        assertNull(shown.message)
    }

    @Test fun restoresSearchAndPageButNotCancelledWork() {
        val saved = start.copy(query = "Ana", kind = "series", items = listOf(first), offset = 80, total = 150)
        val current = start.copy(series = first, hasAddons = true, notice = "erro", resolving = true)
        assertEquals(saved.copy(loading = false, hasAddons = true), current.returnToPosters(saved))
    }

    @Test fun chosenSectionAsksOnlyForItsRows() {
        val rows = listOf(
            AddonCatalogRow("a", "movie", "1", section = "movie"),
            AddonCatalogRow("a", "anime", "2", section = "anime"),
            AddonCatalogRow("b", "series", "3", section = "anime", search_only = true),
        )
        assertEquals(listOf("1", "2"), rows.shownRows("").map { it.id })
        assertEquals(listOf("2"), rows.shownRows("anime").map { it.id })
        assertEquals(emptyList<AddonCatalogRow>(), rows.shownRows("novela"))
        // A grade pede as fileiras em levas e segue enquanto sobrar alguma.
        val addons = start.copy(kind = "addons", items = listOf(first), series = null, loading = true)
        val part = addons.appendAddonRows(listOf(first, second), rowsRead = 8, more = true)
        assertEquals(listOf(first, second), part.items)
        assertEquals(2, part.total)
        assertEquals(8, part.offset)
        assertTrue(part.canLoadMore())
        assertFalse(part.appendAddonRows(emptyList(), rowsRead = 9, more = false).canLoadMore())
        assertFalse(part.loadingTitles("movies", "", 0).moreAddonRows)
        // As seções descobertas enquanto a série estava aberta não se perdem na volta.
        val sections = listOf(AddonSection("anime", "Animes", 1))
        assertEquals(sections, start.copy(sections = sections).returnToPosters(start).sections)
    }

    @Test fun detailUsesParentOnlyWhenEpisodeHasNoArt() {
        val parent = first.copy(meta = VodMeta(poster_path = "/art.jpg"))
        assertEquals("https://image.tmdb.org/t/p/w342/art.jpg", detailPoster(second, parent))
        assertEquals("https://fixture.invalid/a", detailPoster(second.copy(logo = "https://fixture.invalid/a"), parent))
        assertEquals("http://fixture.invalid/a", detailPoster(second.copy(logo = "http://fixture.invalid/a"), null))
        assertNull(detailPoster(second.copy(logo = "file:///a"), null))
    }

    @Test fun headingAndTabKeepOnlyUsefulContext() {
        val ep = second.copy(title = "Filme S01E02", episode = 2)
        assertEquals("Temporada 1 · Episódio 2", episodeHeading(ep, first))
        assertEquals("Temporada 3 · Episódio 2 · Outro", episodeHeading(ep.copy(title = "Outro", season = 3), null))
        assertEquals("Anatomia", episodeLabel(ep.copy(title = "Anatomia"), "Ana"))
        assertEquals("Episódio 2", episodeLabel(ep.copy(title = "Filme"), "Filme"))
        assertEquals("Episódio ?", episodeLabel(first, "Filme"))
        assertEquals("Filmes", cinemaSubtitle("filmes", 0, ""))
        assertEquals("Séries · 1 título · “abc”", cinemaSubtitle("séries", 1, " abc "))
        assertEquals("Programas · 2 títulos", cinemaSubtitle("programas", 2, ""))
    }

    @Test fun seriesNameInDifferentQuotesIsStillRemovedFromTheEpisode() {
        val ep = VodTitle("ep", "''Burns and Allen'' - Beverly Hills Uplift Society", episode = 1)
        assertEquals("Beverly Hills Uplift Society", episodeLabel(ep, "\"Burns and Allen\""))
        assertEquals("Beverly Hills Uplift Society", episodeLabel(ep.copy(title = "“Burns and Allen” S01E01 - Beverly Hills Uplift Society"), "Burns and Allen"))
        // Formato visto no servidor: a série antes e depois do código.
        val twice = "''Burns and Allen'' S01E01 - ''Burns and Allen'' - Beverly Hills Uplift Society (1951)"
        assertEquals("Beverly Hills Uplift Society (1951)", episodeLabel(ep.copy(title = twice), "''Burns and Allen''"))
        // Sem código no meio, a segunda ocorrência é parte do título.
        assertEquals("Ana e o mar", episodeLabel(ep.copy(title = "Ana - Ana e o mar"), "Ana"))
        // Aspas não fazem "Ana" virar prefixo de "Anatomia".
        assertEquals("\"Anatomia\" de um caso", episodeLabel(ep.copy(title = "\"Anatomia\" de um caso"), "\"Ana\""))
        // Título que é só a série entre aspas vira o rótulo genérico.
        assertEquals("Episódio 1", episodeLabel(ep.copy(title = "''Burns and Allen''"), "\"Burns and Allen\""))
    }

    @Test fun headerCountsWhatIsOnScreenOnceEverythingIsLoaded() {
        val posters = listOf(VodTitle("a", "A"), VodTitle("b", "B"))
        // Busca com 3 linhas no servidor que viraram 2 pôsteres.
        assertEquals(2, RemoteHubState(kind = "series", items = posters, offset = 3, total = 3).shownTotal())
        // Ainda há páginas: vale o total do servidor.
        assertEquals(40, RemoteHubState(kind = "series", items = posters, offset = 3, total = 40).shownTotal())
        // Carregando, lista vazia, episódios e addons não mudam.
        assertEquals(3, RemoteHubState(kind = "series", items = posters, offset = 3, total = 3, loading = true).shownTotal())
        assertEquals(0, RemoteHubState(kind = "series").shownTotal())
        assertEquals(5, RemoteHubState(kind = "addons", items = posters, offset = 5, total = 5).shownTotal())
        assertEquals(2, RemoteHubState(kind = "series", series = posters[0], items = posters, offset = 0, total = 2).shownTotal())
    }

    @Test fun connectionsPanelKeepsOnlyTheServerStateLinkWhenCinemaIsNative() {
        assertEquals(listOf("hub" to "Estado do servidor"), connectionBrowserLinks(nativeCinema = true))
        assertEquals(listOf("hub", "cinema"), connectionBrowserLinks(nativeCinema = false).map { it.first })
    }

    @Test fun sameFilmWithAndWithoutTheYearIsOnePoster() {
        val page = listOf(
            VodTitle("a", "3 Histórias de Amor"),
            VodTitle("b", "3 Histórias De Amor (2021)", year = 2021),
            VodTitle("c", "3 Histórias de Amor [L]"),
            VodTitle("d", "3 Histórias De Amor [L] (2021)", year = 2021),
        )
        // Com e sem o ano é o mesmo filme; a versão "[L]" é outra.
        assertEquals(listOf("a", "c"), withoutRepeatedTitles(emptyList(), page).map { it.id })
        // O ano só no título vale como o ano do campo.
        val titled = listOf(VodTitle("e", "Duna (1984)"), VodTitle("f", "Duna", year = 1984), VodTitle("g", "Duna", year = 2021))
        assertEquals(listOf("e", "g"), withoutRepeatedTitles(emptyList(), titled).map { it.id })
        // Entre páginas vale o mesmo, e o que já está na tela fica.
        val shown = listOf(VodTitle("h", "Duna", year = 2021))
        assertEquals(listOf("i"), withoutRepeatedTitles(shown, listOf(VodTitle("h2", "Duna (2021)"), VodTitle("i", "Duna", year = 1984), VodTitle("j", "Duna"))).map { it.id })
    }

    @Test fun focusedPosterIsBroughtBackIntoTheVisibleArea() {
        // Inteiro na tela: a grade não se mexe.
        assertEquals(null, posterReveal(index = 7, top = 100, height = 300, viewportStart = 0, viewportEnd = 600))
        // Não composto (o foco correu mais que a rolagem) ou cortado em cima: vai para o topo.
        assertEquals(7 to 0, posterReveal(index = 7, top = null, height = 0, viewportStart = 0, viewportEnd = 600))
        assertEquals(7 to 0, posterReveal(index = 7, top = -40, height = 300, viewportStart = 0, viewportEnd = 600))
        // Cortado embaixo: encosta no fim da área visível.
        assertEquals(7 to -300, posterReveal(index = 7, top = 450, height = 300, viewportStart = 0, viewportEnd = 600))
        // Item mais alto que a tela e item que saiu da lista: nada a fazer.
        assertEquals(null, posterReveal(index = 7, top = 100, height = 900, viewportStart = 0, viewportEnd = 600))
        assertEquals(null, posterReveal(index = -1, top = null, height = 0, viewportStart = 0, viewportEnd = 600))
    }

    @Test fun gatewayErrorsSayTheyPass() {
        for (code in listOf(502, 503, 504)) {
            val message = com.streamworks.android.data.remoteHubStatusMessage(code)
            assertEquals("Servidor reiniciando ou fora do ar por um instante (HTTP $code). Tente de novo em alguns segundos.", message)
        }
        assertEquals("Servidor recusou a credencial deste aparelho (HTTP 401)", com.streamworks.android.data.remoteHubStatusMessage(401))
        assertEquals("Rota não disponível neste servidor (HTTP 404)", com.streamworks.android.data.remoteHubStatusMessage(404))
        assertEquals("Servidor respondeu HTTP 500", com.streamworks.android.data.remoteHubStatusMessage(500))
    }
}

