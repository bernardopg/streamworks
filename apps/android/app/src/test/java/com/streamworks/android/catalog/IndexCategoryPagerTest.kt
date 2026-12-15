package com.streamworks.android.catalog

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.withContext
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * CAT-02: a categoria paginada pelo índice. A leitura de páginas é falsa (uma
 * fila de pedidos); escopo próprio e sem despacho, então cada chamada roda até
 * o pedido suspender e uma regressão falha na hora.
 */
class IndexCategoryPagerTest {
    private class Asked(val filters: IndexFilters, val offset: Int, val limit: Int, val expectedRun: String?) {
        val answer = CompletableDeferred<IndexResult<IndexPage>>()
        var cancelled = false
    }

    private val pending = ArrayDeque<Asked>()
    private val requests = mutableListOf<Asked>()
    private val events = mutableListOf<Map<String, String>>()
    private val lost = mutableListOf<IndexError>()
    private val escaped = mutableListOf<Throwable>()
    private val scope = CoroutineScope(
        SupervisorJob() + Dispatchers.Unconfined + CoroutineExceptionHandler { _, error -> escaped += error },
    )
    private var now = 0L

    @After
    fun tearDown() {
        scope.cancel()
        assertEquals("exceção saiu do pager para o escopo", emptyList<Throwable>(), escaped)
    }

    private fun pager(pageSize: Int = 4, prefetch: Int = 2, scope: CoroutineScope = this.scope) = IndexCategoryPager(
        scope = scope,
        pageSize = pageSize,
        prefetchCards = prefetch,
        retryAfterMs = 5_000,
        clockMs = { now },
        log = { events += it },
        onIndexLost = { lost += it },
    ) { filters, offset, limit, run ->
        val asked = Asked(filters, offset, limit, run)
        pending += asked
        requests += asked
        try {
            asked.answer.await()
        } finally {
            if (!asked.answer.isCompleted) asked.cancelled = true
        }
    }

    private fun request(slug: String, run: String = "run-1", country: String = "BR") =
        IndexCategoryPager.Request(slug, categoryFilters(slug, country), run)

    private fun card(key: String): IndexCard {
        val source = ChannelVariant(id = "v-$key", title = "Canal $key", url = "https://stream.example.test/$key.m3u8")
        val group = ChannelGroup(key = key, display_name = "Canal $key", brand = "Exemplo", primary = source, variants = listOf(source))
        return IndexCard(group, listOf(IndexSource(source, "ok", "HLS")), "esportes", false, emptyList(), listOf("HLS"), "ok")
    }

    /** Página de [count] cards a partir de [offset], de uma lista de [total]. */
    private fun page(offset: Int, count: Int, total: Int, run: String = "run-1", prefix: String = "c"): IndexResult<IndexPage> =
        IndexResult.Ok(
            IndexPage(run, total, offset, 4, count, (offset until offset + count).map { card("$prefix$it") }, null),
        )

    private fun answer(result: IndexResult<IndexPage>) {
        pending.removeFirst().answer.complete(result)
    }

    private fun failure(error: IndexError): IndexResult<IndexPage> = IndexResult.Failure(error)

    private fun keys(pager: IndexCategoryPager) = pager.pages.value!!.cards.map { it.key }

    // ---- Abrir ----------------------------------------------------------------

    @Test
    fun openingACategoryAsksTheFirstPageAtOnceWithTheDefaultsAndTheScopeCountry() {
        val pager = pager()
        assertNull(pager.pages.value)
        pager.open(request("esportes"))
        val first = requests.single()
        assertEquals(0, first.offset)
        assertEquals(4, first.limit)
        assertNull(first.expectedRun)
        // Padrões "Funcionando" e "Livre", com o país do recorte em uso.
        assertEquals(
            listOf("category" to "esportes", "country" to "BR", "health" to "working", "adult" to "0"),
            first.filters.toQuery(),
        )
        // Até a página chegar a tela fica com o catálogo do aparelho.
        assertEquals(CategoryPages(slug = "esportes", loading = true, filters = categoryFilters("esportes", "BR")), pager.pages.value)

        answer(page(0, 4, total = 10))
        val shown = pager.pages.value!!
        assertTrue(shown.loaded)
        assertEquals(listOf("c0", "c1", "c2", "c3"), shown.cards.map { it.key })
        assertEquals(10, shown.total)
        assertEquals(4, shown.nextOffset)
        assertFalse(shown.loading)
        assertEquals(1, requests.size)
        // Sem recorte por país o parâmetro não vai.
        assertEquals(listOf("category" to "filmes", "health" to "working", "adult" to "0"), categoryFilters("filmes", "").toQuery())
    }

