package com.streamworks.android.ui

import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** ATV-16: "Continue assistindo" mostra um card por canal. Dados sintéticos. */
class ContinueWatchingTest {
    @Test fun recentChannelsAndCinemaKeepTheirOwnOrderAndKeys() {
        val entries = listOf(
            Channel("vod:movie", "Filme", "https://fixture.invalid/movie"),
            Channel("live", "Canal", "https://fixture.invalid/live"),
            Channel("episode", "Episódio", "https://fixture.invalid/episode", group = "Cinema"),
        )
        val history = libraryCards(entries, null, null)
        val cinema = history.recentTitles(true)
        assertEquals(listOf("vod:movie", "episode"), cinema.cards.map(cinema::itemKey))
        assertEquals(listOf("live"), history.recentTitles(false).cards.map { it.primary.id })
        assertTrue(LibraryCards.EMPTY.recentTitles(true).cards.isEmpty())
    }

    private fun variant(id: String, title: String, country: String = "", quality: String = "HD") =
        ChannelVariant(
            id = id, title = title, url = "https://fixture.invalid/$id.m3u8",
            logo = "https://fixture.invalid/$id.png", country = country, quality = quality,
        )

    private fun card(key: String, name: String, vararg variants: ChannelVariant) = ChannelGroup(
        key = key, display_name = name, brand = name, logo = "https://fixture.invalid/$key.png",
        group = "Esportes", quality = variants.first().quality, variant_count = variants.size, primary = variants.first(), variants = variants.toList(),
    )

    private fun snapshot(groupsByCategory: Map<String, List<ChannelGroup>>) =
        CatalogSnapshot(1L, 1, 1, emptyList(), groupsByCategory, emptyMap())

    /** O que o histórico guarda: a fonte que tocou, com o título cru dela. */
    private fun watched(variant: ChannelVariant) = variant.toChannel()

    private val espnBr = variant("espn-br", "ESPN [FHD]", "BR", "FHD")
    private val espnGeral = variant("espn-geral", "ESPN (1080p)", "", "FHD")
    private val espnCo = variant("espn-co", "ESPN CO", "CO", "SD")
    private val espn = card("ESPN", "ESPN", espnBr, espnGeral, espnCo)
    private val canalDois = card("CANALDOIS", "Canal Dois", variant("dois-a", "Canal Dois HD"), variant("dois-b", "Canal Dois SD"))
    private val canalTres = card("CANALTRES", "Canal Três", variant("tres-a", "Canal Três"))
    /** Catálogo de teste que conta as passadas: a costura do código de produção. */
    private class CountingScan(private val categories: List<List<ChannelGroup>>) : CatalogScan {
        var passes = 0

        override fun forEachCard(visit: (ChannelGroup) -> Unit) {
            passes++
            for (groups in categories) for (group in groups) visit(group)
        }
    }

    private fun scanOf(vararg categories: List<ChannelGroup>) = CountingScan(categories.toList())

    private val catalog = scanOf(listOf(espn, canalDois, canalTres))

    @Test
    fun `três edições do mesmo canal viram um card com o nome e o logo do card`() {
        // Regressão (caixa, 2026-12-13): "ESPN [FHD]", "ESPN (1080p)" e
        // "ESPN CO" apareciam como três cards.
        val cards = continueWatchingCards(listOf(watched(espnBr), watched(espnGeral), watched(espnCo)), catalog)
        assertEquals(1, cards.size)
        assertSame(espn, cards.single())
        assertEquals("ESPN", cards.single().display_name)
        assertEquals("https://fixture.invalid/ESPN.png", cards.single().logo)
    }

    @Test
    fun `cards seguem a ordem do mais recente entre canais`() {
        val history = listOf(
            watched(canalDois.variants[0]), watched(espnCo), watched(canalTres.primary),
            watched(espnBr), watched(canalDois.variants[1]),
        )
        assertEquals(listOf("CANALDOIS", "ESPN", "CANALTRES"), continueWatchingCards(history, catalog).map { it.key })
    }

