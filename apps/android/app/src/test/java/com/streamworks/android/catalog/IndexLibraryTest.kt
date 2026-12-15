package com.streamworks.android.catalog

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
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
 * CAT-02: quando o app pede ao índice os cards de favoritos e do histórico, o
 * que guarda e o que cada falha faz. A busca é falsa (uma fila de pedidos).
 *
 * Escopo próprio e sem despacho: cada chamada roda até a busca suspender. O
 * intervalo entre pedidos é zero, menos nos testes do intervalo, que usam um
 * valor que nunca vence e conferem que o pedido não saiu.
 */
class IndexLibraryTest {
    private class Asked(val keys: List<String>, val expectedRun: String?) {
        val answer = CompletableDeferred<IndexResult<IndexLookup>>()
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
        assertEquals("exceção saiu do IndexLibrary para o escopo", emptyList<Throwable>(), escaped)
    }

    private fun library(debounceMs: Long = 0) = IndexLibrary(
        scope = scope,
        debounceMs = debounceMs,
        clockMs = { now },
        log = { events += it },
        onIndexLost = { lost += it },
    ) { keys, run ->
        val asked = Asked(keys, run)
        pending += asked
        requests += asked
        asked.answer.await()
    }

    private fun variant(id: String) =
        ChannelVariant(id = id, title = "Canal $id", url = "https://stream.example.test/$id.m3u8")

    private fun card(key: String, vararg ids: String): IndexCard {
        val variants = ids.map(::variant)
        val group = ChannelGroup(
            key = key, display_name = "Canal $key", brand = "Exemplo", variant_count = variants.size,
            primary = variants.first(), variants = variants,
        )
        return IndexCard(group, variants.map { IndexSource(it, "ok", "HLS") }, "esportes", false, emptyList(), listOf("HLS"), "ok")
    }

    private fun found(run: String, vararg cards: Pair<String, IndexCard>): IndexResult<IndexLookup> =
        IndexResult.Ok(IndexLookup(run, mapOf(*cards)))

    private fun answer(result: IndexResult<IndexLookup>) {
        pending.removeFirst().answer.complete(result)
    }

    private fun failure(error: IndexError): IndexResult<IndexLookup> = IndexResult.Failure(error)

    // ---- Quando pede --------------------------------------------------------

    @Test
    fun withoutIndexNothingIsAskedAndThereIsNoAnswer() {
        val library = library()
        library.update(setOf("a", "A"), indexAvailable = false, catalogRun = "run-1")
        library.retry()
        assertTrue(requests.isEmpty())
        assertNull(library.answer.value)
        // Sem chave nenhuma também não há pedido.
        library.update(emptySet(), indexAvailable = true, catalogRun = "run-1")
        assertTrue(requests.isEmpty())
        assertNull(library.answer.value)
    }

    @Test
    fun firstRequestAsksEveryKeyAtOnceAndKeepsOneObjectPerCard() {
        val library = library(debounceMs = 60_000)
        library.update(setOf("a1", "A", "b1", "sumiu"), true, "run-1")
        // O primeiro pedido não espera o intervalo.
        assertEquals(listOf("a1", "A", "b1", "sumiu"), requests.single().keys)
        assertNull(requests.single().expectedRun)
        assertNull(library.answer.value)

        answer(found("run-1", "a1" to card("A", "a1"), "A" to card("A", "a1"), "b1" to card("B", "b1")))
        val got = library.answer.value!!
        assertEquals("run-1", got.runId)
        assertEquals(setOf("a1", "A", "b1"), got.cards.keys)
        // A chave do card e o id da fonte apontam para o mesmo objeto.
        assertSame(got.cards["a1"], got.cards["A"])
        // Pedida e não achada: fica como perguntada, para não pedir de novo.
        assertEquals(setOf("a1", "A", "b1", "sumiu"), got.asked)

        library.update(setOf("a1", "A", "b1", "sumiu"), true, "run-1")
        library.retry()
        assertEquals(1, requests.size)
    }

    @Test
    fun newKeysAreAskedAloneWithTheRunOfTheAnswer() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        val first = library.answer.value!!.cards.getValue("a1")

