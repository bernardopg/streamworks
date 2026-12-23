package com.streamworks.android.ui

import com.streamworks.android.catalog.CategoryPages
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.ChannelIndexClient
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.LibraryAnswer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * CAT-02: favoritos e "Continue assistindo" a partir dos cards que o índice
 * do servidor devolveu, com o catálogo do aparelho e a cópia guardada para o
 * que ele ainda não respondeu. Dados sintéticos.
 */
class LibraryCardsTest {
    private fun variant(id: String, title: String, country: String = "", quality: String = "HD") =
        ChannelVariant(
            id = id, title = title, url = "https://fixture.invalid/$id.m3u8",
            logo = "https://fixture.invalid/$id.png", country = country, quality = quality,
        )

    private fun card(key: String, name: String, vararg variants: ChannelVariant) = ChannelGroup(
        key = key, display_name = name, brand = name, logo = "https://fixture.invalid/$key.png",
        group = "Esportes", quality = variants.first().quality, variant_count = variants.size,
        primary = variants.first(), variants = variants.toList(),
    )

    private fun saved(variant: ChannelVariant) = variant.toChannel()

    private val espnBr = variant("espn-br", "ESPN [FHD]", "BR", "FHD")
    private val espnGeral = variant("espn-geral", "ESPN (1080p)", "", "FHD")
    private val espnCo = variant("espn-co", "ESPN CO", "CO", "SD")
    private val espn = card("ESPN", "ESPN", espnBr, espnGeral, espnCo)
    private val doisA = variant("dois-a", "Canal Dois HD")
    private val canalDois = card("CANALDOIS", "Canal Dois", doisA, variant("dois-b", "Canal Dois SD"))

    /** Resposta do índice para os itens dados: card por id de fonte e por chave do card. */
    private fun answer(vararg cards: ChannelGroup, asked: Set<String>? = null): LibraryAnswer {
        val byKey = HashMap<String, ChannelGroup>()
        for (card in cards) {
            byKey[card.key] = card
            for (source in card.variants) byKey[source.id] = card
        }
        return LibraryAnswer("run-1", byKey, asked ?: byKey.keys.toSet())
    }

    private fun scanOf(vararg cards: ChannelGroup) = CatalogScan { visit -> cards.forEach(visit) }

    private class CountingScan(private val cards: List<ChannelGroup>) : CatalogScan {
        var passes = 0

        override fun forEachCard(visit: (ChannelGroup) -> Unit) {
            passes++
            cards.forEach(visit)
        }
    }

    // ---- Chaves pedidas ao índice -------------------------------------------

    @Test
    fun lookupKeysAreTheSourceIdAndTheCardKeyOfEachChannel() {
        val film = Channel(id = "vod:1", title = "Viva", url = "https://fixture.invalid/f.mp4", group = "Cinema")
        val addon = Channel(id = "ad-1", title = "Título", url = "https://fixture.invalid/a.mp4", group = "Addons")
        val keys = libraryLookupKeys(listOf(saved(espnBr), saved(espnCo), film, addon, saved(doisA), saved(espnBr)))
        // Filme e título de addon não são canais; chave repetida vai uma vez.
        assertEquals(listOf("espn-br", "ESPN", "espn-co", "ESPN@CO", "dois-a", "CANALDOIS@ZZ", "CANALDOIS"), keys.toList())
        assertEquals("ESPN@CO", ChannelGrouping.cardKey(espnCo.title, ""))
        assertTrue(libraryLookupKeys(emptyList()).isEmpty())
    }

    // ---- Favoritos -----------------------------------------------------------

    @Test
    fun withoutAnswerFavoritesAreTheSavedCopiesExactlyAsBefore() {
        val favorites = listOf(saved(espnBr), saved(espnCo), saved(doisA))
        val rail = libraryCards(favorites, answer = null, catalog = null)
        assertEquals(favorites.map { it.asGroup() }, rail.cards)
        // A chave de cada cartão é a de antes: o id da fonte guardada.
        assertEquals(favorites.map { it.id }, rail.cards.map(rail::itemKey))
        assertEquals(favorites.map { listOf(it) }, rail.cards.map(rail::entriesOf))
    }

    @Test
    fun withTheAnswerSeveralSourcesOfOneChannelBecomeOneCardOfTheServer() {
        // ATV-16: "Favoritos" mostrava um card por fonte ("ESPN [FHD]", "ESPN CO").
        val favorites = listOf(saved(espnCo), saved(doisA), saved(espnBr))
        val rail = libraryCards(favorites, answer(espn, canalDois), catalog = null)

        assertEquals(listOf("ESPN", "CANALDOIS"), rail.cards.map { it.key })
        val first = rail.cards.first()
        // Nome e logo do card do servidor, com a fonte favoritada na frente.
        assertEquals("ESPN", first.display_name)
        assertEquals("https://fixture.invalid/ESPN.png", first.logo)
        assertEquals(listOf("espn-co", "espn-br", "espn-geral"), first.variants.map { it.id })
        assertEquals("SD", first.quality)
        // O card junta os dois favoritos: o coração tira os dois.
        assertEquals(listOf("espn-co", "espn-br"), rail.entriesOf(first).map { it.id })
        assertEquals(listOf("dois-a"), rail.entriesOf(rail.cards[1]).map { it.id })
    }

