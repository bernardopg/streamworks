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
 * CAT-02: o que o app sabe sobre o índice de canais do servidor.
 *
 * Guarda só o resultado da sonda ([indexCapability] sobre `/api/categories`)
 * e as abas que ela trouxe. Nenhuma lista da tela vem daqui ainda: o catálogo
 * móvel continua sendo o que o app mostra, e a sonda roda ao lado dele, sem
 * que uma falha dela atrase ou derrube a tela.
 *
 * Quando a sonda roda:
 *
 * - [onCatalogSynced]: o app conectado terminou de sincronizar o catálogo.
 *   Sonda a cada sincronização enquanto não há resposta, depois de uma falha
 *   passageira e depois de "formato antigo" (o servidor com índice responde
 *   assim enquanto regrava o índice do run, que chega minutos depois, no
 *   mesmo run). Com credencial recusada, sonda só quando a sincronização
 *   trouxe o catálogo do servidor: é sinal de que o token foi liberado.
 *   Servidor sem a rota e índice já encontrado não são sondados sozinhos.
 * - [onServerChanging] e [onServerChanged]: endereço ou token sendo trocados.
 *   O que se sabia era do servidor anterior e é descartado; durante a troca
 *   nenhuma sonda sai, para o token novo não ir ao endereço antigo. A sonda
 *   vem com a sincronização que a troca dispara.
 * - [retry]: pedido de quem usa o aparelho, no painel de conexões. É o único
 *   caminho que sonda de novo um servidor que não tem a rota.
 *
 * Sem servidor configurado não há sonda e o estado é nulo. Há no máximo uma
 * sonda em curso; pedido que chega durante ela é ignorado, e a troca de
 * servidor a cancela. Falha inesperada da sonda vira "sem resposta agora" e
 * não sai para o [scope], que no app não tem quem a trate.
 *
 * Os métodos e o [scope] são da mesma thread (a da tela, no app): o estado
 * interno não é sincronizado. A rede fica dentro de [probe].
 */