    @Test
    fun sameRequestAgainDoesNothing() {
        val pager = pager()
        pager.open(request("esportes"))
        pager.open(request("esportes"))
        answer(page(0, 4, total = 10))
        pager.open(request("esportes"))
        assertEquals(1, requests.size)
    }

    // ---- Próxima página ---------------------------------------------------------

    @Test
    fun nextPageIsAskedAheadOfTheEndOneAtATimeUntilTheListEnds() {
        val pager = pager()
        pager.open(request("esportes"))
        answer(page(0, 4, total = 10))

        // Longe do fim: nada.
        pager.onCardShown(0)
        pager.onCardShown(1)
        assertEquals(1, requests.size)
        // A dois cards do fim do que carregou: pede a seguinte, com o run da lista.
        pager.onCardShown(2)
        assertEquals(4, requests.last().offset)
        assertEquals("run-1", requests.last().expectedRun)
        assertTrue(pager.pages.value!!.loading)
        // Uma por vez: mais cartões na tela não pedem de novo.
        pager.onCardShown(3)
        pager.onCardShown(3)
        assertEquals(2, requests.size)

        answer(page(4, 4, total = 10))
        assertEquals((0..7).map { "c$it" }, keys(pager))
        pager.onCardShown(7)
        answer(page(8, 2, total = 10))
        assertEquals(10, pager.pages.value!!.cards.size)
        assertNull(pager.pages.value!!.nextOffset)
        // Fim da lista: nada mais é pedido.
        pager.onCardShown(9)
        assertEquals(3, requests.size)
        assertEquals(listOf(0, 4, 8), requests.map { it.offset })
    }

    @Test
    fun repeatedCardKeyAcrossPagesIsKeptOnce() {
        val pager = pager()
        pager.open(request("esportes"))
        answer(page(0, 4, total = 8))
        pager.onCardShown(3)
        // O servidor repetiu dois cards na página seguinte.
        answer(page(2, 4, total = 8).let { IndexResult.Ok((it as IndexResult.Ok).value.copy(offset = 4)) })
        assertEquals(listOf("c0", "c1", "c2", "c3", "c4", "c5"), keys(pager))
    }

    @Test
    fun stopsAtTheMemoryCapAndSaysSo() {
        val pager = pager(pageSize = 400, prefetch = 10)
        pager.open(request("esportes"))
        answer(page(0, 400, total = 5_000))
        pager.onCardShown(399)
        answer(page(400, 400, total = 5_000))
        val shown = pager.pages.value!!
        assertEquals(IndexCategoryPager.MAX_CARDS, shown.cards.size)
        assertEquals(800, IndexCategoryPager.MAX_CARDS)
        assertTrue(shown.capped)
        // No teto não pede mais páginas.
        pager.onCardShown(799)
        assertEquals(2, requests.size)
        assertEquals(800, pager.cardsInMemory)
        assertEquals("800", events.last()["in_memory"])
    }

    // ---- Trocar e fechar ----------------------------------------------------------

    @Test
    fun leavingTheCategoryCancelsTheRequestAndDropsItsAnswer() {
        val pager = pager()
        pager.open(request("esportes"))
        val inFlight = pending.removeFirst()
        pager.open(null)
        assertTrue(inFlight.cancelled)
        assertNull(pager.pages.value)
        inFlight.answer.complete(page(0, 4, total = 10))
        assertNull(pager.pages.value)
        assertTrue(events.isEmpty())
        pager.onCardShown(3)
        pager.retry()
        assertEquals(1, requests.size)
    }