    @Test
    fun itemKeysStayTheSameWhenTheServerCardReplacesTheSavedCopy() {
        val favorites = listOf(saved(espnCo), saved(doisA), saved(espnBr))
        val before = libraryCards(favorites, null, null)
        val after = libraryCards(favorites, answer(espn, canalDois), null)
        val keysBefore = before.cards.map(before::itemKey)
        val keysAfter = after.cards.map(after::itemKey)
        // O foco do controle remoto segue a chave: o mesmo canal mantém a dele.
        assertEquals(listOf("espn-co", "dois-a", "espn-br"), keysBefore)
        assertEquals(listOf("espn-co", "dois-a"), keysAfter)
        assertTrue(keysBefore.containsAll(keysAfter))
        assertEquals(keysAfter.distinct(), keysAfter)

        // "Continue assistindo" também: catálogo do aparelho antes, índice depois.
        val history = listOf(saved(espnCo), saved(doisA))
        val fromCatalog = libraryCards(history, null, scanOf(espn, canalDois))
        val fromIndex = libraryCards(history, answer(espn, canalDois), scanOf(espn, canalDois))
        assertEquals(fromCatalog.cards.map(fromCatalog::itemKey), fromIndex.cards.map(fromIndex::itemKey))
        assertEquals(listOf("espn-co", "dois-a"), fromIndex.cards.map(fromIndex::itemKey))
    }

    @Test
    fun channelThatLeftTheIndexKeepsItsSavedCopy() {
        val gone = saved(variant("antigo", "Canal Antigo"))
        val favorites = listOf(gone, saved(espnBr))
        // O índice foi perguntado sobre os dois e só achou a ESPN.
        val asked = setOf("antigo", "CANALANTIGO", "espn-br", "ESPN")
        val rail = libraryCards(favorites, answer(espn, asked = asked), null)
        assertEquals(listOf("antigo", "ESPN"), rail.cards.map { it.key })
        assertEquals(gone.asGroup(), rail.cards.first())
        assertEquals("https://fixture.invalid/antigo.m3u8", rail.cards.first().primary.url)
        assertEquals(listOf("antigo", "espn-br"), rail.cards.map(rail::itemKey))
    }

    @Test
    fun savedSourceThatStoppedWorkingStillFindsItsCardById() {
        // O índice acha o card pelo id da fonte, mas só devolve as que
        // funcionam: a guardada não está mais entre elas.
        val working = card("ESPN", "ESPN", espnBr)
        val byId = LibraryAnswer("run-1", mapOf("espn-co" to working), setOf("espn-co", "ESPN"))
        val rail = libraryCards(listOf(saved(espnCo)), byId, null)
        assertEquals("ESPN", rail.cards.single().key)
        assertEquals(listOf("espn-br"), rail.cards.single().variants.map { it.id })
        assertEquals("espn-co", rail.itemKey(rail.cards.single()))
    }

    // ---- Continue assistindo ---------------------------------------------------

    @Test
    fun continueWatchingFollowsTheSameRulesWithTheCardsOfTheIndex() {
        // Um card por canal, com a fonte que tocou primeiro.
        val history = listOf(saved(espnBr), saved(espnGeral), saved(espnCo), saved(doisA))
        val rail = libraryCards(history, answer(espn, canalDois), catalog = null)
        assertEquals(listOf("ESPN", "CANALDOIS"), rail.cards.map { it.key })
        assertEquals("espn-br", rail.cards.first().variants.first().id)
        assertEquals("FHD", rail.cards.first().quality)
        assertEquals(3, rail.entriesOf(rail.cards.first()).size)
        // O mesmo resultado da passada pelo catálogo do aparelho.
        assertEquals(continueWatchingCards(history, scanOf(espn, canalDois)), rail.cards)
    }

    @Test
    fun urlInTwoCardsOfTheIndexPicksTheOneOfTheTitle() {
        // ATV-16: a mesma fonte em dois cards (outra categoria, outras fontes).
        val shared = variant("comum", "ESPN [FHD]", "BR", "FHD")
        val wrong = card("ESPNEXTRA", "ESPN Extra", shared, variant("extra", "ESPN Extra"))
        val right = card("ESPN", "ESPN", shared, espnCo)
        val cards = mapOf("comum" to wrong, "ESPNEXTRA" to wrong, "ESPN" to right)
        val rail = libraryCards(listOf(saved(shared)), LibraryAnswer("run-1", cards, cards.keys), null)
        assertEquals("ESPN", rail.cards.single().key)
        assertEquals(listOf("comum", "espn-co"), rail.cards.single().variants.map { it.id })
    }

    @Test
    fun foreignEditionDoesNotBecomeTheLocalCardByName() {
        // O card do índice só tem a edição brasileira; "ESPN CO" saiu do ar.
        val brasil = card("ESPN", "ESPN", espnBr)
        val cards = mapOf("ESPN" to brasil, "espn-br" to brasil)
        val asked = setOf("espn-co", "ESPN", "espn-br")
        val rail = libraryCards(listOf(saved(espnCo), saved(espnBr)), LibraryAnswer("run-1", cards, asked), null)
        // A colombiana fica com a cópia guardada, como antes do índice.
        assertEquals(listOf("espn-co", "ESPN"), rail.cards.map { it.key })
        assertEquals("ESPN CO", rail.cards.first().display_name)
    }

    @Test
    fun filmsAndAddonTitlesNeverBecomeAChannelCard() {
        val viva = card("VIVA", "Viva", variant("viva", "Viva"))
        val film = Channel(id = "vod:9", title = "Viva", url = "https://fixture.invalid/filme.mp4", group = "Cinema")
        val rail = libraryCards(listOf(film, saved(viva.primary)), answer(viva), scanOf(viva))
        assertEquals(listOf("vod:9", "VIVA"), rail.cards.map { it.key })
        assertEquals(film.asGroup(), rail.cards.first())
    }

    @Test
    fun itemNotAnsweredYetUsesTheDeviceCatalogMeanwhile() {
        // Canal que acabou de tocar: o índice ainda não respondeu sobre ele.
        val history = listOf(saved(doisA), saved(espnBr))
        val partial = answer(espn)
        val catalog = CountingScan(listOf(espn, canalDois))
        val rail = libraryCards(history, partial, catalog)
        // Nada de card cru piscando: o catálogo do aparelho resolve o novo.
        assertEquals(listOf("CANALDOIS", "ESPN"), rail.cards.map { it.key })
        assertEquals(1, catalog.passes)

        // Com tudo respondido pelo índice, o catálogo nem é percorrido.
        val full = libraryCards(history, answer(espn, canalDois), catalog)
        assertEquals(listOf("CANALDOIS", "ESPN"), full.cards.map { it.key })
        assertEquals(1, catalog.passes)
        // Sem resposta, é a passada de sempre.
        assertEquals(rail.cards, libraryCards(history, null, catalog).cards)
        assertEquals(2, catalog.passes)
    }