        library.update(setOf("a1", "b1", "B"), true, "run-1")
        assertEquals(listOf("b1", "B"), requests.last().keys)
        assertEquals("run-1", requests.last().expectedRun)
        answer(found("run-1", "b1" to card("B", "b1")))
        val got = library.answer.value!!
        assertEquals(setOf("a1", "b1"), got.cards.keys)
        assertEquals(setOf("a1", "b1", "B"), got.asked)
        // O card que já estava guardado continua o mesmo objeto.
        assertSame(first, got.cards["a1"])
        assertEquals(2, requests.size)
    }

    @Test
    fun channelsWatchedInARowWaitForTheDebounceInsteadOfAskingEachTime() {
        val library = library(debounceMs = 60_000)
        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))

        // Três canais em sequência: nenhum pedido sai antes do intervalo.
        library.update(setOf("a1", "b1"), true, "run-1")
        library.update(setOf("a1", "b1", "c1"), true, "run-1")
        library.update(setOf("a1", "b1", "c1", "d1"), true, "run-1")
        assertEquals(1, requests.size)
        // A resposta anterior continua na tela enquanto isso.
        assertEquals(setOf("a1"), library.answer.value!!.cards.keys)
    }

    @Test
    fun afterTheDebounceOneRequestCarriesAllTheNewKeys() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        library.update(setOf("a1", "b1", "c1"), true, "run-1")
        assertEquals(listOf("b1", "c1"), requests.last().keys)

        // Chave nova durante o pedido: o pedido em curso dá lugar a um com tudo o que falta.
        library.update(setOf("a1", "b1", "c1", "d1"), true, "run-1")
        assertEquals(listOf("b1", "c1", "d1"), requests.last().keys)
        assertEquals(3, requests.size)
        pending.last().answer.complete(found("run-1", "d1" to card("D", "d1")))
        assertEquals(setOf("a1", "d1"), library.answer.value!!.cards.keys)
        assertEquals(setOf("a1", "b1", "c1", "d1"), library.answer.value!!.asked)
    }

    @Test
    fun favoritingAndUnfavoritingInARowCancelsTheScheduledRequest() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        events.clear()

        // Com intervalo: a chave nova fica agendada e some antes de o pedido sair.
        val slow = library(debounceMs = 60_000)
        slow.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        val before = requests.size
        events.clear()
        slow.update(setOf("a1", "b1"), true, "run-1")
        slow.update(setOf("a1"), true, "run-1")
        slow.retry()
        assertEquals(before, requests.size)
        assertTrue(events.isEmpty())
        assertEquals(setOf("a1"), slow.answer.value!!.asked)

        // Já na rede: a chave deixa de ser pedida, e a resposta dela não gera evento.
        library.update(setOf("a1", "b1"), true, "run-1")
        val inFlight = pending.removeFirst()
        library.update(setOf("a1"), true, "run-1")
        inFlight.answer.complete(found("run-1", "b1" to card("B", "b1")))
        assertTrue(events.isEmpty())
        assertEquals(setOf("a1"), library.answer.value!!.cards.keys)
        // Nenhum evento com zero chaves em caso nenhum.
        assertFalse(events.any { it["asked"] == "0" })
    }

    @Test
    fun sameKeysDuringARequestDoNotRestartIt() {
        val library = library()
        library.update(setOf("a1", "b1"), true, "run-1")
        library.update(setOf("a1", "b1"), true, "run-1")
        library.update(setOf("a1"), true, "run-1")
        library.retry()
        assertEquals(1, requests.size)
        answer(found("run-1", "a1" to card("A", "a1"), "b1" to card("B", "b1")))
        // O que deixou de ser pedido durante a busca não fica guardado.
        assertEquals(setOf("a1"), library.answer.value!!.cards.keys)
        assertEquals(setOf("a1"), library.answer.value!!.asked)
    }

    @Test
    fun keysNoLongerWantedLeaveTheMemory() {
        val library = library()
        library.update(setOf("a1", "b1", "sumiu"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1"), "b1" to card("B", "b1")))
        library.update(setOf("b1"), true, "run-1")
        assertEquals(setOf("b1"), library.answer.value!!.cards.keys)
        assertEquals(setOf("b1"), library.answer.value!!.asked)
        assertEquals(1, requests.size)
    }

    @Test
    fun newCatalogRunKeepsTheOldAnswerOnScreenUntilTheNewOneArrives() {
        val library = library(debounceMs = 60_000)
        library.update(setOf("a1", "A"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1"), "A" to card("A", "a1")))
        val old = library.answer.value

        library.update(setOf("a1", "A"), true, "run-2")
        // Tudo é pedido de novo, na hora e sem run esperado...
        assertEquals(listOf("a1", "A"), requests.last().keys)
        assertNull(requests.last().expectedRun)
        // ...e os cards do run anterior ficam até a resposta: nada se desfaz na tela.
        assertSame(old, library.answer.value)

        answer(found("run-2", "a1" to card("A", "a1", "a2")))
        val fresh = library.answer.value!!
        assertEquals("run-2", fresh.runId)
        assertEquals(2, fresh.cards.getValue("a1").variants.size)
        // A resposta nova substitui a antiga: o que ela não achou sai.
        assertEquals(setOf("a1"), fresh.cards.keys)
        assertEquals(setOf("a1", "A"), fresh.asked)
        assertEquals(2, requests.size)
    }

    @Test
    fun newCatalogRunThatFailsKeepsTheOldAnswerOrDropsItWhenTheIndexIsGone() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        library.update(setOf("a1"), true, "run-2")
        answer(failure(IndexError.Timeout))
        // Passageira: a antiga continua, e a próxima sincronização pede tudo de novo.
        assertEquals("run-1", library.answer.value!!.runId)
        library.retry()
        assertEquals(listOf("a1"), requests.last().keys)
        assertNull(requests.last().expectedRun)
        // Falha que rebaixa o índice: aí sim descarta.
        answer(failure(IndexError.Unauthorized))
        assertNull(library.answer.value)
        assertEquals(listOf<IndexError>(IndexError.Unauthorized), lost)
    }

    @Test
    fun newKeyDuringTheFirstRequestRestartsItWithEverythingMissing() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        val first = pending.removeFirst()
        library.update(setOf("a1", "b1"), true, "run-1")
        assertEquals(listOf("a1", "b1"), requests.last().keys)
        assertEquals(2, requests.size)
        // A resposta do pedido trocado não entra.
        first.answer.complete(found("run-1", "a1" to card("A", "a1")))
        assertNull(library.answer.value)
        assertTrue(events.isEmpty())
        answer(found("run-1", "a1" to card("A", "a1"), "b1" to card("B", "b1")))
        assertEquals(setOf("a1", "b1"), library.answer.value!!.cards.keys)
        assertTrue(pending.isEmpty())
        assertEquals(2, requests.size)

        // Com intervalo, a chave nova durante o primeiro pedido espera a rajada passar.
        val slow = library(debounceMs = 60_000)
        slow.update(setOf("c1"), true, "run-1")
        slow.update(setOf("c1", "d1"), true, "run-1")
        assertEquals(3, requests.size)
    }

    @Test
    fun anotherScopeCountryAsksEverythingAgainKeepingTheOldAnswerMeanwhile() {
        val library = library(debounceMs = 60_000)
        library.update(setOf("a1"), true, "run-1", country = "BR")
        answer(found("run-1", "a1" to card("A", "a1")))
        val old = library.answer.value
        // O mesmo recorte de novo não pede nada.
        library.update(setOf("a1"), true, "run-1", country = "BR")
        assertEquals(1, requests.size)

        // "Todos os países": as fontes de cada card mudam, como num run novo.
        library.update(setOf("a1"), true, "run-1", country = "")
        assertEquals(listOf("a1"), requests.last().keys)
        assertNull(requests.last().expectedRun)
        assertSame(old, library.answer.value)
        answer(found("run-1", "a1" to card("A", "a1", "a2")))
        assertEquals(2, library.answer.value!!.cards.getValue("a1").variants.size)
        assertEquals(2, requests.size)
    }

    // ---- Falhas --------------------------------------------------------------

    @Test
    fun runChangedAsksEverythingAgainOnce() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        library.update(setOf("a1", "b1"), true, "run-1")
        assertEquals("run-1", requests.last().expectedRun)

        answer(failure(IndexError.RunChanged("run-2")))
        // Pediu tudo, sem run esperado; a resposta antiga fica até a nova chegar.
        assertEquals(listOf("a1", "b1"), requests.last().keys)
        assertNull(requests.last().expectedRun)
        assertEquals("run-1", library.answer.value!!.runId)
        answer(found("run-2", "a1" to card("A", "a1"), "b1" to card("B", "b1")))
        assertEquals("run-2", library.answer.value!!.runId)
        assertEquals(setOf("a1", "b1"), library.answer.value!!.cards.keys)
        assertEquals("true", events.last()["run_changed"])
        assertTrue(lost.isEmpty())

        // Outro run de novo na segunda tentativa: desiste até a próxima mudança.
        library.update(setOf("a1", "b1", "c1"), true, "run-1")
        answer(failure(IndexError.RunChanged("run-3")))
        answer(failure(IndexError.RunChanged("run-4")))
        assertTrue(pending.isEmpty())
        assertEquals(5, requests.size)
        // E quando volta a pedir, pede tudo.
        library.retry()
        assertEquals(listOf("a1", "b1", "c1"), requests.last().keys)
        assertNull(requests.last().expectedRun)
    }

    @Test
    fun transientFailureKeepsWhatWasThereAndRetriesOnlyWhenAsked() {
        val transient = listOf(
            IndexError.Unreachable, IndexError.Timeout, IndexError.Tls, IndexError.Http(503),
            IndexError.InvalidBody, IndexError.TooLarge, IndexError.Unexpected,
        )
        for (error in transient) {
            requests.clear()
            val library = library()
            library.update(setOf("a1"), true, "run-1")
            answer(found("run-1", "a1" to card("A", "a1")))
            library.update(setOf("a1", "b1"), true, "run-1")
            answer(failure(error))
            // O card que já havia continua; a chave nova segue sem resposta.
            assertEquals("erro $error", setOf("a1"), library.answer.value!!.asked)
            assertTrue(pending.isEmpty())
            assertEquals(2, requests.size)
            assertTrue(lost.isEmpty())

            // Nada dispara sozinho; a sincronização seguinte pede de novo.
            library.retry()
            assertEquals(listOf("b1"), requests.last().keys)
            answer(found("run-1", "b1" to card("B", "b1")))
            assertEquals(setOf("a1", "b1"), library.answer.value!!.cards.keys)
        }
    }

    @Test
    fun refusedCredentialOrOldFormatDropsTheAnswerAndDemotesTheIndex() {
        val errors = listOf(IndexError.Unauthorized, IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1"))
        for (error in errors) {
            lost.clear()
            val library = library()
            library.update(setOf("a1"), true, "run-1")
            answer(found("run-1", "a1" to card("A", "a1")))
            library.update(setOf("a1", "b1"), true, "run-1")
            answer(failure(error))
            assertNull("erro $error", library.answer.value)
            assertEquals(listOf(error), lost)
            // O estado do índice caiu: quem liga as duas classes avisa aqui.
            library.update(emptySet(), indexAvailable = false, catalogRun = "run-1")
            library.retry()
            assertTrue(pending.isEmpty())
        }
    }

    @Test
    fun routeMissingTurnsOffOnlyTheLookupUntilTheServerChanges() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(failure(IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING)))
        assertNull(library.answer.value)
        // O índice não é rebaixado: só esta rota não existe no gateway.
        assertTrue(lost.isEmpty())
        assertEquals("route_missing", events.single()["outcome"])

        // Sem laço: nem mudança de chaves, nem de run, nem a sincronização pedem de novo.
        library.update(setOf("a1", "b1"), true, "run-1")
        library.update(setOf("a1", "b1"), true, "run-2")
        library.retry()
        assertEquals(1, requests.size)

        library.onServerChanged()
        library.update(setOf("a1"), true, "run-2")
        assertEquals(2, requests.size)
        answer(found("run-2", "a1" to card("A", "a1")))
        assertEquals(setOf("a1"), library.answer.value!!.cards.keys)
    }

    @Test
    fun verifyingTheIndexAgainAsksTheLookupRouteAgain() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        answer(failure(IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING)))
        library.retry()
        assertEquals(1, requests.size)
        // O gateway foi atualizado e a pessoa apertou "Verificar o índice de canais".
        library.recheckRoute()
        assertEquals(listOf("a1"), requests.last().keys)
        answer(found("run-1", "a1" to card("A", "a1")))
        assertEquals(setOf("a1"), library.answer.value!!.cards.keys)
        // Sem índice disponível o botão não dispara a busca.
        val off = library()
        off.recheckRoute()
        assertEquals(2, requests.size)
    }

    @Test
    fun unexpectedExceptionOfTheLookupNeverLeavesTheLibrary() {
        var calls = 0
        val library = IndexLibrary(scope, 0, { now }, { events += it }, { lost += it }) { _, _ ->
            calls += 1
            throw IllegalStateException("sintético")
        }
        library.update(setOf("a1"), true, "run-1")
        assertEquals(1, calls)
        assertNull(library.answer.value)
        assertEquals("Unexpected", events.single()["error"])
        assertTrue(lost.isEmpty())
    }

    // ---- Troca de servidor e índice que cai ----------------------------------

    @Test
    fun losingTheIndexOrChangingTheServerCancelsTheRequestAndDropsItsAnswer() {
        val library = library()
        library.update(setOf("a1"), true, "run-1")
        val inFlight = pending.removeFirst()
        library.update(setOf("a1"), indexAvailable = false, catalogRun = "run-1")
        inFlight.answer.complete(found("run-1", "a1" to card("A", "a1")))
        assertNull(library.answer.value)
        assertTrue(events.isEmpty())

        library.update(setOf("a1"), true, "run-1")
        answer(found("run-1", "a1" to card("A", "a1")))
        library.onServerChanged()
        assertNull(library.answer.value)
        // Até a sonda do servidor novo achar o índice, nada é pedido.
        val before = requests.size
        library.retry()
        library.recheckRoute()
        assertEquals(before, requests.size)
        // Depois, o servidor novo é perguntado do zero.
        library.update(setOf("a1"), true, "run-1")
        assertEquals(listOf("a1"), requests.last().keys)
        assertNull(requests.last().expectedRun)
    }

    @Test
    fun lateAnswerOfTheOldServerIsIgnoredEvenIfTheLookupDoesNotCancel() {
        val waiting = ArrayDeque<CompletableDeferred<IndexResult<IndexLookup>>>()
        val library = IndexLibrary(scope, 0, { now }, { events += it }, { lost += it }) { _, _ ->
            val answer = CompletableDeferred<IndexResult<IndexLookup>>()
            waiting += answer
            withContext(NonCancellable) { answer.await() }
        }
        library.update(setOf("a1"), true, "run-1")
        val old = waiting.removeFirst()
        library.onServerChanged()
        library.update(setOf("a1"), true, "run-1")
        // O servidor anterior responde depois da troca: a recusa dele não rebaixa o novo.
        old.complete(failure(IndexError.Unauthorized))
        assertTrue("recusa do servidor antigo rebaixou o índice do novo", lost.isEmpty())
        assertEquals(1, waiting.size)
        waiting.removeFirst().complete(found("run-9", "a1" to card("A", "a1")))
        assertEquals("run-9", library.answer.value?.runId)

        // E card do servidor antigo não entra na memória do novo.
        library.onServerChanged()
        library.update(setOf("a1"), true, "run-1")
        val stale = waiting.removeFirst()
        library.onServerChanged()
        stale.complete(found("run-velho", "a1" to card("A", "a1")))
        assertNull(library.answer.value)
    }

    // ---- Diagnóstico ----------------------------------------------------------

    @Test
    fun eachRequestLogsCountsAndOutcomeOnly() {
        val library = library()
        library.update(setOf("a1", "CANAL SECRETO"), true, "run-secreto")
        now = 42
        answer(found("run-secreto", "a1" to card("CANAL SECRETO", "a1")))
        assertEquals(
            mapOf("asked" to "2", "batches" to "1", "ms" to "42", "outcome" to "ok", "found" to "1"),
            events.single(),
        )
        library.update(setOf("a1", "CANAL SECRETO", "b1"), true, "run-secreto")
        answer(failure(IndexError.Http(502)))
        assertEquals("failed", events.last()["outcome"])
        assertEquals("502", events.last()["status"])
        assertFalse(events.any { fields -> fields.values.any { "secret" in it.lowercase() || it == "a1" } })
        assertEquals("channel_index_lookup", IndexLibrary.LOOKUP_EVENT)

        val fields = IndexLibrary.Companion::lookupFields
        assertEquals("3", fields(failure(IndexError.Timeout), 250, 0, false, 5)["batches"])
        assertEquals("0", fields(failure(IndexError.Timeout), 0, 0, false, -3)["batches"])
        assertEquals("0", fields(failure(IndexError.Timeout), 0, 0, false, -3)["ms"])
        assertEquals("credential_refused", fields(failure(IndexError.Unauthorized), 1, 0, false, 1)["outcome"])
        assertEquals(
            "index_lost",
            fields(failure(IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-secreto")), 1, 0, false, 1)["outcome"],
        )
    }
}