internal class IndexCatalog(
    private val scope: CoroutineScope,
    /** Há servidor configurado? Lido na thread de quem chama: não pode tocar disco. */
    private val connected: () -> Boolean,
    /** Recebe os campos do evento de diagnóstico de cada sonda concluída. */
    private val log: (Map<String, String>) -> Unit = { DiagnosticsLogger.log("catalog", PROBE_EVENT, it) },
    /** A sonda; suspende fora da thread principal ([ChannelIndexClient.categories]). */
    private val probe: suspend () -> IndexResult<IndexCategories>,
) {
    private val _capability = MutableStateFlow<IndexCapability?>(null)

    /** Nulo: sem servidor, ou a primeira sonda ainda não terminou. */
    val capability: StateFlow<IndexCapability?> = _capability.asStateFlow()

    private val _categories = MutableStateFlow<List<Category>>(emptyList())

    /** Abas do índice na última sonda que o encontrou; vazio fora disso. */
    val categories: StateFlow<List<Category>> = _categories.asStateFlow()

    private val _probing = MutableStateFlow(false)
    val probing: StateFlow<Boolean> = _probing.asStateFlow()

    private var job: Job? = null

    /** Muda a cada sonda pedida e a cada troca de servidor: resposta de outra geração é descartada. */
    private var generation = 0

    /** Troca de servidor em curso: nenhuma sonda sai até [onServerChanged]. */
    private var changing = false
    private var lastCountry = ""

    /**
     * O catálogo móvel terminou de sincronizar. [fromServer] diz que a
     * sincronização trouxe o catálogo do servidor (e não falhou nem caiu nas
     * fontes do aparelho): o token foi aceito.
     */
    fun onCatalogSynced(fromServer: Boolean, country: String = "") {
        // A sonda anterior pode estar em andamento e trazer totais de outro recorte.
        if (country != lastCountry) {
            lastCountry = country
            forget()
        }
        if (!connected()) {
            forget()
            return
        }
        val due = when (val current = _capability.value) {
            null -> true
            is IndexCapability.Available -> false
            IndexCapability.CredentialRefused -> fromServer
            is IndexCapability.MobileCatalog -> !current.permanent
        }
        if (due) start("sync")
    }

    /** Endereço ou token vão ser trocados: descarta o estado e segura as sondas. */
    fun onServerChanging() {
        changing = true
        forget()
    }

    /** Endereço ou token trocados (ou removidos): o estado anterior não vale mais. */
    fun onServerChanged() {
        changing = false
        forget()
    }

    /** "Verificar o índice de canais" do painel: sonda qualquer que seja o estado. */
    fun retry() {
        if (!connected()) {
            forget()
            return
        }
        start("retry")
    }

    /**
     * Uma leitura do índice (fora da sonda) falhou de um jeito que mostra que
     * ele não atende mais: token recusado, ou servidor de volta ao formato
     * antigo. O estado é rebaixado na hora, para a tela voltar ao catálogo do
     * aparelho e o painel de conexões dizer por quê; a próxima sincronização
     * sonda de novo, pelas regras de [onCatalogSynced].
     *
     * Rota ausente só rebaixa quando a rota é uma das que definem o índice
     * ([coreRoute]: a lista de canais). Na busca por chave, que entrou depois,
     * ela diz só que o gateway é anterior a ela, não que o índice sumiu.
     */
    fun onIndexReadFailed(error: IndexError, coreRoute: Boolean = false) {
        if (_capability.value !is IndexCapability.Available) return
        val routeMissing = error is IndexError.NotOffered && error.reason == NotOfferedReason.ROUTE_MISSING
        if (routeMissing && !coreRoute) return
        val failure: IndexResult<IndexCategories> = IndexResult.Failure(error)
        val capability = indexCapability(failure)
        // Só o que tira o índice do ar: falha passageira de uma leitura não muda o estado.
        val lost = capability == IndexCapability.CredentialRefused || error is IndexError.NotOffered
        if (!lost) return
        _categories.value = emptyList()
        _capability.value = capability
        log(probeFields(capability, failure, "read"))
    }

    private fun forget() {
        generation += 1
        job?.cancel()
        job = null
        _probing.value = false
        _capability.value = null
        _categories.value = emptyList()
    }

    private fun start(trigger: String) {
        if (changing || _probing.value) return
        val mine = ++generation
        _probing.value = true
        val launched = scope.launch {
            val result = try {
                probe()
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                IndexResult.Failure(IndexError.Unexpected)
            }
            // Trocaram o servidor durante a sonda: a resposta é do anterior.
            if (generation != mine) return@launch
            val capability = indexCapability(result)
            // 304 só confirma o que já se sabia: o índice e as abas ficam.
            if (result !is IndexResult.NotModified || _capability.value !is IndexCapability.Available) {
                _categories.value = (result as? IndexResult.Ok)?.value?.categories.orEmpty()
                _capability.value = capability
            }
            log(probeFields(capability, result, trigger))
        }
        job = launched
        // Pelo término do Job, e não num `finally`: com o escopo já cancelado
        // o corpo nem começa, e `probing` ficaria verdadeiro para sempre.
        launched.invokeOnCompletion { if (generation == mine) _probing.value = false }
    }

    internal companion object {
        const val PROBE_EVENT = "channel_index_probed"

        /**
         * Campos do diagnóstico: só o desfecho, sem endereço, token, run nem
         * nome de canal.
         */
        fun probeFields(
            capability: IndexCapability,
            result: IndexResult<IndexCategories>,
            trigger: String,
        ): Map<String, String> = buildMap {
            put("trigger", trigger)
            when (capability) {
                is IndexCapability.Available -> {
                    put("outcome", "available")
                    put("categories", ((result as? IndexResult.Ok)?.value?.categories?.size ?: 0).toString())
                }
                IndexCapability.CredentialRefused -> put("outcome", "credential_refused")
                is IndexCapability.MobileCatalog -> {
                    put("outcome", "mobile_catalog")
                    put("permanent", capability.permanent.toString())
                    put("error", capability.error.javaClass.simpleName)
                    (capability.error as? IndexError.Http)?.let { put("status", it.code.toString()) }
                    (capability.error as? IndexError.NotOffered)?.let { put("reason", it.reason.name) }
                }
            }
        }
    }
}

/**
 * A sincronização trouxe o catálogo do servidor? Falha, ou catálogo montado
 * pelas fontes do aparelho, não diz nada sobre o token.
 */
internal fun syncedFromServer(result: Result<CatalogSnapshot>): Boolean =
    result.getOrNull()?.origin == "published"