    @Test
    fun cardsOfTheIndexAreUsedAsTheyAreWithoutCopies() {
        val rail = libraryCards(listOf(saved(espnBr)), answer(espn), null)
        // A fonte já está na frente e com a qualidade do selo: nenhum objeto novo.
        assertSame(espn, rail.cards.single())
        assertTrue(libraryCards(emptyList(), answer(espn), scanOf(espn)).cards.isEmpty())
        assertFalse(LibraryCards.EMPTY.cards.isNotEmpty())
    }

    @Test
    fun lookupScanVisitsEachCardOnce() {
        val visited = ArrayList<String>()
        lookupScan(answer(espn, canalDois)).forEachCard { visited += it.key }
        assertEquals(listOf("CANALDOIS", "ESPN"), visited.sorted())
    }

    private fun keys(rail: LibraryCards) = rail.cards.map(rail::itemKey)

    private fun assertUniqueKeys(rail: LibraryCards) {
        val k = keys(rail)
        assertEquals("itemKey repetida derruba a LazyRow: $k", k.distinct(), k)
    }

    // ---- Dois itens do histórico no MESMO card do índice -------------------

    @Test
    fun twoHistoryItemsOfTheSameIndexCardGiveOneItemKey() {
        // Um pela URL, um pelo id (fonte fora do card), um pela chave do título.
        val working = card("ESPN", "ESPN", espnBr)
        val renamed = Channel(id = "espn-velho", title = "ESPN HD", url = "https://fixture.invalid/velho.m3u8")
        val cards = mapOf("espn-br" to working, "espn-geral" to working, "ESPN" to working)
        val asked = setOf("espn-br", "espn-geral", "espn-velho", "ESPN")
        val history = listOf(saved(espnGeral), saved(espnBr), renamed)
        val rail = libraryCards(history, LibraryAnswer("run-1", cards, asked), null)
        assertEquals(listOf("ESPN"), rail.cards.map { it.key })
        assertEquals(listOf("espn-geral"), keys(rail))
        assertEquals(listOf("espn-geral", "espn-br", "espn-velho"), rail.entriesOf(rail.cards.single()).map { it.id })
        assertUniqueKeys(rail)
    }

    @Test
    fun indexCardAndDeviceCatalogCardOfTheSameChannelAreOneItem() {
        // Um item já respondido pelo índice, outro ainda não: o do catálogo é outro objeto, com a mesma chave.
        val history = listOf(saved(espnCo), saved(espnBr))
        val partial = answer(card("ESPN", "ESPN", espnBr), asked = setOf("espn-br", "ESPN"))
        val rail = libraryCards(history, partial, scanOf(espn, canalDois))
        assertEquals(listOf("ESPN"), rail.cards.map { it.key })
        assertUniqueKeys(rail)
        assertEquals(listOf("espn-co", "espn-br"), rail.entriesOf(rail.cards.single()).map { it.id })
    }

    // ---- O mesmo canal no histórico e nos favoritos ------------------------

    @Test
    fun sameChannelInHistoryAndFavoritesIsAskedOnceAndEachRailHasItsOwnKey() {
        val history = listOf(saved(espnCo), saved(doisA))
        val favorites = listOf(saved(espnBr), saved(espnCo))
        val lookup = libraryLookupKeys(history + favorites)
        assertEquals(listOf("espn-co", "ESPN@CO", "ESPN", "dois-a", "CANALDOIS@ZZ", "CANALDOIS", "espn-br"), lookup.toList())
        val full = answer(espn, canalDois)
        val recents = libraryCards(history, full, null)
        val favs = libraryCards(favorites, full, null)
        assertEquals(listOf("espn-co", "dois-a"), keys(recents))
        assertEquals(listOf("espn-br"), keys(favs))
        // Cada fileira põe na frente a fonte do item mais recente dela.
        assertEquals("espn-co", recents.cards.first().variants.first().id)
        assertEquals("espn-br", favs.cards.single().variants.first().id)
        // O coração do card em "Favoritos" só tira os dois favoritos da ESPN.
        assertEquals(listOf("espn-br", "espn-co"), favs.entriesOf(favs.cards.single()).map { it.id })
    }

    // ---- Favorito cuja fonte não está mais no card -------------------------

    @Test
    fun favoriteWhoseSourceLeftTheCardJoinsTheOneStillThere() {
        val working = card("ESPN", "ESPN", espnBr, espnGeral)
        val cards = mapOf("espn-co" to working, "espn-geral" to working, "ESPN" to working)
        val favorites = listOf(saved(espnCo), saved(espnGeral), saved(doisA))
        val asked = setOf("espn-co", "espn-geral", "ESPN", "dois-a", "CANALDOIS")
        val rail = libraryCards(favorites, LibraryAnswer("run-1", cards, asked), null)
        assertEquals(listOf("ESPN", "dois-a"), rail.cards.map { it.key })
        // A fonte do primeiro favorito saiu: o card vem como o servidor mandou.
        assertSame(working, rail.cards.first())
        assertEquals(listOf("espn-co", "espn-geral"), rail.entriesOf(rail.cards.first()).map { it.id })
        assertEquals(listOf("espn-co", "dois-a"), keys(rail))
        // O coração do card não leva o favorito do outro canal.
        assertEquals(listOf("dois-a"), rail.entriesOf(rail.cards[1]).map { it.id })
    }

    // ---- Favorito de canal que saiu do índice ------------------------------