    @Test
    fun `a fonte assistida por último é a primeira tentativa e as outras seguem na ordem do card`() {
        val resumed = continueWatchingCards(listOf(watched(espnCo), watched(espnBr)), catalog).single()
        assertEquals(listOf(espnCo, espnBr, espnGeral), resumed.variants)
        // O que "Assistir agora" abre, pela mesma função do ViewModel.
        assertEquals(espnCo.url, firstSourceToPlay(resumed, emptySet()).url)
        // Denunciada, a assistida por último cede a vez à seguinte do card.
        assertEquals(espnBr.url, firstSourceToPlay(resumed, setOf(espnCo.url)).url)
        // O selo de qualidade é o da fonte que vai tocar, não o melhor do card.
        assertEquals("SD", resumed.quality)
        // Favorito e cabeçalho da ficha continuam os do card.
        assertSame(espn.primary, resumed.primary)
        assertEquals(espn.key, resumed.key)
        assertEquals(SourceChoice.playableCount(espn), SourceChoice.playableCount(resumed))
        // O card do catálogo não é alterado.
        assertNotSame(espn, resumed)
        assertEquals(listOf(espnBr, espnGeral, espnCo), espn.variants)
    }

    @Test
    fun `selo de qualidade segue a fonte da frente mesmo sem reordenar`() {
        // O card anuncia a melhor qualidade (4K), mas a primeira fonte é HD.
        val hd = variant("q-hd", "Canal Q HD", "BR", "HD")
        val uhd = variant("q-4k", "Canal Q 4K", "", "4K")
        val best = card("CANALQ", "Canal Q", hd, uhd).copy(quality = "4K")
        val resumed = withSourceFirst(best, hd.url)
        assertEquals("HD", resumed.quality)
        assertEquals(best.variants, resumed.variants)
        assertEquals("4K", withSourceFirst(best, uhd.url).quality)
    }

    @Test
    fun `fonte que já abre o card com a qualidade do selo não gera cópia`() {
        val same = espn.copy(quality = espnBr.quality)
        assertSame(same, withSourceFirst(same, espnBr.url))
        assertSame(espn, withSourceFirst(espn, "https://fixture.invalid/sumiu.m3u8"))
    }

    @Test
    fun `URL trocada ainda acha o card pelo título, na ordem normal dele`() {
        // Token novo na URL: o título "ESPN [FHD]" ainda dá a chave do card.
        val gone = Channel(id = "antigo", title = "ESPN [FHD]", url = "https://fixture.invalid/token-velho.m3u8", group = "Esportes")
        val cards = continueWatchingCards(listOf(gone), catalog)
        assertSame(espn, cards.single())
        assertEquals(espnBr.url, firstSourceToPlay(cards.single(), emptySet()).url)
    }

    @Test
    fun `edição de fora do catálogo do Brasil fica crua em vez de virar o card brasileiro`() {
        // Escopo Brasil: o card ESPN só tem as fontes do país e as sem país.
        val brasil = card("ESPN", "ESPN", espnBr, espnGeral).copy(countries = listOf("BR", ""))
        val cards = continueWatchingCards(listOf(watched(espnCo), watched(espnBr)), scanOf(listOf(brasil)))
        assertEquals(listOf(espnCo.id, "ESPN"), cards.map { it.key })
        assertEquals("ESPN CO", cards.first().display_name)
        assertEquals(espnCo.url, cards.first().primary.url)
        assertFalse(keyFallbackAllowed(watched(espnCo), brasil))
        // Com a edição no card, o mesmo item cai nele pela chave.
        assertTrue(keyFallbackAllowed(watched(espnCo), espn))
        assertTrue(keyFallbackAllowed(watched(espnGeral), brasil))
    }