    @Test
    fun lateAnswerOfTheOldCategoryNeverEntersTheNewOne() {
        // Leitura que ignora o cancelamento e responde depois da troca.
        val waiting = ArrayDeque<CompletableDeferred<IndexResult<IndexPage>>>()
        val pager = IndexCategoryPager(scope, 4, 2, 5_000, { now }, { events += it }, { lost += it }) { _, _, _, _ ->
            val answer = CompletableDeferred<IndexResult<IndexPage>>()
            waiting += answer
            withContext(NonCancellable) { answer.await() }
        }
        pager.open(request("esportes"))
        val old = waiting.removeFirst()
        pager.open(request("noticias"))
        old.complete(page(0, 4, total = 4, prefix = "esporte"))
        assertEquals(CategoryPages(slug = "noticias", loading = true, filters = categoryFilters("noticias", "BR")), pager.pages.value)
        waiting.removeFirst().complete(page(0, 2, total = 2, prefix = "noticia"))
        assertEquals(listOf("noticia0", "noticia1"), keys(pager))
        // Recusa atrasada da categoria antiga não rebaixa o índice.
        pager.open(request("filmes"))
        val stale = waiting.removeFirst()
        pager.open(request("noticias"))
        stale.complete(failure(IndexError.Unauthorized))
        assertTrue(lost.isEmpty())
    }

    @Test
    fun goingBackToThePreviousCategoryUsesWhatWasLoadedAndKeepsOnlyOne() {
        val pager = pager()
        pager.open(request("esportes"))
        answer(page(0, 4, total = 10, prefix = "e"))
        pager.onCardShown(3)
        answer(page(4, 4, total = 10, prefix = "e"))
        val sports = pager.pages.value

        pager.open(request("noticias"))
        answer(page(0, 3, total = 3, prefix = "n"))
        assertEquals(8 + 3, pager.cardsInMemory)
        // Voltar: a lista de antes, sem pedido novo, e a rolagem continua dela.
        pager.open(request("esportes"))
        assertEquals(sports, pager.pages.value)
        assertEquals(3, requests.size)
        pager.onCardShown(7)
        assertEquals(8, requests.last().offset)
        answer(page(8, 2, total = 10, prefix = "e"))

        // Só a anterior fica: a terceira categoria tira a mais antiga.
        pager.open(request("filmes"))
        answer(page(0, 1, total = 1, prefix = "f"))
        assertEquals(10 + 1, pager.cardsInMemory)
        pager.open(request("noticias"))
        assertEquals(0, requests.last().offset)
        assertEquals(CategoryPages(slug = "noticias", loading = true, filters = categoryFilters("noticias", "BR")), pager.pages.value)
        // Fechar a categoria (tela inicial) e reabrir também não pede de novo.
        answer(page(0, 3, total = 3, prefix = "n"))
        val before = requests.size
        pager.open(null)
        pager.open(request("noticias"))
        assertEquals(before, requests.size)
        assertEquals(3, pager.pages.value!!.cards.size)
    }

    @Test
    fun anotherScopeCountryIsAnotherList() {
        val pager = pager()
        pager.open(request("esportes", country = "BR"))
        answer(page(0, 4, total = 4, prefix = "br"))
        pager.open(request("esportes", country = ""))
        // Não reaproveita os cards do outro recorte.
        assertEquals(CategoryPages(slug = "esportes", loading = true, filters = categoryFilters("esportes", "")), pager.pages.value)
        assertEquals(emptySet<String>(), requests.last().filters.countries)
    }

    @Test
    fun newCatalogRunReloadsFromTheFirstPageKeepingTheOldListMeanwhile() {
        val pager = pager()
        pager.open(request("esportes", run = "run-1"))
        answer(page(0, 4, total = 8))
        val old = pager.pages.value!!.cards

        pager.open(request("esportes", run = "run-2"))
        assertEquals(0, requests.last().offset)
        assertNull(requests.last().expectedRun)
        // A lista do run anterior fica na tela até a nova chegar.
        assertSame(old, pager.pages.value!!.cards)
        assertTrue(pager.pages.value!!.loading)
        answer(page(0, 3, total = 3, run = "run-2", prefix = "novo"))
        assertEquals(listOf("novo0", "novo1", "novo2"), keys(pager))
        assertEquals("run-2", pager.pages.value!!.runId)
    }

    // ---- Falhas ------------------------------------------------------------------------

    @Test
    fun runChangedRestartsFromTheFirstPageOnce() {
        val pager = pager()
        pager.open(request("esportes"))
        answer(page(0, 4, total = 10))
        pager.onCardShown(3)
        answer(failure(IndexError.RunChanged("run-2")))
        // Recomeçou sozinho, sem run esperado, com a lista antiga ainda na tela.
        assertEquals(0, requests.last().offset)
        assertNull(requests.last().expectedRun)
        assertEquals(4, pager.pages.value!!.cards.size)
        answer(page(0, 4, total = 6, run = "run-2", prefix = "n"))
        assertEquals(listOf("n0", "n1", "n2", "n3"), keys(pager))
        assertEquals("run-2", pager.pages.value!!.runId)
        assertEquals(listOf("ok", "run_changed", "ok"), events.map { it["outcome"] })

        // Outro run de novo logo depois do recomeço: para, sem laço.
        pager.onCardShown(3)
        answer(failure(IndexError.RunChanged("run-3")))
        answer(failure(IndexError.RunChanged("run-4")))
        assertTrue(pending.isEmpty())
        assertTrue(pager.pages.value!!.failed)
        assertEquals(5, requests.size)
        assertTrue(lost.isEmpty())
    }