    @Test
    fun favoriteOfChannelGoneFromTheIndexStaysAsSavedCopyEvenWithDeviceCatalog() {
        val gone = saved(doisA)
        val asked = setOf("dois-a", "CANALDOIS", "espn-br", "ESPN")
        val ans = answer(espn, asked = asked)
        val favs = libraryCards(listOf(gone, saved(espnBr)), ans, null)
        assertEquals(gone.asGroup(), favs.cards.first())
        assertEquals(listOf("dois-a", "espn-br"), keys(favs))
        // Registro: no histórico, o índice manda; o card do catálogo do aparelho não é usado.
        val recents = libraryCards(listOf(gone, saved(espnBr)), ans, scanOf(espn, canalDois))
        assertEquals(listOf("dois-a", "ESPN"), recents.cards.map { it.key })
        assertUniqueKeys(recents)
    }

    // ---- Listas vazias ------------------------------------------------------

    @Test
    fun emptyListsGiveNoCardsNoKeysAndNoScan() {
        var passes = 0
        val scan = CatalogScan { passes++ }
        assertSame(LibraryCards.EMPTY, libraryCards(emptyList(), answer(espn), scan))
        assertSame(LibraryCards.EMPTY, libraryCards(emptyList(), null, null))
        assertEquals(0, passes)
        assertTrue(libraryLookupKeys(emptyList()).isEmpty())
        // Card de fora da fileira: a chave cai na do card.
        assertEquals("ESPN", LibraryCards.EMPTY.itemKey(espn))
        assertTrue(LibraryCards.EMPTY.entriesOf(espn).isEmpty())
    }

    // ---- 200 favoritos ------------------------------------------------------

    @Test
    fun twoHundredFavoritesKeysBatchesAndTime() {
        val variants = (1..200).map { variant("f%03d".format(it), "Canal Sintético %03d HD".format(it)) }
        val favorites = variants.map(::saved)
        val lookup = libraryLookupKeys(favorites)
        val batches = (lookup.size + ChannelIndexClient.LOOKUP_BATCH_SIZE - 1) / ChannelIndexClient.LOOKUP_BATCH_SIZE
        val cards = variants.map { card(ChannelGrouping.cardKey(it.title, ""), it.title, it) }
        val ans = answer(*cards.toTypedArray())
        val rail = libraryCards(favorites, ans, null)
        assertEquals(600, lookup.size)
        assertEquals(6, batches)
        assertEquals(200, rail.cards.size)
        assertEquals(favorites.map { it.id }, keys(rail))
        assertUniqueKeys(rail)
    }

    // ---- Id que não é o md5 da URL -----------------------------------------

    @Test
    fun entryWhoseIdEqualsACardKeyDoesNotBorrowThatCard() {
        // Id livre (fonte do Hub, playlist própria) que coincide com a chave de outro card.
        val odd = Channel(id = "ESPN", title = "Canal Qualquer", url = "https://fixture.invalid/qualquer.m3u8")
        val favorites = listOf(odd, saved(espnBr))
        val asked = setOf("ESPN", "CANALQUALQUER", "espn-br")
        val rail = libraryCards(favorites, answer(espn, asked = asked), null)
        assertUniqueKeys(rail)
        // Esperado: "Canal Qualquer" não é a ESPN; fica com a cópia guardada.
        assertEquals(2, rail.cards.size)
        assertEquals("Canal Qualquer", rail.cards.first().display_name)
    }

    @Test
    fun repeatedIdsInTheListNeverRepeatAnItemKey() {
        // UserPrefs tira ids repetidos; se um passar (arquivo antigo), a fileira não pode cair.
        val a = saved(espnBr)
        val b = Channel(id = "espn-br", title = "Outro Canal", url = "https://fixture.invalid/outro.m3u8")
        val viaCatalog = libraryCards(listOf(a, b), null, scanOf(espn))
        assertUniqueKeys(viaCatalog)
        val viaIndex = libraryCards(listOf(a, b), answer(espn), null)
        assertUniqueKeys(viaIndex)
    }

    // ---- Títulos com acento, colchete de qualidade e prefixo de país --------

    @Test
    fun accentsQualityBracketsAndCountryPrefixResolveToTheSameCard() {
        val titles = listOf("BR: Notícias São João [FHD]", "Notícias São João (720p)", "[BR] Notícias São João HD", "NOTICIAS SAO JOAO")
        val entries = titles.mapIndexed { i, t -> Channel(id = "n$i", title = t, url = "https://fixture.invalid/n$i.m3u8", group = "Notícias") }
        val cardKeys = entries.map { ChannelGrouping.cardKey(it.title, it.group) }
        assertEquals(1, cardKeys.distinct().size)
        val key = cardKeys.first()
        assertTrue(key.isNotBlank() && ',' !in key)
        val lookup = libraryLookupKeys(entries)
        assertEquals(listOf("n0", key, "n1", "n2", "n3"), lookup.toList())
        // O índice só achou o card pela chave do título (URLs trocadas).
        val server = card(key, "Notícias São João", variant("novo", "Notícias São João", "BR", "FHD"))
        val rail = libraryCards(entries, LibraryAnswer("run-1", mapOf(key to server), lookup), null)
        assertEquals(listOf(key), rail.cards.map { it.key })
        assertEquals(listOf("n0"), keys(rail))
        assertEquals(4, rail.entriesOf(rail.cards.single()).size)
    }

    // ---- Ordem das fileiras -------------------------------------------------

