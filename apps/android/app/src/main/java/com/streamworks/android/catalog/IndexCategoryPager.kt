package com.streamworks.android.catalog

import com.streamworks.android.data.DiagnosticsLogger
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * Cards de uma categoria carregados do índice até agora.
 *
 * [loaded] falso: a primeira página ainda não chegou e a tela mostra os cards
 * do catálogo do aparelho para a mesma categoria.
 */
data class CategoryPages(
    val slug: String,
    val cards: List<ChannelGroup> = emptyList(),
    val loaded: Boolean = false,
    /** Cards que casam com os filtros no servidor, em todas as páginas. */
    val total: Int = 0,
    val runId: String = "",
    /** Offset da próxima página, ou nulo no fim da lista. */
    val nextOffset: Int? = null,
    /** Há um pedido de página em curso. */
    val loading: Boolean = false,
    /** A última página pedida falhou; as que já vieram continuam valendo. */
    val failed: Boolean = false,
    val filters: IndexFilters = IndexFilters(category = slug),
    val facets: Map<String, List<IndexFacetValue>> = emptyMap(),
    val custom: Boolean = false,
) {
    /** Parou no teto de cards em memória com mais canais no servidor. */
    val capped: Boolean get() = nextOffset != null && cards.size >= IndexCategoryPager.MAX_CARDS
}

/**
 * CAT-02: a tela de categoria pelo índice do servidor, uma página por vez,
 * em vez de a categoria inteira do catálogo do aparelho.
 *
 * - [open] com uma categoria pede a primeira página na hora; com nulo, ou com
 *   outra categoria, cancela o pedido em curso.
 * - [onCardShown] pede a página seguinte quando a tela chega a
 *   [prefetchCards] do fim do que já carregou, para o controle remoto não
 *   esperar a rede. Um pedido por vez.
 * - Outro run no meio da lista ([IndexError.RunChanged]): recomeça da
 *   primeira página, uma vez; a lista antiga fica na tela até a nova chegar.
 * - Falha passageira: o que já carregou fica; [onCardShown] tenta de novo
 *   depois de [retryAfterMs], e [retry] na hora.
 * - Token recusado, rota ausente ou formato antigo: descarta tudo e avisa
 *   [onIndexLost], que rebaixa o índice; a tela volta ao catálogo do aparelho.
 *
 * Memória: no máximo [MAX_CARDS] cards da categoria aberta (depois disso não
 * pede mais páginas) e os da categoria aberta antes dela, para voltar sem
 * pedir de novo. Os métodos e o [scope] são da mesma thread, como no
 * [IndexCatalog]; a rede fica dentro de [fetch].
 */
