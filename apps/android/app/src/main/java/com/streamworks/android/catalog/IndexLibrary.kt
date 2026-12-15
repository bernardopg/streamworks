package com.streamworks.android.catalog

import com.streamworks.android.data.DiagnosticsLogger
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * O que o índice respondeu sobre os canais da pessoa (favoritos e histórico).
 *
 * [cards] tem o card por chave pedida (chave do card ou id de fonte); chave
 * que está em [asked] e não em [cards] não existe neste run. As duas chaves do
 * mesmo canal apontam para o mesmo objeto, para o card não ficar em dobro.
 */
internal class LibraryAnswer(
    val runId: String,
    val cards: Map<String, ChannelGroup>,
    val asked: Set<String>,
)

/**
 * CAT-02: os cards de favoritos e de "Continue assistindo" pedidos ao índice
 * do servidor por [ChannelIndexClient.lookup], em vez de procurados no
 * catálogo inteiro em memória.
 *
 * Guarda só os cards das chaves pedidas, em memória. A tela continua com o
 * caminho antigo (catálogo do aparelho, cópia guardada) enquanto não há
 * resposta e para toda chave ainda não respondida; por isso nenhuma falha
 * daqui muda o que a tela já mostrava.
 *
 * Quando pede ([update], chamado a cada mudança das chaves, do estado do
 * índice ou do run do catálogo):
 *
 * - sem resposta ainda: na hora, todas as chaves;
 * - chaves novas (canal assistido, favorito marcado): depois de [debounceMs]
 *   sem outra mudança, e só as novas;
 * - run do catálogo trocado: tudo é pedido de novo, na hora. A resposta do
 *   run anterior fica na tela até a nova chegar, para os cards não se
 *   desfazerem e refazerem a cada run publicado.
 *
 * O que cada falha faz:
 *
 * - outro run no meio ([IndexError.RunChanged]): pede tudo de novo, uma vez;
 * - token recusado ou servidor de volta ao formato antigo: descarta e avisa
 *   [onIndexLost], que rebaixa o estado do índice;
 * - 404 só nesta rota (gateway anterior a ela): descarta e não pede mais até
 *   trocar de servidor ou [recheckRoute]. O resto do índice continua valendo;
 * - falha passageira: fica o que já havia; o pedido volta na próxima mudança
 *   ou em [retry].
 *
 * Os métodos e o [scope] são da mesma thread, como no [IndexCatalog]. A rede
 * fica dentro de [lookup].
 */