    @Test
    fun orderOfTheListIsKeptAcrossIndexCatalogAndSavedCopies() {
        val film = Channel(id = "vod:7", title = "Filme Sintético", url = "https://fixture.invalid/f.mp4", group = "Cinema")
        val gone = saved(variant("antigo", "Canal Antigo"))
        val tres = variant("tres", "Canal Três HD")
        val canalTres = card("CANALTRES", "Canal Três", tres)
        // Do mais recente ao mais antigo.
        val history = listOf(saved(doisA), film, saved(espnCo), gone, saved(tres), saved(espnBr))
        // Índice respondeu sobre tudo menos o Canal Três (acabou de tocar): esse vem do catálogo.
        val asked = setOf("dois-a", "CANALDOIS", "espn-co", "ESPN", "antigo", "CANALANTIGO", "espn-br")
        val rail = libraryCards(history, answer(espn, canalDois, asked = asked), scanOf(canalTres, espn))
        assertEquals(listOf("CANALDOIS", "vod:7", "ESPN", "antigo", "CANALTRES"), rail.cards.map { it.key })
        assertEquals(listOf("dois-a", "vod:7", "espn-co", "antigo", "tres"), keys(rail))
        assertUniqueKeys(rail)
        // Favoritos: a ordem do usuário, sem catálogo.
        val favorites = listOf(gone, saved(espnBr), saved(doisA), saved(espnCo))
        val favs = libraryCards(favorites, answer(espn, canalDois, asked = asked), null)
        assertEquals(listOf("antigo", "ESPN", "CANALDOIS"), favs.cards.map { it.key })
        assertEquals(listOf("antigo", "espn-br", "dois-a"), keys(favs))
    }

    // ---- Chave estável quando o card chega --------------------------------

    @Test
    fun itemKeyIsStableFromSavedCopyToCatalogToIndex() {
        val history = listOf(saved(espnCo), saved(doisA), saved(espnBr))
        val raw = libraryCards(history, null, null)
        val catalog = libraryCards(history, null, scanOf(espn, canalDois))
        val index = libraryCards(history, answer(espn, canalDois), scanOf(espn, canalDois))
        assertEquals(listOf("espn-co", "dois-a", "espn-br"), keys(raw))
        assertEquals(listOf("espn-co", "dois-a"), keys(catalog))
        assertEquals(keys(catalog), keys(index))
    }

    // ---- Coração em "Continue assistindo" com card do índice ---------------

    @Test
    fun heartOfTheIndexCardKnowsTheFavoriteWhoseSourceLeftTheCard() {
        // Favorito guardado pela fonte colombiana; o índice só devolve as fontes funcionando.
        val working = card("ESPN", "ESPN", espnBr)
        val ans = LibraryAnswer("run-1", mapOf("espn-co" to working, "ESPN" to working), setOf("espn-co", "ESPN"))
        val favorites = listOf(saved(espnCo))
        val recents = libraryCards(listOf(saved(espnCo)), ans, null)
        val favs = libraryCards(favorites, ans, null)
        // "Favoritos" mostra o canal...
        assertEquals(listOf("ESPN"), favs.cards.map { it.key })
        val toggles = cardFavoriteToggles(recents.cards.single(), favorites, favs).map { it.id }
        // ...então o coração do mesmo card em "Continue assistindo" está cheio e tira o favorito.
        assertTrue(isCardFavorite(recents.cards.single(), favorites, favs))
        assertEquals(listOf("espn-co"), toggles)
    }

    // ---- Coração: estado e efeito do toque --------------------------------------

    @Test
    fun heartOfAFavoriteWhoseSourceStoppedIsFullAndTheTapRemovesItWithoutAddingAnything() {
        // O índice só devolve as fontes funcionando: a favoritada não está no card.
        val working = card("ESPN", "ESPN", espnBr)
        val ans = LibraryAnswer("run-1", mapOf("espn-co" to working, "ESPN" to working), setOf("espn-co", "ESPN"))
        val favorites = listOf(saved(espnCo), saved(doisA))
        val favs = libraryCards(favorites, ans, null, keepSavedSource = true)
        val shown = favs.cards.first()
        assertEquals("ESPN", shown.key)
        assertFalse(shown.variants.any { it.id == "espn-co" })

        // Na ficha aberta pelo cartão de "Favoritos".
        assertTrue(isCardFavorite(shown, favorites, favs))
        assertEquals(listOf(saved(espnCo)), cardFavoriteToggles(shown, favorites, favs))
        // E pelo mesmo canal vindo de outro lugar (outra fileira, a grade): outro objeto, mesma chave.
        val elsewhere = card("ESPN", "ESPN", espnBr, espnGeral)
        assertTrue(isCardFavorite(elsewhere, favorites, favs))
        assertEquals(listOf("espn-co"), cardFavoriteToggles(elsewhere, favorites, favs).map { it.id })
        // Nada é adicionado: o toque só leva favoritos que existem.
        assertTrue(cardFavoriteToggles(elsewhere, favorites, favs).all { it in favorites })

        // Sem a fileira de favoritos (a regra antiga) o coração aparecia vazio e o toque gravava a principal.
        assertFalse(isCardFavorite(shown, favorites))
        assertEquals(listOf("espn-br"), cardFavoriteToggles(shown, favorites).map { it.id })
    }

    @Test
    fun heartUnitesFavoritesByIdAndFavoritesResolvedToTheSameCard() {
        // Um favorito está nas fontes do card; o outro só resolve para ele.
        val working = card("ESPN", "ESPN", espnBr)
        val cards = mapOf("espn-co" to working, "espn-br" to working, "ESPN" to working)
        val favorites = listOf(saved(espnCo), saved(doisA), saved(espnBr))
        val favs = libraryCards(favorites, LibraryAnswer("run-1", cards, cards.keys + "dois-a" + "CANALDOIS"), null)
        // Na ordem dos favoritos, sem o do outro canal.
        assertEquals(listOf("espn-co", "espn-br"), cardFavorites(working, favorites, favs).map { it.id })
        assertEquals(listOf("espn-co", "espn-br"), cardFavoriteToggles(working, favorites, favs).map { it.id })
        // A fileira pode estar um instante atrás dos favoritos: o que já saiu não volta no toque.
        val after = listOf(saved(espnBr))
        assertEquals(listOf("espn-br"), cardFavoriteToggles(working, after, favs).map { it.id })
        assertEquals(listOf("espn-br"), cardFavoriteToggles(working, emptyList(), favs).map { it.id })
        assertFalse(isCardFavorite(working, emptyList(), favs))
    }