    @Test
    fun transientFailureKeepsWhatLoadedAndRetriesAfterAWhileOrOnDemand() {
        val transient = listOf(
            IndexError.Unreachable, IndexError.Timeout, IndexError.Tls, IndexError.Http(503),
            IndexError.InvalidBody, IndexError.TooLarge, IndexError.Unexpected,
        )
        for (error in transient) {
            requests.clear()
            now = 0
            val pager = pager()
            pager.open(request("esportes"))
            answer(page(0, 4, total = 10))
            pager.onCardShown(3)
            answer(failure(error))
            val shown = pager.pages.value!!
            assertEquals("erro $error", 4, shown.cards.size)
            assertTrue(shown.failed)
            assertFalse(shown.loading)
            assertEquals(4, shown.nextOffset)

            // Rolar de novo logo em seguida não martela o servidor.
            pager.onCardShown(3)
            now = 4_999
            pager.onCardShown(3)
            assertEquals(2, requests.size)
            // Passado o intervalo, a rolagem tenta de novo a mesma página.
            now = 5_000
            pager.onCardShown(3)
            assertEquals(4, requests.last().offset)
            answer(failure(error))
            // E a sincronização (ou quem pedir) tenta na hora.
            pager.retry()
            assertEquals(4, requests.size)
            answer(page(4, 4, total = 10))
            assertEquals(8, pager.pages.value!!.cards.size)
            assertFalse(pager.pages.value!!.failed)
            assertTrue(lost.isEmpty())
        }
    }

    @Test
    fun firstPageThatFailsLeavesTheDeviceCatalogOnScreenAndCanBeRetried() {
        val pager = pager()
        pager.open(request("esportes"))
        answer(failure(IndexError.Timeout))
        val shown = pager.pages.value!!
        assertFalse(shown.loaded)
        assertTrue(shown.failed)
        // Sem página nenhuma, a rolagem do catálogo do aparelho não pede nada.
        pager.onCardShown(30)
        assertEquals(1, requests.size)
        pager.retry()
        assertEquals(0, requests.last().offset)
        answer(page(0, 4, total = 4))
        assertTrue(pager.pages.value!!.loaded)
        // Sem falha pendente, `retry` não pede nada.
        pager.retry()
        assertEquals(2, requests.size)
    }