    @Test
    fun `filme do Cinema e título de addon não viram o canal de mesmo nome`() {
        val viva = card("VIVA", "Viva", variant("viva-a", "Viva HD", "BR"))
        val film = com.streamworks.android.data.VodTitle(id = "77", title = "Viva", url = "https://fixture.invalid/filme-viva.mp4")
            .toPlaybackGroup().primary.toChannel()
        val addon = Channel(id = "tt0000001#0", title = "Viva", url = "https://fixture.invalid/addon-viva.mp4", group = "Addons")
        assertTrue(isVodEntry(film))
        assertTrue(isVodEntry(addon))
        assertFalse(isVodEntry(watched(viva.primary)))
        val cards = continueWatchingCards(listOf(film, addon, watched(viva.primary)), scanOf(listOf(viva)))
        assertEquals(listOf("vod:77", "tt0000001#0", "VIVA"), cards.map { it.key })
        assertEquals(film.url, cards[0].primary.url)
        assertEquals("Cinema", cards[0].group)
    }

    @Test
    fun `item sem card continua como era, com o título da fonte`() {
        // O canal saiu do catálogo.
        val foreign = Channel(
            id = "fora", title = "Canal Estrangeiro FHD", url = "https://fixture.invalid/fora.m3u8",
            source = "fonte-sintetica", group = "Variedades", quality = "FHD",
        )
        val cards = continueWatchingCards(listOf(foreign, watched(espnBr)), catalog)
        assertEquals(listOf("fora", "ESPN"), cards.map { it.key })
        assertEquals(foreign.asGroup(), cards.first())
        assertEquals("Canal Estrangeiro FHD", cards.first().display_name)
        assertEquals(foreign.url, cards.first().primary.url)
    }

    @Test
    fun `sem catálogo vale a lista crua, uma entrada por item`() {
        // Antes de o catálogo carregar: o comportamento anterior à ATV-16.
        val history = listOf(watched(espnBr), watched(espnCo))
        assertEquals(history.map { it.asGroup() }, continueWatchingCards(history, null))
    }

    @Test
    fun `histórico vazio não mostra fileira nem faz passada pelo catálogo`() {
        assertTrue(continueWatchingCards(emptyList(), catalog).isEmpty())
        assertEquals(0, catalog.passes)
        assertTrue(continueWatchingCards(emptyList(), null).isEmpty())
    }

    @Test
    fun `fonte que mudou de card aparece no card novo`() {
        // O catálogo novo moveu a fonte "ESPN CO" para um card próprio.
        val moved = card("ESPNCOLOMBIA", "ESPN Colômbia", variant("espn-co-hd", "ESPN CO HD", "CO"), espnCo)
        val next = scanOf(listOf(card("ESPN", "ESPN", espnBr, espnGeral), moved))
        val cards = continueWatchingCards(listOf(watched(espnCo), watched(espnBr)), next)
        assertEquals(listOf("ESPNCOLOMBIA", "ESPN"), cards.map { it.key })
        assertEquals(espnCo.url, cards.first().variants.first().url)
        assertEquals("ESPN Colômbia", cards.first().display_name)
    }

    @Test
    fun `card em duas categorias com fontes diferentes retoma a ocorrência que tem a fonte assistida`() {
        // "Em Destaque" traz o card só com a fonte do Brasil; "Esportes", com
        // as três. A assistida (CO) só existe na segunda ocorrência.
        val featured = card("ESPN", "ESPN", espnBr)
        val cards = continueWatchingCards(listOf(watched(espnCo)), scanOf(listOf(featured), listOf(espn, canalDois)))
        val resumed = cards.single()
        assertEquals(espnCo.url, firstSourceToPlay(resumed, emptySet()).url)
        // A ficha lista as fontes dessa ocorrência, não a fonte única da primeira.
        assertEquals(listOf(espnCo, espnBr, espnGeral), SourceChoice.sourceRows(resumed))
        assertEquals(3, SourceChoice.playableCount(resumed))
    }

    @Test
    fun `pela chave vale a ocorrência com mais fontes tocáveis`() {
        val featured = card("ESPN", "ESPN", espnBr)
        val gone = Channel(id = "antigo", title = "ESPN [FHD]", url = "https://fixture.invalid/token-velho.m3u8", group = "Esportes")
        val cards = continueWatchingCards(listOf(gone), scanOf(listOf(featured), listOf(espn)))
        assertSame(espn, cards.single())
    }