    @Test
    fun heartOfAFavoriteFoundOnlyByTitleIsFullAndRemovesIt() {
        val old = Channel(id = "velho", title = "ESPN HD", url = "https://fixture.invalid/velho.m3u8", quality = "HD")
        val working = card("ESPN", "ESPN", espnBr)
        val ans = LibraryAnswer("run-1", mapOf("ESPN" to working), setOf("velho", "ESPN"))
        val favorites = listOf(old)
        val favs = libraryCards(favorites, ans, null, keepSavedSource = true)
        // O card do servidor como aparece em "Continue assistindo" e na grade.
        assertTrue(isCardFavorite(working, favorites, favs))
        assertEquals(listOf(old), cardFavoriteToggles(working, favorites, favs))
        assertEquals(listOf(old), cardFavoriteToggles(favs.cards.single(), favorites, favs))
    }

    @Test
    fun cardWithoutFavoriteHasAnEmptyHeartAndTheTapAddsThePrimary() {
        val favorites = listOf(saved(espnCo))
        val favs = libraryCards(favorites, answer(espn, canalDois), null)
        assertFalse(isCardFavorite(canalDois, favorites, favs))
        assertEquals(listOf(canalDois.primary.toChannel()), cardFavoriteToggles(canalDois, favorites, favs))
        assertEquals(listOf(espn.primary.toChannel()), cardFavoriteToggles(espn, emptyList(), LibraryCards.EMPTY))
    }

    @Test
    fun withoutIndexTheHeartIsExactlyTheOldRule() {
        val odd = Channel(id = "ESPN", title = "Canal Qualquer", url = "https://fixture.invalid/qualquer.m3u8")
        val favorites = listOf(saved(espnCo), odd)
        val favs = libraryCards(favorites, null, null)
        for (shown in listOf(espn, canalDois, card("ESPN", "ESPN", espnBr), saved(espnCo).asGroup(), odd.asGroup())) {
            assertEquals(shown.key, isCardFavorite(shown, favorites), isCardFavorite(shown, favorites, favs))
            assertEquals(shown.key, cardFavoriteToggles(shown, favorites), cardFavoriteToggles(shown, favorites, favs))
        }
        // Fonte guardada com id igual à chave de um canal não enche o coração desse canal.
        assertFalse(isCardFavorite(card("ESPN", "ESPN", espnBr), listOf(odd), libraryCards(listOf(odd), null, null)))
        // A cópia guardada do próprio favorito: cheio, e o toque o remove.
        assertEquals(listOf(odd), cardFavoriteToggles(odd.asGroup(), favorites, favs))
    }

    // ---- Fonte guardada que o índice não conhece ---------------------------------

    @Test
    fun favoriteFoundOnlyByTitleKeepsItsSavedSourceAfterTheServerOnes() {
        val old = Channel(id = "velho", title = "ESPN HD", url = "https://fixture.invalid/velho.m3u8", quality = "SD", country = "BR")
        val other = Channel(id = "velho-2", title = "ESPN (720p)", url = "https://fixture.invalid/velho-2.m3u8", quality = "FHD", country = "BR")
        val working = card("ESPN", "ESPN", espnBr, espnGeral).copy(country = "BR", countries = listOf("BR", ""), qualities = listOf("FHD"))
        val ans = LibraryAnswer("run-1", mapOf("ESPN" to working), setOf("velho", "velho-2", "ESPN"))
        val shown = libraryCards(listOf(old, other), ans, null, keepSavedSource = true).cards.single()
        // As fontes funcionando do servidor vêm antes; as guardadas ficam no fim, tocáveis.
        assertEquals(listOf("espn-br", "espn-geral", "velho", "velho-2"), shown.variants.map { it.id })
        // "Assistir" abre a do servidor: a guardada é quase sempre fonte aposentada.
        assertEquals("espn-br", shown.primary.id)
        assertEquals(espnBr.url, firstSourceToPlay(shown, emptySet()).url)
        assertEquals(4, shown.variant_count)
        assertEquals(4, SourceChoice.playableCount(shown))
        assertEquals("ESPN", shown.display_name)
        assertEquals("FHD", shown.quality)
        assertEquals(listOf("FHD", "SD"), shown.qualities)
        // A guardada é da edição do card: nenhuma edição nova aparece na ficha.
        assertEquals(listOf("BR", "BR"), shown.variants.takeLast(2).map { it.country })
        assertEquals(listOf("BR", ""), shown.countries)
        assertEquals(SourceChoice.editions(working), SourceChoice.editions(shown))

        // URL que já está no card não entra de novo.
        val moved = Channel(id = "id-antigo", title = "ESPN HD", url = espnGeral.url)
        val same = libraryCards(listOf(moved), LibraryAnswer("run-1", mapOf("ESPN" to working), setOf("id-antigo", "ESPN")), null, true)
        assertEquals(listOf("espn-geral", "espn-br"), same.cards.single().variants.map { it.id })
        // Fonte que o servidor conhece e parou (achada pelo id) não volta para o card.
        val stopped = LibraryAnswer("run-1", mapOf("espn-co" to working), setOf("espn-co", "ESPN"))
        assertSame(working, libraryCards(listOf(saved(espnCo)), stopped, null, true).cards.single())
        // Só nos favoritos: "Continue assistindo" segue a regra de antes.
        assertSame(working, libraryCards(listOf(old), ans, null).cards.single())
    }