internal class IndexCategoryPager(
    private val scope: CoroutineScope,
    private val pageSize: Int = PAGE_SIZE,
    private val prefetchCards: Int = PREFETCH_CARDS,
    private val retryAfterMs: Long = RETRY_AFTER_MS,
    private val clockMs: () -> Long = { System.nanoTime() / 1_000_000 },
    private val log: (Map<String, String>) -> Unit = { DiagnosticsLogger.log("catalog", PAGE_EVENT, it) },
    /** Uma leitura mostrou que o índice não atende mais. */
    private val onIndexLost: (IndexError) -> Unit,
    private val fetch: suspend (filters: IndexFilters, offset: Int, limit: Int, expectedRunId: String?) -> IndexResult<IndexPage>,
) {
    /** O que identifica uma lista: a categoria, os filtros e o run do catálogo na tela. */
    data class Request(val slug: String, val filters: IndexFilters, val catalogRun: String = "", val custom: Boolean = false)

    private val _pages = MutableStateFlow<CategoryPages?>(null)

    /** Nulo: nenhuma categoria aberta pelo índice. */
    val pages: StateFlow<CategoryPages?> = _pages.asStateFlow()

    private var request: Request? = null
    private var previous: Pair<Request, CategoryPages>? = null
    private var job: Job? = null
    private var generation = 0
    private var failedAt = 0L
    private var failedOffset = 0

    /** Cards guardados, somando a categoria aberta e a anterior. */
    val cardsInMemory: Int get() = (_pages.value?.cards?.size ?: 0) + (previous?.second?.cards?.size ?: 0)

    /** Abre a categoria de [next]; nulo fecha (outra tela, índice indisponível). */
    fun open(next: Request?) {
        val current = request
        if (next == current) return
        cancel()
        val shown = _pages.value
        if (next == null) {
            if (current != null && shown != null && shown.loaded) previous = current to shown.copy(loading = false)
            request = null
            _pages.value = null
            return
        }
        // Mesma categoria e filtros com outro run do catálogo: a lista antiga
        // fica na tela até a primeira página do run novo chegar.
        val sameList = current != null && current.slug == next.slug && current.filters == next.filters
        if (!sameList) {
            val kept = previous
            if (current != null && shown != null && shown.loaded) previous = current to shown.copy(loading = false)
            if (kept != null && kept.first == next && !kept.second.failed) {
                if (previous === kept) previous = null
                request = next
                _pages.value = kept.second
                return
            }
            _pages.value = CategoryPages(
                slug = next.slug,
                filters = next.filters,
                custom = next.custom,
                facets = shown?.takeIf { it.slug == next.slug }?.facets.orEmpty(),
            )
        }
        request = next
        load(offset = 0, restart = true)
    }

    /** O card de posição [index] entrou na tela. */
    fun onCardShown(index: Int) {
        val shown = _pages.value ?: return
        if (!shown.loaded || shown.loading || shown.capped) return
        val offset = shown.nextOffset ?: return
        if (index < shown.cards.size - prefetchCards) return
        if (shown.failed && clockMs() - failedAt < retryAfterMs) return
        if (shown.failed) retry() else load(offset, restart = false)
    }

    /** Tenta de novo a página que falhou (primeira ou seguinte). */
    fun retry() {
        val shown = _pages.value ?: return
        if (shown.loading) return
        // Uma atualização pode falhar com a lista antiga inteira ainda
        // visível. O próximo offset dela não identifica o pedido que falhou.
        if (shown.failed) load(failedOffset, restart = failedOffset == 0)
        else if (!shown.loaded) load(0, restart = true)
    }

    /** Endereço ou token trocados: nada do servidor anterior vale. */
    fun onServerChanged() {
        cancel()
        previous = null
        request = null
        _pages.value = null
    }

    private fun cancel() {
        generation += 1
        job?.cancel()
        job = null
        _pages.value?.let { if (it.loading) _pages.value = it.copy(loading = false) }
    }

    private fun load(offset: Int, restart: Boolean) {
        val asked = request ?: return
        val mine = ++generation
        job?.cancel()
        _pages.value = _pages.value?.copy(loading = true)
        val launched = scope.launch { page(asked, offset, restart, mine, again = true) }
        job = launched
        // Pelo término do Job: com o escopo já cancelado o corpo nem começa.
        launched.invokeOnCompletion {
            if (generation == mine) _pages.value?.let { if (it.loading) _pages.value = it.copy(loading = false) }
        }
    }

    private suspend fun page(asked: Request, offset: Int, restart: Boolean, mine: Int, again: Boolean) {
        val started = clockMs()
        val expected = if (restart) null else _pages.value?.runId?.takeIf { it.isNotEmpty() }
        val result = try {
            fetch(asked.filters, offset, pageSize, expected)
        } catch (error: CancellationException) {
            throw error
        } catch (error: Exception) {
            // Nada sai para o escopo, que não trata exceção.
            IndexResult.Failure(IndexError.Unexpected)
        }
        // Outra categoria, outro servidor ou a tela fechou: a resposta é de outra pergunta.
        if (generation != mine) return
        var received = 0
        when (result) {
            is IndexResult.Ok -> {
                received = result.value.received
                accept(asked, result.value, restart)
            }
            is IndexResult.Failure -> when (val error = result.error) {
                is IndexError.RunChanged -> if (again) {
                    logPage(asked, offset, result, received, started)
                    return page(asked, 0, restart = true, mine = mine, again = false)
                } else {
                    failed(offset)
                }
                IndexError.Unauthorized, is IndexError.NotOffered -> {
                    previous = null
                    request = null
                    _pages.value = null
                    logPage(asked, offset, result, received, started)
                    onIndexLost(error)
                    return
                }
                else -> failed(offset)
            }
            // Sem ETag enviado o cliente não devolve 304.
            IndexResult.NotModified -> failed(offset)
        }
        logPage(asked, offset, result, received, started)
    }

    private fun failed(offset: Int) {
        failedOffset = offset
        failedAt = clockMs()
        _pages.value = _pages.value?.copy(loading = false, failed = true)
    }

    private fun accept(asked: Request, page: IndexPage, restart: Boolean) {
        val before = if (restart) emptyList() else _pages.value?.cards.orEmpty()
        // A chave do card é a chave do item na grade: não pode repetir.
        val seen = before.mapTo(HashSet(before.size * 2 + page.groups.size * 2)) { it.key }
        val cards = ArrayList<ChannelGroup>(before.size + page.groups.size)
        cards.addAll(before)
        for (card in page.groups) if (seen.add(card.group.key)) cards.add(card.group)
        _pages.value = CategoryPages(
            slug = asked.slug,
            filters = asked.filters,
            custom = asked.custom,
            facets = if (restart) page.facets.orEmpty() else _pages.value?.facets.orEmpty(),
            cards = cards,
            loaded = true,
            total = page.total,
            runId = page.runId,
            nextOffset = page.nextOffset,
            loading = false,
            failed = false,
        )
    }

    private fun logPage(asked: Request, offset: Int, result: IndexResult<IndexPage>, received: Int, started: Long) {
        log(pageFields(asked.slug, offset, result, received, cardsInMemory, clockMs() - started))
    }

    internal companion object {
        const val PAGE_EVENT = "channel_index_page"

        /** Padrão do servidor; cerca de sete fileiras da grade da TV. */
        const val PAGE_SIZE = 40

        /** Pede a página seguinte a esta distância do fim do que já carregou. */
        const val PREFETCH_CARDS = 20

        /**
         * Teto de cards de uma categoria em memória (20 páginas). Provisório,
         * como o teto de bytes da página: falta medir na caixa de 1 GB.
         */
        const val MAX_CARDS = 800

        /** Depois de uma página falhar, a rolagem só volta a pedir passado este tempo. */
        const val RETRY_AFTER_MS = 5_000L

        /**
         * Campos do diagnóstico de uma página: a aba (slug da categoria, um
         * valor da lista fixa do servidor), contagens e desfecho. Sem
         * endereço, token, run nem nome de canal.
         */
        fun pageFields(
            slug: String,
            offset: Int,
            result: IndexResult<IndexPage>,
            received: Int,
            inMemory: Int,
            ms: Long,
        ): Map<String, String> = buildMap {
            put("category", slug)
            put("offset", offset.toString())
            put("ms", ms.coerceAtLeast(0).toString())
            put("in_memory", inMemory.toString())
            when (result) {
                is IndexResult.Ok -> {
                    put("outcome", "ok")
                    put("cards", received.toString())
                    put("total", result.value.total.toString())
                }
                is IndexResult.Failure -> {
                    val error = result.error
                    put(
                        "outcome",
                        when (error) {
                            IndexError.Unauthorized -> "credential_refused"
                            is IndexError.NotOffered -> "index_lost"
                            is IndexError.RunChanged -> "run_changed"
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

/**
 * Esta categoria abre pelo índice? Só as abas que o próprio índice anunciou
 * na sonda: para um slug que ele não conhece o servidor não filtra nada e
 * devolveria todos os canais. "Em Destaque" é uma vitrine fixa e "Todos os
 * Canais" tem milhares de cards: as duas continuam no catálogo do aparelho.
 */
internal fun indexCategoryEligible(slug: String?, capability: IndexCapability?, indexCategories: List<Category>): Boolean =
    slug != null && capability is IndexCapability.Available && slug !in UNPAGED_SLUGS && indexCategories.any { it.slug == slug }

private val UNPAGED_SLUGS = setOf(ChannelIndexClient.FEATURED_CATEGORY, "todos")

/** Filtros da tela de categoria: os padrões ("Funcionando", "Livre") e o país do recorte em uso. */
internal fun categoryFilters(slug: String, scopeCountry: String): IndexFilters =
    IndexFilters(category = slug, countries = if (scopeCountry.isBlank()) emptySet() else setOf(scopeCountry))
