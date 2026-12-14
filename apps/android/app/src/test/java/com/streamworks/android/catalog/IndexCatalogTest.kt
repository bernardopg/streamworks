package com.streamworks.android.catalog

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * CAT-02: quando o app pergunta ao servidor se ele tem o índice de canais, e
 * o que guarda da resposta. A sonda é falsa (uma fila de respostas), menos no
 * último teste, que usa o cliente de verdade contra um servidor local.
 *
 * O escopo é próprio e sem despacho (`Unconfined`): cada chamada roda até a
 * sonda suspender, então nada depende de ceder a vez. Uma regressão faz a
 * asserção falhar na hora, em vez de o teste ficar esperando.
 */
class IndexCatalogTest {
    private var connected = true

    /** Sondas que chegaram à rede falsa e ainda não foram respondidas. */
    private val pending = ArrayDeque<CompletableDeferred<IndexResult<IndexCategories>>>()
    private var probes = 0
    private var cancelled = 0
    private val events = mutableListOf<Map<String, String>>()
    private val escaped = mutableListOf<Throwable>()
    private val scope = CoroutineScope(
        SupervisorJob() + Dispatchers.Unconfined + CoroutineExceptionHandler { _, error -> escaped += error },
    )

    private val tabs = listOf(Category("esportes", "Esportes", 5), Category("todos", "Todos os Canais", 9))
    private val found: IndexResult<IndexCategories> = IndexResult.Ok(IndexCategories("run-1", tabs))
    private val routeMissing = IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING)
    private val oldFormat = IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1")

    @After
    fun tearDown() {
        scope.cancel()
        assertEquals("exceção saiu do IndexCatalog para o escopo", emptyList<Throwable>(), escaped)
    }

    private fun catalog(scope: CoroutineScope = this.scope) = IndexCatalog(scope, { connected }, { events += it }) {
        probes += 1
        val answer = CompletableDeferred<IndexResult<IndexCategories>>()
        pending += answer
        try {
            answer.await()
        } finally {
            // Cancelada antes da resposta: é assim que a sonda de verdade vê a troca de servidor.
            if (!answer.isCompleted) cancelled += 1
        }
    }

    private fun answer(result: IndexResult<IndexCategories>) {
        pending.removeFirst().complete(result)
    }

    private fun failure(error: IndexError): IndexResult<IndexCategories> = IndexResult.Failure(error)

    private fun fallback(error: IndexError, permanent: Boolean = false) = IndexCapability.MobileCatalog(error, permanent)

    // ---- Sem servidor ------------------------------------------------------

    @Test
    fun withoutServerThereIsNoProbeAndNoState() {
        connected = false
        val catalog = catalog()
        catalog.onCatalogSynced(fromServer = false)
        catalog.onCatalogSynced(fromServer = true)
        catalog.retry()
        catalog.onServerChanged()
        assertEquals(0, probes)
        assertNull(catalog.capability.value)
        assertFalse(catalog.probing.value)
        assertEquals(emptyList<Category>(), catalog.categories.value)
        assertTrue(events.isEmpty())
    }

    @Test
    fun disconnectingForgetsTheStateAndDropsTheProbeInFlight() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(found)
        connected = false
        catalog.onCatalogSynced(false)
        assertNull(catalog.capability.value)
        assertEquals(emptyList<Category>(), catalog.categories.value)
        catalog.retry()
        assertEquals(1, probes)

        // Desconectar no meio de uma sonda: a resposta dela não vale.
        connected = true
        catalog.retry()
        val inFlight = pending.removeFirst()
        connected = false
        catalog.retry()
        assertFalse(catalog.probing.value)
        assertEquals(1, cancelled)
        inFlight.complete(found)
        assertNull(catalog.capability.value)
    }

    // ---- Quando sonda ------------------------------------------------------

    @Test
    fun firstSyncProbesAndKeepsTheIndexTabs() {
        val catalog = catalog()
        assertNull(catalog.capability.value)
        catalog.onCatalogSynced(true)
        assertTrue(catalog.probing.value)
        // Enquanto a sonda não volta, o estado continua nulo.
        assertNull(catalog.capability.value)
        answer(found)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        assertEquals(tabs, catalog.categories.value)
        assertFalse(catalog.probing.value)

        // Índice encontrado: as próximas sincronizações não perguntam de novo.
        repeat(3) { catalog.onCatalogSynced(true) }
        catalog.onCatalogSynced(false)
        assertEquals(1, probes)
    }

    @Test
    fun serverWithoutTheRouteIsNotProbedAgainUntilTheServerChanges() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(failure(routeMissing))
        assertEquals(fallback(routeMissing, permanent = true), catalog.capability.value)
        assertEquals(emptyList<Category>(), catalog.categories.value)

        // Nenhuma sincronização pergunta de novo: sem laço.
        repeat(5) { catalog.onCatalogSynced(it % 2 == 0) }
        assertEquals(1, probes)

        // Outro servidor: o estado some e a sincronização seguinte pergunta.
        catalog.onServerChanged()
        assertNull(catalog.capability.value)
        catalog.onCatalogSynced(true)
        answer(found)
        assertEquals(2, probes)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
    }

    @Test
    fun oldFormatIsProbedAgainAtEverySyncOfTheSameRun() {
        // O servidor com índice responde no formato antigo enquanto regrava o
        // índice do run; ele chega minutos depois, no mesmo run.
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(failure(oldFormat))
        assertEquals(fallback(oldFormat), catalog.capability.value)

        catalog.onCatalogSynced(true)
        answer(failure(oldFormat))
        assertEquals(2, probes)
        // Vale também quando a sincronização do catálogo falhou.
        catalog.onCatalogSynced(false)
        answer(found)
        assertEquals(3, probes)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        assertEquals(tabs, catalog.categories.value)
    }

    @Test
    fun transientFailureIsProbedAgainAtTheNextSyncAndNotBefore() {
        val transient = listOf(
            IndexError.Unreachable, IndexError.Timeout, IndexError.Tls, IndexError.Http(503),
            IndexError.InvalidBody, IndexError.TooLarge, IndexError.Unexpected,
        )
        for (error in transient) {
            probes = 0
            val catalog = catalog()
            catalog.onCatalogSynced(true)
            answer(failure(error))
            assertEquals(fallback(error), catalog.capability.value)
            // Nada dispara sozinho: sem sincronização, nenhuma sonda nova.
            assertEquals("erro $error", 1, probes)
            assertTrue(pending.isEmpty())

            catalog.onCatalogSynced(false)
            answer(failure(error))
            catalog.onCatalogSynced(true)
            answer(found)
            assertEquals("erro $error", 3, probes)
            assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        }
    }

    @Test
    fun refusedCredentialIsProbedAgainOnlyAfterASyncThatBroughtTheServerCatalog() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(failure(IndexError.Unauthorized))
        assertEquals(IndexCapability.CredentialRefused, catalog.capability.value)

        // Sincronização que falhou (o catálogo também recusa o token): nada.
        repeat(3) { catalog.onCatalogSynced(false) }
        assertEquals(1, probes)

        // O token foi liberado no servidor, sem redigitar no app.
        catalog.onCatalogSynced(true)
        answer(found)
        assertEquals(2, probes)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
    }

    @Test
    fun syncedFromServerOnlyForACatalogPublishedByTheServer() {
        val snapshot = CatalogSnapshot(
            builtAt = 1, sourceCount = 1, channelCount = 1, categories = emptyList(),
            groupsByCategory = emptyMap(), brandsByCategory = emptyMap(),
        )
        assertTrue(syncedFromServer(Result.success(snapshot.copy(origin = "published"))))
        // Catálogo montado pelas fontes do aparelho não diz nada sobre o token.
        assertFalse(syncedFromServer(Result.success(snapshot.copy(origin = "embedded"))))
        assertFalse(syncedFromServer(Result.failure(CatalogAuthenticationException())))
    }

    @Test
    fun retryProbesWhateverTheStateAndKeepsTheOldAnswerMeanwhile() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(failure(routeMissing))

        catalog.retry()
        assertTrue(catalog.probing.value)
        // A resposta anterior fica na tela até a nova chegar.
        assertEquals(fallback(routeMissing, permanent = true), catalog.capability.value)
        answer(found)
        assertEquals(2, probes)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)

        // Também vale com o índice já encontrado, e pode dar outra resposta.
        catalog.retry()
        answer(failure(IndexError.Timeout))
        assertEquals(fallback(IndexError.Timeout), catalog.capability.value)
        assertEquals(emptyList<Category>(), catalog.categories.value)
        // E com credencial recusada, e antes de qualquer sincronização.
        catalog.retry()
        answer(failure(IndexError.Unauthorized))
        catalog.retry()
        answer(found)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        val fresh = catalog()
        fresh.retry()
        answer(found)
        assertEquals(IndexCapability.Available("run-1"), fresh.capability.value)
    }

    @Test
    fun onlyOneProbeRunsAtATime() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        catalog.onCatalogSynced(true)
        repeat(10) { catalog.retry() }
        assertEquals(1, probes)
        assertEquals(1, pending.size)
        answer(failure(IndexError.Timeout))
        assertFalse(catalog.probing.value)
        // Depois da resposta o pedido volta a valer.
        catalog.retry()
        answer(found)
        assertEquals(2, probes)
        assertTrue(pending.isEmpty())
    }

    @Test
    fun longSequenceAsksExactlyOncePerDueEvent() {
        val catalog = catalog()
        val transient = listOf(IndexError.Unreachable, IndexError.Timeout, IndexError.Http(502), IndexError.Tls)
        var expected = 0
        repeat(50) { round ->
            val wasAvailable = catalog.capability.value is IndexCapability.Available
            catalog.onCatalogSynced(round % 2 == 0)
            if (!wasAvailable) {
                expected += 1
                assertEquals(1, pending.size)
                answer(if (round % 3 == 2) found else failure(transient[round % transient.size]))
            } else {
                // Índice achado: só o pedido da pessoa pergunta.
                assertTrue(pending.isEmpty())
                catalog.retry()
                expected += 1
                answer(if (round % 2 == 0) failure(transient[round % transient.size]) else found)
            }
            assertEquals("rodada $round", expected, probes)
            assertTrue(pending.isEmpty())
            assertFalse(catalog.probing.value)
        }
        assertEquals(50, expected)
    }

    // ---- Troca de servidor --------------------------------------------------

    @Test
    fun changingTheServerCancelsTheProbeAndDropsItsAnswer() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        val first = pending.removeFirst()
        assertEquals(0, cancelled)

        catalog.onServerChanged()
        // A sonda do servidor anterior foi cancelada dentro da rede falsa.
        assertEquals(1, cancelled)
        assertFalse(catalog.probing.value)
        assertNull(catalog.capability.value)
        first.complete(found)
        assertNull(catalog.capability.value)
        assertTrue(events.isEmpty())

        // A do servidor novo roda e é a que vale.
        catalog.onCatalogSynced(true)
        assertTrue(catalog.probing.value)
        answer(failure(routeMissing))
        assertEquals(2, probes)
        assertEquals(fallback(routeMissing, permanent = true), catalog.capability.value)
    }

    @Test
    fun lateAnswerAfterServerChangeIsDroppedEvenWithoutANewProbe() {
        // Sonda que ignora o cancelamento e responde depois da troca.
        val late = CompletableDeferred<IndexResult<IndexCategories>>()
        val catalog = IndexCatalog(scope, { true }, { events += it }) { withContext(NonCancellable) { late.await() } }
        catalog.onCatalogSynced(true)
        assertTrue(catalog.probing.value)
        catalog.onServerChanged()
        late.complete(found)
        assertNull(catalog.capability.value)
        assertEquals(emptyList<Category>(), catalog.categories.value)
        assertFalse(catalog.probing.value)
        assertTrue(events.isEmpty())
    }

    @Test
    fun oldProbeNeitherOverwritesTheNewAnswerNorClearsItsProbing() {
        val late = CompletableDeferred<IndexResult<IndexCategories>>()
        val second = CompletableDeferred<IndexResult<IndexCategories>>()
        var calls = 0
        val catalog = IndexCatalog(scope, { true }, { events += it }) {
            calls += 1
            if (calls == 1) withContext(NonCancellable) { late.await() } else second.await()
        }
        catalog.onCatalogSynced(true)
        catalog.onServerChanged()
        catalog.onCatalogSynced(true)
        assertEquals(2, calls)
        assertTrue(catalog.probing.value)

        // A antiga termina com a nova ainda em curso: nada muda.
        late.complete(failure(routeMissing))
        assertTrue("a sonda antiga apagou o andamento da nova", catalog.probing.value)
        assertNull(catalog.capability.value)

        second.complete(found)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        assertFalse(catalog.probing.value)
        assertEquals(1, events.size)
    }

    @Test
    fun manyServerChangesInARowKeepOnlyTheLastProbe() {
        val catalog = catalog()
        repeat(20) {
            catalog.onCatalogSynced(true)
            catalog.onServerChanged()
        }
        assertEquals(20, cancelled)
        assertFalse(catalog.probing.value)
        catalog.onCatalogSynced(true)
        assertEquals(21, probes)
        // Resposta das antigas não muda nada.
        pending.dropLast(1).forEach { it.complete(failure(routeMissing)) }
        assertNull(catalog.capability.value)
        assertTrue(catalog.probing.value)
        pending.last().complete(found)
        assertFalse(catalog.probing.value)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
    }

    @Test
    fun noProbeLeavesWhileTheServerIsBeingChanged() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(found)

        // Entre cancelar a sincronização e gravar o endereço novo, o token
        // novo já está no cofre: um pedido aqui iria ao endereço antigo.
        catalog.onServerChanging()
        assertNull(catalog.capability.value)
        catalog.retry()
        catalog.onCatalogSynced(true)
        assertEquals(1, probes)
        assertFalse(catalog.probing.value)

        catalog.onServerChanged()
        catalog.retry()
        assertEquals(2, probes)
        answer(found)

        // Uma sonda em curso no começo da troca é cancelada.
        catalog.retry()
        catalog.onServerChanging()
        assertEquals(1, cancelled)
        catalog.onServerChanged()
    }

    // ---- Falhas da própria sonda e do escopo --------------------------------

    @Test
    fun unexpectedExceptionBecomesATransientFallbackAndNeverLeavesTheCatalog() {
        var calls = 0
        val catalog = IndexCatalog(scope, { true }, { events += it }) {
            calls += 1
            if (calls != 2) throw IllegalStateException("sintético") else found
        }
        catalog.onCatalogSynced(true)
        assertFalse(catalog.probing.value)
        assertEquals(fallback(IndexError.Unexpected), catalog.capability.value)
        assertEquals("Unexpected", events.single()["error"])
        // É passageira: a próxima sincronização pergunta de novo e funciona.
        catalog.onCatalogSynced(true)
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        // Exceção num pedido da pessoa: também vira resposta, sem andamento preso.
        catalog.retry()
        assertEquals(3, calls)
        assertEquals(fallback(IndexError.Unexpected), catalog.capability.value)
        assertFalse(catalog.probing.value)
        // O `tearDown` confere que nada chegou ao escopo.
        assertTrue(escaped.isEmpty())
    }

    @Test
    fun scopeCancelledInTheMiddleOfAProbeClearsProbing() {
        val own = CoroutineScope(Job() + Dispatchers.Unconfined)
        val catalog = catalog(own)
        catalog.onCatalogSynced(true)
        assertTrue(catalog.probing.value)
        own.cancel()
        assertEquals(1, cancelled)
        assertFalse(catalog.probing.value)
        assertNull(catalog.capability.value)
        pending.removeFirst().complete(found)
        assertNull(catalog.capability.value)
    }

    @Test
    fun requestAfterTheScopeDiedDoesNotLeaveProbingStuck() {
        val own = CoroutineScope(Job() + Dispatchers.Unconfined)
        val catalog = catalog(own)
        own.cancel()
        catalog.onCatalogSynced(true)
        catalog.retry()
        assertEquals(0, probes)
        assertFalse("andamento verdadeiro sem sonda em curso", catalog.probing.value)
        assertNull(catalog.capability.value)
    }

    // ---- Leitura do índice que falha -----------------------------------------

    @Test
    fun failedReadDemotesTheIndexOnlyWhenItShowsTheIndexIsGone() {
        fun available(): IndexCatalog = catalog().also {
            it.onCatalogSynced(true)
            answer(found)
            events.clear()
        }

        // Token recusado numa leitura: o painel passa a dizer isso.
        val refused = available()
        refused.onIndexReadFailed(IndexError.Unauthorized)
        assertEquals(IndexCapability.CredentialRefused, refused.capability.value)
        assertEquals(emptyList<Category>(), refused.categories.value)
        assertEquals(mapOf("trigger" to "read", "outcome" to "credential_refused"), events.single())
        // E volta a perguntar quando o catálogo do servidor sincroniza.
        refused.onCatalogSynced(true)
        answer(found)
        assertEquals(IndexCapability.Available("run-1"), refused.capability.value)

        // Servidor de volta ao formato antigo: fallback passageiro.
        val legacy = available()
        legacy.onIndexReadFailed(oldFormat)
        assertEquals(fallback(oldFormat), legacy.capability.value)
        legacy.onCatalogSynced(false)
        assertEquals(1, pending.size)
        answer(found)

        // Rota ausente numa leitura é só daquela rota: o índice continua.
        val partial = available()
        partial.onIndexReadFailed(routeMissing)
        // Falha passageira de uma leitura também não muda o estado.
        for (error in listOf(IndexError.Unreachable, IndexError.Timeout, IndexError.Http(503), IndexError.RunChanged("x"))) {
            partial.onIndexReadFailed(error)
        }
        assertEquals(IndexCapability.Available("run-1"), partial.capability.value)
        assertEquals(tabs, partial.categories.value)
        assertTrue(events.isEmpty())

        // A mesma rota ausente na lista de canais é o índice que sumiu.
        val gone = available()
        gone.onIndexReadFailed(routeMissing, coreRoute = true)
        assertEquals(fallback(routeMissing, permanent = true), gone.capability.value)
        assertEquals("read", events.single()["trigger"])
        events.clear()

        // Sem índice disponível não há o que rebaixar.
        val missing = catalog()
        missing.onIndexReadFailed(IndexError.Unauthorized)
        assertNull(missing.capability.value)
    }

    // ---- O que fica guardado -------------------------------------------------

    @Test
    fun notModifiedKeepsTheIndexAndItsTabs() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(found)
        catalog.retry()
        answer(IndexResult.NotModified)
        // 304 só confirma: o run e as abas da resposta anterior ficam.
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        assertEquals(tabs, catalog.categories.value)

        // Sem resposta anterior do índice, vale como índice sem a lista.
        val fresh = catalog()
        fresh.retry()
        answer(IndexResult.NotModified)
        assertEquals(IndexCapability.Available(""), fresh.capability.value)
        assertEquals(emptyList<Category>(), fresh.categories.value)
    }

    @Test
    fun indexWithoutTabsIsStillAvailable() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        answer(IndexResult.Ok(IndexCategories("run-1", emptyList())))
        assertEquals(IndexCapability.Available("run-1"), catalog.capability.value)
        assertEquals(emptyList<Category>(), catalog.categories.value)
        assertEquals(mapOf("trigger" to "sync", "outcome" to "available", "categories" to "0"), events.single())
    }

    // ---- Diagnóstico ----------------------------------------------------------

    @Test
    fun eachFinishedProbeLogsItsTriggerAndOutcome() {
        val catalog = catalog()
        catalog.onCatalogSynced(true)
        assertTrue(events.isEmpty())
        answer(failure(IndexError.Http(503)))
        catalog.retry()
        answer(found)
        assertEquals(
            listOf(
                mapOf(
                    "trigger" to "sync", "outcome" to "mobile_catalog", "permanent" to "false",
                    "error" to "Http", "status" to "503",
                ),
                mapOf("trigger" to "retry", "outcome" to "available", "categories" to "2"),
            ),
            events,
        )
        assertEquals("channel_index_probed", IndexCatalog.PROBE_EVENT)
    }

    @Test
    fun diagnosticFieldsCarryOnlyTheOutcome() {
        val fields = IndexCatalog.Companion::probeFields
        assertEquals(
            mapOf("trigger" to "retry", "outcome" to "credential_refused"),
            fields(IndexCapability.CredentialRefused, failure(IndexError.Unauthorized), "retry"),
        )
        assertEquals(
            mapOf(
                "trigger" to "sync",
                "outcome" to "mobile_catalog",
                "permanent" to "true",
                "error" to "NotOffered",
                "reason" to "ROUTE_MISSING",
            ),
            fields(fallback(routeMissing, permanent = true), failure(routeMissing), "sync"),
        )
        // Nem o run do servidor entra: só o desfecho.
        val legacy = fields(fallback(oldFormat), failure(oldFormat), "sync")
        assertEquals("LEGACY_FORMAT", legacy["reason"])
        assertFalse(legacy.values.any { "run-1" in it })
        assertFalse(fields(IndexCapability.Available("run-1"), found, "sync").values.any { "run-1" in it })
    }

    // ---- Cliente de verdade ---------------------------------------------------

    @Test
    fun realClientAgainstALocalServerGoesFromOldGatewayToIndex() = runBlocking {
        val server = MockWebServer()
        server.start()
        try {
            val client = ChannelIndexClient(OkHttpClient(), { server.url("/catalog").toString() }, { "token-sintetico" })
            val catalog = IndexCatalog(this, { true }, { events += it }) { client.categories() }
            suspend fun settle() = withTimeout(20_000) {
                while (catalog.probing.value) delay(10)
            }

            server.enqueue(MockResponse.Builder().code(404).build())
            catalog.onCatalogSynced(true)
            settle()
            assertEquals(fallback(routeMissing, permanent = true), catalog.capability.value)
            assertEquals("/catalog/api/categories", server.takeRequest().url.encodedPath)

            // Gateway atualizado: só o pedido da pessoa pergunta outra vez.
            catalog.onCatalogSynced(true)
            settle()
            assertEquals(1, server.requestCount)
            server.enqueue(
                MockResponse.Builder().code(200).body(
                    """{"ok":true,"run_id":"run-2","categories":[{"slug":"esportes","title":"Esportes","count":5}],""" +
                        """"source":"channel_index"}""",
                ).build(),
            )
            catalog.retry()
            settle()
            assertEquals(IndexCapability.Available("run-2"), catalog.capability.value)
            assertEquals(listOf(Category("esportes", "Esportes", 5)), catalog.categories.value)
            assertEquals("Bearer token-sintetico", server.takeRequest().headers["Authorization"])
            assertEquals(listOf("sync", "retry"), events.map { it["trigger"] })
        } finally {
            server.close()
        }
    }
}