    @Test
    fun savedCopyWhoseIdEqualsAFavoritedChannelKeyDoesNotTakeItsHeart() {
        // Com resposta do índice: a ESPN é favorita e está resolvida na fileira.
        val favorites = listOf(saved(espnCo))
        val favs = libraryCards(favorites, answer(espn), null, keepSavedSource = true)
        assertEquals(listOf("ESPN"), favs.cards.map { it.key })
        // Item do histórico com id igual à chave "ESPN", sem card: aparece como cópia guardada.
        val odd = Channel(id = "ESPN", title = "Canal Qualquer", url = "https://fixture.invalid/qualquer.m3u8")
        val copy = libraryCards(listOf(odd), answer(espn, asked = setOf("ESPN", "CANALQUALQUER")), null).cards.single()
        assertEquals("Canal Qualquer", copy.display_name)
        assertFalse(isCardFavorite(copy, favorites, favs))
        // O toque grava esse canal; não tira o favorito da ESPN.
        assertEquals(listOf(odd.asGroup().primary.toChannel()), cardFavoriteToggles(copy, favorites, favs))
        // O card da ESPN de verdade continua com o coração cheio.
        assertTrue(isCardFavorite(card("ESPN", "ESPN", espnBr), favorites, favs))
    }

    @Test
    fun openSheetKeepsItsHeartWhenTheIndexCardsGoAway() {
        // A ficha abriu num card do índice cujo favorito não está nas fontes dele.
        val working = card("ESPN", "ESPN", espnBr)
        val ans = LibraryAnswer("run-1", mapOf("espn-co" to working, "ESPN" to working), setOf("espn-co", "ESPN"))
        val favorites = listOf(saved(espnCo))
        val known = cardFavorites(working, favorites, libraryCards(favorites, ans, null)).mapTo(HashSet()) { it.id }
        assertEquals(setOf("espn-co"), known)
        // O índice caiu com a ficha aberta: a fileira volta às cópias guardadas.
        val fallen = libraryCards(favorites, null, null)
        assertFalse(isCardFavorite(working, favorites, fallen))
        assertTrue(isCardFavorite(working, favorites, fallen, known))
        assertEquals(listOf(saved(espnCo)), cardFavoriteToggles(working, favorites, fallen, known))
        // Depois de tirar, o coração esvazia e o toque seguinte grava a principal.
        assertFalse(isCardFavorite(working, emptyList(), fallen, known))
        assertEquals(listOf("espn-br"), cardFavoriteToggles(working, emptyList(), fallen, known).map { it.id })
    }

    // ---- Igualdade ---------------------------------------------------------------

    @Test
    fun sameCardsMakeEqualRailsSoTheRowIsNotRebuilt() {
        val favorites = listOf(saved(espnCo), saved(doisA))
        val one = libraryCards(favorites, answer(espn, canalDois), null)
        // Resposta nova do servidor com os mesmos cards, em objetos novos.
        val two = libraryCards(favorites, answer(espn.copy(), canalDois.copy()), null)
        assertEquals(one, two)
        assertEquals(one.hashCode(), two.hashCode())
        assertFalse(one == libraryCards(favorites, answer(espn.copy(display_name = "ESPN Brasil"), canalDois), null))
        assertFalse(one == libraryCards(favorites.reversed(), answer(espn, canalDois), null))
        assertEquals(LibraryCards.EMPTY, libraryCards(emptyList(), null, null))
    }

    // ---- Tela de categoria (CAT-02, páginas do índice) ------------------------

    @Test
    fun categoryWithoutPagingIsTheDeviceCategoryWithItsSections() {
        val device = listOf(espn, canalDois)
        assertEquals(CategoryView(device, paged = false), categoryView("esportes", device, null))
        // Páginas de outra categoria não valem para esta.
        val other = CategoryPages(slug = "noticias", cards = listOf(canalDois), loaded = true)
        assertEquals(CategoryView(device, paged = false), categoryView("esportes", device, other))
    }

    @Test
    fun pagedCategoryShowsTheDeviceCardsUntilTheFirstPageArrives() {
        val device = listOf(espn, canalDois)
        val waiting = categoryView("esportes", device, CategoryPages(slug = "esportes", loading = true))
        // Grade única desde o começo, sem marcador de carregamento na primeira página.
        assertEquals(CategoryView(device, paged = true), waiting)
        // A primeira página falhou: a tela continua com o catálogo do aparelho.
        assertEquals(
            CategoryView(device, paged = true),
            categoryView("esportes", device, CategoryPages(slug = "esportes", failed = true)),
        )

        val fromServer = card("ESPN", "ESPN", espnBr)
        val pages = CategoryPages("esportes", listOf(fromServer, canalDois), loaded = true, total = 9, nextOffset = 2)
        val shown = categoryView("esportes", device, pages)
        assertEquals(listOf(fromServer, canalDois), shown.cards)
        // A chave do cartão é a do card nas duas listas: o mesmo canal mantém a dele.
        assertEquals(device.map { it.key }, shown.cards.map { it.key })
        assertFalse(shown.loadingMore)
        assertEquals(null, shown.notice)
    }

    @Test
    fun pagedCategoryMarksLoadingMoreFailureAndTheMemoryCap() {
        val cards = listOf(espn, canalDois)
        val loading = CategoryPages("esportes", cards, loaded = true, total = 9, nextOffset = 2, loading = true)
        assertTrue(categoryView("esportes", emptyList(), loading).loadingMore)
        // Recarregando a mesma lista (run novo) sem próxima página: sem marcador.
        assertFalse(categoryView("esportes", emptyList(), loading.copy(nextOffset = null)).loadingMore)

        val failed = categoryView("esportes", emptyList(), loading.copy(loading = false, failed = true))
        assertEquals("Não foi possível carregar mais canais. O app tenta de novo ao rolar a lista.", failed.notice)
        assertEquals(cards, failed.cards)

        val many = (1..800).map { canalDois.copy(key = "K$it") }
        val capped = categoryView("esportes", emptyList(), CategoryPages("esportes", many, true, total = 2_500, nextOffset = 800))
        assertEquals("Mostrando 800 de 2500 canais. Use a busca para achar os outros.", capped.notice)
        assertEquals(800, capped.cards.size)
    }