    @Test
    fun refusedCredentialMissingRouteOrOldFormatDropsEverythingAndDemotesTheIndex() {
        val errors = listOf(
            IndexError.Unauthorized,
            IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING),
            IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1"),
        )
        for (error in errors) {
            lost.clear()
            val pager = pager()
            pager.open(request("noticias"))
            answer(page(0, 2, total = 2))
            pager.open(request("esportes"))
            answer(page(0, 4, total = 10))
            pager.onCardShown(3)
            answer(failure(error))
            // A tela volta ao catálogo do aparelho, e nada do índice fica guardado.
            assertNull("erro $error", pager.pages.value)
            assertEquals(0, pager.cardsInMemory)
            assertEquals(listOf(error), lost)
            pager.onCardShown(3)
            pager.retry()
            assertTrue(pending.isEmpty())
        }
    }

    @Test
    fun unexpectedExceptionOfTheReadNeverLeavesThePager() {
        val pager = IndexCategoryPager(scope, 4, 2, 5_000, { now }, { events += it }, { lost += it }) { _, _, _, _ ->
            throw IllegalStateException("sintético")
        }
        pager.open(request("esportes"))
        assertTrue(pager.pages.value!!.failed)
        assertFalse(pager.pages.value!!.loading)
        assertEquals("Unexpected", events.single()["error"])
    }

    @Test
    fun deadScopeDoesNotLeaveLoadingStuck() {
        val own = CoroutineScope(Job() + Dispatchers.Unconfined)
        val pager = pager(scope = own)
        own.cancel()
        pager.open(request("esportes"))
        assertEquals(0, requests.size)
        assertFalse(pager.pages.value!!.loading)
    }

    @Test
    fun changingTheServerDropsEverything() {
        val pager = pager()
        pager.open(request("noticias"))
        answer(page(0, 2, total = 2))
        pager.open(request("esportes"))
        val inFlight = pending.removeFirst()
        pager.onServerChanged()
        assertTrue(inFlight.cancelled)
        assertNull(pager.pages.value)
        assertEquals(0, pager.cardsInMemory)
        // A categoria anterior não volta da memória no servidor novo.
        pager.open(request("noticias"))
        assertEquals(CategoryPages(slug = "noticias", loading = true, filters = categoryFilters("noticias", "BR")), pager.pages.value)
    }

    // ---- Quando usar o índice -------------------------------------------------------------

    @Test
    fun onlyTabsTheIndexAnnouncedOpenByTheIndex() {
        val tabs = listOf(
            Category("destaque", "Em Destaque", 24), Category("esportes", "Esportes", 5), Category("todos", "Todos os Canais", 900),
        )
        val available = IndexCapability.Available("run-1")
        assertTrue(indexCategoryEligible("esportes", available, tabs))
        // Slug que o índice não conhece: o servidor devolveria todos os canais.
        assertFalse(indexCategoryEligible("filmes-series", available, tabs))
        // Vitrine fixa e "Todos os Canais" ficam no catálogo do aparelho.
        assertFalse(indexCategoryEligible("destaque", available, tabs))
        assertFalse(indexCategoryEligible("todos", available, tabs))
        assertFalse(indexCategoryEligible(null, available, tabs))
        assertFalse(indexCategoryEligible("esportes", null, tabs))
        assertFalse(indexCategoryEligible("esportes", IndexCapability.CredentialRefused, tabs))
        assertFalse(indexCategoryEligible("esportes", available, emptyList()))
    }

    // ---- Diagnóstico ------------------------------------------------------------------------

    @Test
    fun eachPageLogsCountsAndOutcomeOnly() {
        val pager = pager()
        pager.open(request("esportes", run = "run-secreto"))
        now = 37
        answer(page(0, 4, total = 10, run = "run-secreto", prefix = "segredo"))
        assertEquals(
            mapOf(
                "category" to "esportes", "offset" to "0", "ms" to "37", "in_memory" to "4",
                "outcome" to "ok", "cards" to "4", "total" to "10",
            ),
            events.single(),
        )
        pager.onCardShown(3)
        answer(failure(IndexError.Http(502)))
        assertEquals("failed", events.last()["outcome"])
        assertEquals("502", events.last()["status"])
        assertEquals("4", events.last()["offset"])
        assertFalse(events.any { fields -> fields.values.any { "secret" in it || "segredo" in it } })
        assertEquals("channel_index_page", IndexCategoryPager.PAGE_EVENT)
    }

    @Test
    fun facetsSurviveFurtherPagesAndChangingQualityRestartsAtZero() {
        val pager = pager()
        val start = request("esportes")
        val facets = mapOf("quality" to listOf(IndexFacetValue("HD", "HD", 2)))
        pager.open(start)
        answer(IndexResult.Ok(IndexPage("run-1", 8, 0, 4, 4, (0..3).map { card("c$it") }, facets)))
        pager.onCardShown(3)
        answer(page(4, 4, 8))
        assertEquals(facets, pager.pages.value!!.facets)
        val hd = start.filters.copy(qualities = setOf("HD"))
        pager.open(start.copy(filters = hd, custom = true))
        assertEquals(0, requests.last().offset)
        assertEquals(hd, requests.last().filters)
        assertTrue(pager.pages.value!!.cards.isEmpty())
        answer(page(0, 2, 2))
        assertEquals(hd, pager.pages.value!!.filters)
        assertTrue(pager.pages.value!!.custom)
    }

    @Test
    fun failedRefreshOfCompleteListRetriesFirstPage() {
        val pager = pager()
        pager.open(request("esportes"))
        answer(page(0, 2, 2))
        pager.open(request("esportes", run = "run-2"))
        answer(failure(IndexError.Timeout))
        pager.retry()
        assertEquals(3, requests.size)
        assertEquals(0, requests.last().offset)
        answer(page(0, 1, 1, run = "run-2", prefix = "novo"))
        assertEquals(listOf("novo0"), keys(pager))
    }
}