internal class IndexLibrary(
    private val scope: CoroutineScope,
    private val debounceMs: Long = DEBOUNCE_MS,
    private val clockMs: () -> Long = { System.nanoTime() / 1_000_000 },
    private val log: (Map<String, String>) -> Unit = { DiagnosticsLogger.log("catalog", LOOKUP_EVENT, it) },
    /** Uma leitura mostrou que o índice não atende mais (credencial, formato antigo). */
    private val onIndexLost: (IndexError) -> Unit,
    /** Chaves e run esperado; suspende fora da thread principal. */
    private val lookup: suspend (keys: List<String>, expectedRunId: String?) -> IndexResult<IndexLookup>,
) {
    private val _answer = MutableStateFlow<LibraryAnswer?>(null)

    /** Nulo: índice indisponível, ou a primeira resposta ainda não chegou. */
    val answer: StateFlow<LibraryAnswer?> = _answer.asStateFlow()

    private var enabled = false
    private var wanted: Set<String> = emptySet()
    private var runHint = ""

    /** O servidor respondeu 404 nesta rota: não pedir de novo até trocar de servidor. */
    private var routeMissing = false

    /** A resposta guardada é de outro run: o próximo pedido leva todas as chaves e a substitui. */
    private var refreshAll = false

    private var job: Job? = null
    private var generation = 0

    /** Chaves do pedido em curso ou agendado, e se ele substitui a resposta. */
    private var requesting: Set<String> = emptySet()
    private var requestingAll = false

    /**
     * Estado atual: as chaves que a tela precisa, se o índice está disponível,
     * o run do catálogo na tela (muda quando o servidor publica outro) e o
     * país do recorte em uso, que quem faz a busca manda ao servidor.
     */
    fun update(keys: Set<String>, indexAvailable: Boolean, catalogRun: String, country: String = "") {
        if (!indexAvailable) {
            enabled = false
            drop()
            return
        }
        // O país do recorte muda as fontes de cada card, como um run novo.
        val hint = if (country.isEmpty()) catalogRun else "$catalogRun\u0000$country"
        if (hint != runHint) {
            runHint = hint
            if (_answer.value != null) refreshAll = true
        }
        enabled = true
        wanted = keys
        evaluate()
    }

    /**
     * Endereço ou token trocados: nada do servidor anterior vale, e nada é
     * pedido até a sonda do servidor novo achar o índice ([update]).
     */
    fun onServerChanged() {
        enabled = false
        routeMissing = false
        drop()
    }

    /** Tenta de novo o que uma falha passageira deixou sem resposta. */
    fun retry() = evaluate()

    /**
     * "Verificar o índice de canais": a pessoa pediu para perguntar de novo,
     * e o gateway pode ter ganhado esta rota desde o 404.
     */
    fun recheckRoute() {
        routeMissing = false
        evaluate()
    }

    private fun drop() {
        generation += 1
        job?.cancel()
        job = null
        requesting = emptySet()
        requestingAll = false
        refreshAll = false
        _answer.value = null
    }

    private fun missing(): Set<String> = if (refreshAll) wanted else wanted - _answer.value?.asked.orEmpty()

    private fun evaluate() {
        if (!enabled || routeMissing) return
        val current = _answer.value
        // Canal que saiu do histórico e dos favoritos sai da memória.
        if (current != null && !wanted.containsAll(current.asked)) {
            _answer.value = LibraryAnswer(
                runId = current.runId,
                cards = current.cards.filterKeys { it in wanted },
                asked = current.asked.filterTo(HashSet()) { it in wanted },
            )
        }
        val missing = missing()
        if (missing.isEmpty()) {
            refreshAll = false
            // Favoritar e desfavoritar em seguida: o pedido agendado não tem mais o que pedir.
            if (job?.isActive == true) {
                generation += 1
                job?.cancel()
                job = null
                requesting = emptySet()
                requestingAll = false
            }
            return
        }
        val running = job?.isActive == true
        // O pedido em curso já cobre o que falta.
        if (running && requesting.containsAll(missing) && (requestingAll || !refreshAll)) return
        // Canais assistidos em sequência: um pedido só, depois da rajada. O
        // primeiro pedido e o do run novo não esperam.
        val wait = !refreshAll && (_answer.value != null || running)
        job?.cancel()
        val mine = ++generation
        requesting = missing
        requestingAll = refreshAll
        val launched = scope.launch {
            if (wait) delay(debounceMs)
            fetch(mine)
        }
        job = launched
        launched.invokeOnCompletion {
            if (generation == mine) {
                requesting = emptySet()
                requestingAll = false
            }
        }
    }

    private suspend fun fetch(mine: Int) {
        val started = clockMs()
        var all = refreshAll
        var keys = missing().toList()
        requesting = keys.toSet()
        requestingAll = all
        var result = ask(keys, if (all) null else _answer.value?.runId)
        // Trocaram o servidor, o índice caiu ou as chaves mudaram durante o
        // pedido: a resposta é de outra pergunta.
        if (generation != mine) return
        var refetched = false
        if (result is IndexResult.Failure && result.error is IndexError.RunChanged) {
            // O servidor publicou outro run: o que está guardado é do anterior.
            refreshAll = true
            all = true
            refetched = true
            keys = wanted.toList()
            requesting = wanted
            requestingAll = true
            result = ask(keys, null)
            if (generation != mine) return
        }
        var found = 0
        when (result) {
            is IndexResult.Ok -> {
                found = result.value.cards.size
                merge(result.value, keys, replace = all)
                refreshAll = false
            }
            is IndexResult.Failure -> when (val error = result.error) {
                IndexError.Unauthorized -> lost(error)
                is IndexError.NotOffered -> when (error.reason) {
                    // Gateway anterior à rota: só esta leitura não existe.
                    NotOfferedReason.ROUTE_MISSING -> {
                        routeMissing = true
                        refreshAll = false
                        _answer.value = null
                    }
                    NotOfferedReason.LEGACY_FORMAT -> lost(error)
                }
                // Passageira: o que já havia continua valendo.
                else -> Unit
            }
            // O cliente não devolve 304 nesta rota.
            IndexResult.NotModified -> Unit
        }
        log(lookupFields(result, asked = keys.size, found = found, refetched = refetched, ms = clockMs() - started))
    }

    private suspend fun ask(keys: List<String>, expectedRunId: String?): IndexResult<IndexLookup> = try {
        lookup(keys, expectedRunId)
    } catch (error: CancellationException) {
        throw error
    } catch (error: Exception) {
        // Como no IndexCatalog: nada sai para o escopo, que não trata exceção.
        IndexResult.Failure(IndexError.Unexpected)
    }

    private fun lost(error: IndexError) {
        refreshAll = false
        _answer.value = null
        onIndexLost(error)
    }

    private fun merge(value: IndexLookup, keys: List<String>, replace: Boolean) {
        val previous = if (replace) null else _answer.value
        // Um objeto por card: a chave do card e o id da fonte apontam para o mesmo.
        val canonical = HashMap<String, ChannelGroup>()
        previous?.cards?.values?.forEach { canonical.putIfAbsent(it.key, it) }
        val cards = HashMap<String, ChannelGroup>(previous?.cards.orEmpty())
        for ((key, card) in value.cards) {
            val group = card.group
            cards[key] = canonical.getOrPut(group.key) { group }
        }
        val asked = HashSet<String>(previous?.asked.orEmpty())
        asked.addAll(keys)
        _answer.value = LibraryAnswer(
            runId = value.runId,
            cards = cards.filterKeys { it in wanted },
            asked = asked.filterTo(HashSet()) { it in wanted },
        )
    }

    internal companion object {
        const val LOOKUP_EVENT = "channel_index_lookup"

        /** Espera depois da última mudança de chaves antes de pedir as novas. */
        const val DEBOUNCE_MS = 1_500L

        /**
         * Campos do diagnóstico: contagens e desfecho. Sem endereço, token,
         * run, chave nem nome de canal.
         */
        fun lookupFields(
            result: IndexResult<IndexLookup>,
            asked: Int,
            found: Int,
            refetched: Boolean,
            ms: Long,
        ): Map<String, String> = buildMap {
            put("asked", asked.toString())
            put("batches", ((asked + ChannelIndexClient.LOOKUP_BATCH_SIZE - 1) / ChannelIndexClient.LOOKUP_BATCH_SIZE).toString())
            put("ms", ms.coerceAtLeast(0).toString())
            if (refetched) put("run_changed", "true")
            when (result) {
                is IndexResult.Ok -> {
                    put("outcome", "ok")
                    put("found", found.toString())
                }
                is IndexResult.Failure -> {
                    val error = result.error
                    put(
                        "outcome",
                        when {
                            error == IndexError.Unauthorized -> "credential_refused"
                            error is IndexError.NotOffered && error.reason == NotOfferedReason.ROUTE_MISSING -> "route_missing"
                            error is IndexError.NotOffered -> "index_lost"
                            else -> "failed"
                        },
                    )
                    put("error", error.javaClass.simpleName)
                    (error as? IndexError.Http)?.let { put("status", it.code.toString()) }
                }
                IndexResult.NotModified -> put("outcome", "failed")
            }
        }
    }
}