    @Test
    fun `URL em dois cards fica com o card da chave do título, senão com o primeiro`() {
        val shared = variant("compartilhada", "Canal Dois HD")
        val wrong = card("OUTROCANAL", "Outro Canal", variant("outro-a", "Outro Canal"), shared)
        val right = card("CANALDOIS", "Canal Dois", shared, variant("dois-z", "Canal Dois SD"))
        val byTitle = continueWatchingCards(listOf(watched(shared)), scanOf(listOf(wrong, right)))
        assertEquals("CANALDOIS", byTitle.single().key)
        // O título não aponta para nenhum dos dois: vale o primeiro card.
        val odd = watched(shared).copy(title = "Nome Sem Card")
        val first = continueWatchingCards(listOf(odd), scanOf(listOf(wrong, right)))
        assertEquals("OUTROCANAL", first.single().key)
        assertEquals(shared.url, first.single().variants.first().url)
    }

    @Test
    fun `chaves da fileira nunca repetem`() {
        // Chave de item da LazyRow repetida derruba a tela.
        val history = listOf(watched(espnBr), watched(espnCo), watched(canalTres.primary), watched(espnGeral))
        val keys = continueWatchingCards(history, catalog).map { it.key }
        assertEquals(keys.distinct(), keys)
        val raw = continueWatchingCards(history + history, null).map { it.key }
        assertEquals(raw.distinct(), raw)
    }

    @Test
    fun `catálogo de 10 mil cards custa uma passada por mudança do histórico`() {
        val cards = (0 until 10_000).map { n ->
            card("CARD$n", "Canal $n", variant("c$n-a", "Canal $n FHD", "BR", "FHD"), variant("c$n-b", "Canal $n SD"))
        }
        val big = scanOf(cards.take(6_000), cards.drop(6_000))
        repeat(5) { round ->
            val picked = cards[round * 1_999]
            val history = listOf(watched(picked.variants[1]), watched(picked.variants[0]), watched(cards[9_999].primary))
            val row = continueWatchingCards(history, big)
            assertEquals(listOf(picked.key, "CARD9999"), row.map { it.key })
            assertEquals(picked.variants[1].url, row.first().variants.first().url)
            assertEquals(round + 1, big.passes)
        }
        // Só referências: card que já está na ordem certa é o do catálogo.
        val untouched = continueWatchingCards(listOf(watched(cards[42].primary)), big).single()
        assertSame(cards[42].variants, untouched.variants)
    }

    @Test
    fun `passada do snapshot visita toda ocorrência de todo card`() {
        val snap = snapshot(mapOf("destaque" to listOf(espn), "esportes" to listOf(espn, canalDois)))
        val seen = ArrayList<String>()
        catalogScan(snap).forEachCard { seen.add(it.key) }
        assertEquals(listOf("ESPN", "ESPN", "CANALDOIS"), seen)
    }

    @Test
    fun `coração do card de recentes vale para qualquer fonte e mantém o formato gravado`() {
        val favorites = listOf(watched(canalTres.primary), watched(espnCo))
        assertTrue(isCardFavorite(espn, favorites))
        assertTrue(isCardFavorite(canalTres, favorites))
        assertFalse(isCardFavorite(canalDois, favorites))
        assertFalse(isCardFavorite(espn, emptyList()))
        // Card retomado (fontes reordenadas) segue a mesma regra.
        assertTrue(isCardFavorite(withSourceFirst(espn, espnGeral.url), favorites))
        // Desmarcar tira a fonte que estava gravada; marcar grava a principal.
        assertEquals(listOf(watched(espnCo)), cardFavoriteToggles(espn, favorites))
        assertEquals(listOf(espn.primary.toChannel()), cardFavoriteToggles(espn, emptyList()))
        assertEquals(listOf(canalDois.primary.toChannel()), cardFavoriteToggles(canalDois, favorites))
    }
}