    @Test
    fun cardOfAPageThatIsNotInTheDeviceCatalogHasNoZapNeighboursAndDoesNotBreak() {
        val onlyOnServer = card("SOSERVIDOR", "Só no Servidor", variant("so-1", "Só no Servidor"))
        val device = mapOf("esportes" to listOf(espn, canalDois), "todos" to listOf(espn, canalDois))
        assertTrue(zapCandidates(device, onlyOnServer).isEmpty())
        assertEquals(-1, zapIndex(zapCandidates(device, onlyOnServer), onlyOnServer))
        // Canal que também está no catálogo do aparelho continua com os vizinhos de lá.
        assertEquals(listOf("ESPN", "CANALDOIS"), zapCandidates(device, card("ESPN", "ESPN", espnBr)).map { it.key })
    }

    // ---- Um card por país -----------------------------------------------------

    private val us = variant("espn-us", "ESPN HD", "US", "FHD")
    private val brCard = card("ESPN", "ESPN", espnBr).copy(country = "BR")
    private val usCard = card("ESPN@US", "ESPN", us).copy(country = "US")

    @Test
    fun brazilianAndAmericanFavoritesStayApart() {
        val favorites = listOf(saved(us), saved(espnBr))
        // O país guardado vai no pedido com o sufixo que o servidor usa.
        assertEquals(listOf("espn-us", "ESPN@US", "ESPN", "espn-br"), libraryLookupKeys(favorites).toList())
        for (rail in listOf(libraryCards(favorites, answer(brCard, usCard), null), libraryCards(favorites, null, scanOf(brCard, usCard)))) {
            assertEquals(listOf("ESPN@US", "ESPN"), rail.cards.map { it.key })
            assertEquals(listOf(saved(us)), cardFavoriteToggles(usCard, favorites, rail))
            assertEquals(listOf(saved(espnBr)), cardFavoriteToggles(brCard, favorites, rail))
        }
        assertFalse(isCardFavorite(brCard, listOf(saved(us)), libraryCards(listOf(saved(us)), answer(brCard, usCard), null)))
    }

    @Test
    fun americanFavoriteNeverBecomesTheBrazilianCard() {
        val moved = saved(us).copy(id = "velho", url = "https://fixture.invalid/velho.m3u8")
        val found = libraryCards(listOf(moved), LibraryAnswer("run-1", mapOf("ESPN@US" to usCard), setOf("velho", "ESPN@US")), null)
        assertEquals("ESPN@US", found.cards.single().key)
        val gone = LibraryAnswer("run-1", mapOf("ESPN" to brCard), setOf("velho", "ESPN@US", "ESPN"))
        val rail = libraryCards(listOf(moved), gone, null)
        assertEquals(moved.asGroup(), rail.cards.single())
        assertEquals("US", rail.cards.single().country)
    }

    @Test
    fun favoriteSavedWithoutCountryStillFindsItsCard() {
        val legacy = saved(us).copy(country = null)
        assertEquals("ESPN@US", libraryCards(listOf(legacy), answer(brCard, usCard), null).cards.single().key)
        val moved = legacy.copy(id = "velho", url = "https://fixture.invalid/velho.m3u8")
        val rail = libraryCards(listOf(moved), LibraryAnswer("run-1", mapOf("ESPN" to brCard), setOf("velho", "ESPN")), null)
        assertEquals("ESPN", rail.cards.single().key)
    }

    @Test
    fun favoriteWithoutKnownCountryNeverJoinsTheBrazilianCard() {
        val unknown = variant("espn-sem", "ESPN HD")
        val zzCard = card("ESPN@ZZ", "ESPN", unknown).copy(countries = listOf(""))
        val moved = saved(unknown).copy(id = "velho", url = "https://fixture.invalid/velho.m3u8")
        val keys = libraryLookupKeys(listOf(moved))
        assertEquals(listOf("velho", "ESPN@ZZ", "ESPN"), keys.toList())
        fun rail(vararg cards: ChannelGroup) = listOf(
            libraryCards(listOf(moved), LibraryAnswer("run-1", cards.associateBy { it.key }, keys), null, keepSavedSource = true),
            libraryCards(listOf(moved), null, scanOf(*cards)),
        )
        for (cards in rail(brCard, zzCard)) assertEquals("ESPN@ZZ", cards.cards.single().key)
        // Só o brasileiro no ar: fica a cópia guardada, e o coração dele, vazio.
        for (cards in rail(brCard)) {
            assertEquals(moved.asGroup(), cards.cards.single())
            assertFalse(isCardFavorite(brCard, listOf(moved), cards))
        }
        // Sem homônimo brasileiro o servidor usa a chave sem sufixo.
        val released = zzCard.copy(key = "ESPN")
        for (cards in rail(released)) assertEquals("ESPN", cards.cards.single().key)
        assertEquals(listOf("espn-sem", "velho"), rail(released).first().cards.single().variants.map { it.id })
    }

    @Test
    fun savedCountryMarkerSurvivesStorageAndReplay() {
        val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
        for (country in listOf(null, "", "US")) {
            val entry = saved(us).copy(country = country)
            assertEquals(entry, json.decodeFromString<Channel>(json.encodeToString(entry)))
            // Tocar a cópia guardada a regrava: o item antigo não vira "sem país".
            assertEquals(entry, entry.asGroup().primary.toChannel())
        }
    }

    @Test
    fun oldFavoriteDoesNotPutItsSourceInTheBrazilianQueue() {
        val old = Channel(id = "velho", title = "ESPN HD", url = "https://fixture.invalid/velho.m3u8")
        val answer = LibraryAnswer("run-1", mapOf("ESPN" to brCard), setOf("velho", "ESPN"))
        val rail = libraryCards(listOf(old), answer, null, keepSavedSource = true)
        assertSame(brCard, rail.cards.single())
        assertEquals(listOf(old), rail.entriesOf(brCard))
    }
}
