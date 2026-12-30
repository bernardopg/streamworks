package com.streamworks.android.catalog

import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.data.cancellationAware
import com.streamworks.android.data.validatedHttpToken
import com.streamworks.android.data.withCancellableResponse
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.decodeFromStream
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.FilterInputStream
import java.io.IOException
import java.io.InputStream
import java.security.cert.CertificateException
import java.util.Locale
import java.util.UUID
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException

/**
 * CAT-02: leitura do índice único de canais do servidor, as mesmas rotas que o
 * Hub usa (`/api/categories`, `/api/channel-groups`, `/api/category-brands`).
 *
 * O catálogo móvel inteiro custa 105 MB de heap na caixa de TV de 1 GB. Aqui o
 * app pede uma página por vez, já filtrada pelo servidor, e nada do catálogo
 * fica guardado neste cliente: quem chama decide o que mantém na tela.
 *
 * Como no [PublishedCatalogClient], a URL-base salva vale como está (com ou
 * sem o prefixo `/catalog` do gateway) e o token do aparelho vai em
 * `Authorization: Bearer`. Pelo gateway as três rotas exigem esse token; na
 * LAN o servidor não o confere. Redirecionamento não é seguido: a resposta
 * tem de vir do servidor salvo, e o token não sai dele.
 *
 * Toda falha volta como [IndexResult.Failure]; só o cancelamento de quem
 * chama propaga como exceção.
 *
 * Nenhuma tela usa este cliente ainda: ele é a camada de dados da fase 1.
 */
internal class ChannelIndexClient(
    httpClient: OkHttpClient,
    private val baseUrl: () -> String,
    /** Recebe o endereço do próprio pedido: ele pode mudar antes de o token ser lido. */
    private val bearerToken: (String) -> String,
    private val userAgent: String = PublishedCatalogClient.DEFAULT_USER_AGENT,
    connectTimeoutMs: Long = PublishedCatalogClient.CONNECT_TIMEOUT_MS,
    readTimeoutMs: Long = PublishedCatalogClient.READ_TIMEOUT_MS,
    private val totalDeadlineMs: Long = TOTAL_DEADLINE_MS,
    private val categoriesMaxBytes: Int = CATEGORIES_MAX_BYTES,
    private val pageMaxBytes: Int = PAGE_MAX_BYTES,
    private val brandsMaxBytes: Int = BRANDS_MAX_BYTES,
) {
    // Mesmos prazos curtos do catálogo móvel (ATV-07): servidor mudo é acusado
    // em segundos. O teto total é menor porque uma página é pequena.
    private val httpClient: OkHttpClient = httpClient.newBuilder()
        .connectTimeout(connectTimeoutMs, TimeUnit.MILLISECONDS)
        .readTimeout(readTimeoutMs, TimeUnit.MILLISECONDS)
        // Um 3xx levaria o pedido a outro endereço e a resposta de lá seria
        // aceita como a do servidor salvo. As rotas do índice não redirecionam.
        .followRedirects(false)
        .followSslRedirects(false)
        .build()
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }

    /**
     * Abas do índice. É também a sonda de capacidade: só a resposta com
     * `source == "channel_index"` vem do índice (ver [indexCapability]).
     */
    suspend fun categories(ifNoneMatch: String? = null, country: String = ""): IndexResult<IndexCategories> =
        get("api/categories", if (country.isBlank()) emptyList() else listOf("country" to country), categoriesMaxBytes, ifNoneMatch) { stream, etag ->
            val wire = decode<WireCategories>(stream)
            if (!wire.ok) throw IndexFailure(IndexError.InvalidBody)
            // Servidor sem índice responde 200 pelo handler antigo, sem `source`.
            if (wire.source != INDEX_SOURCE) throw IndexFailure(legacyFormat(wire.run_id))
            IndexCategories(
                runId = wire.run_id,
                categories = wire.categories.map { Category(it.slug, it.title, it.count) },
                etag = etag,
            )
        }

    /**
     * Uma página de cards com os filtros aplicados no servidor.
     *
     * As facetas só vêm com `offset = 0`. [expectedRunId] é o run da primeira
     * página (em branco vale como nulo): se o servidor publicar outro run no
     * meio da paginação, a página é recusada com [IndexError.RunChanged] em
     * vez de misturar dois runs (um card repetido ou faltando na lista).
     */
    suspend fun channelGroups(
        filters: IndexFilters = IndexFilters(),
        offset: Int = 0,
        limit: Int = DEFAULT_PAGE_SIZE,
        ifNoneMatch: String? = null,
        expectedRunId: String? = null,
    ): IndexResult<IndexPage> {
        filters.invalidParameter()?.let { return IndexResult.Failure(IndexError.InvalidFilter(it)) }
        val featured = filters.category.trim() == FEATURED_CATEGORY
        // A vitrine "destaque" é fixa: o servidor ignora offset e limit.
        val askedOffset = if (featured) 0 else offset.coerceAtLeast(0)
        val askedLimit = limit.coerceIn(1, MAX_PAGE_SIZE)
        val expectedRun = expectedRunId?.trim()?.takeIf { it.isNotEmpty() }
        val params = filters.toQuery() + listOf("offset" to askedOffset.toString(), "limit" to askedLimit.toString())
        return get("api/channel-groups", params, pageMaxBytes, ifNoneMatch) { stream, etag ->
            val wire = decode<WireGroupsPage>(stream)
            if (!wire.ok) throw IndexFailure(IndexError.InvalidBody)
            // Vale também para a vitrine: a do servidor sem índice vem sem
            // `source`, com cards sem saúde nem formato.
            if (wire.source != INDEX_SOURCE) throw IndexFailure(legacyFormat(wire.run_id))
            if (wire.offset != askedOffset || wire.total < 0) throw IndexFailure(IndexError.InvalidBody)
            if (expectedRun != null && wire.run_id != expectedRun) {
                throw IndexFailure(IndexError.RunChanged(wire.run_id))
            }
            IndexPage(
                runId = wire.run_id,
                total = wire.total,
                offset = wire.offset,
                limit = askedLimit,
                received = wire.groups.size,
                groups = wire.groups.mapNotNull(ChannelIndexMapper::toCard),
                facets = wire.facets,
                etag = etag,
            )
        }
    }

    /**
     * Modalidades e emissoras dos filtros atuais, com as facetas. O servidor
     * ignora `brand` e `sport` nesta rota, para a lista não encolher quando
     * uma delas já está escolhida; por isso eles (e `sort`) nem são enviados,
     * e a troca de emissora não muda a URL nem o ETag.
     */
    suspend fun categoryBrands(
        filters: IndexFilters = IndexFilters(),
        ifNoneMatch: String? = null,
    ): IndexResult<IndexBrands> {
        val asked = filters.copy(brands = emptySet(), sports = emptySet(), sort = IndexSort.NAME)
        asked.invalidParameter()?.let { return IndexResult.Failure(IndexError.InvalidFilter(it)) }
        return get("api/category-brands", asked.toQuery(), brandsMaxBytes, ifNoneMatch) { stream, etag ->
            val wire = decode<WireBrands>(stream)
            if (!wire.ok) throw IndexFailure(IndexError.InvalidBody)
            // O handler antigo não devolve `facets`: é o que distingue o índice aqui.
            val facets = wire.facets ?: throw IndexFailure(legacyFormat(""))
            IndexBrands(category = wire.category, brands = wire.brands, facets = facets, etag = etag)
        }
    }

    /**
     * Cards por chave do card ou por id de fonte, para favoritos, histórico e
     * "Continue assistindo" sem o catálogo inteiro na memória.
     *
     * A chave do card é a mesma do catálogo móvel
     * ([ChannelGrouping.cardKey]) e o id de fonte é o de
     * [ChannelGrouping.channelId], que o servidor calcula igual a partir da
     * URL: procurar pelo id acha o card que tem a fonte assistida, mesmo
     * quando o título dela não dá a chave do card.
     *
     * O resultado tem uma entrada por chave achada; a que não está nele não
     * existe no run (o canal saiu do catálogo) e quem chama fica com a cópia
     * guardada. Cada card traz as fontes funcionando, como a grade (todas,
     * quando nenhuma funciona); a saúde de cada uma está em
     * [IndexCard.sources].
     *
     * As chaves vão em lotes de [LOOKUP_BATCH_SIZE], abaixo do teto de 500 do
     * servidor, para a URL e a resposta ficarem pequenas. Qualquer lote que
     * falha derruba a busca inteira, e lote de outro run dá
     * [IndexError.RunChanged]. Chave em branco ou com vírgula (o separador da
     * lista) não é pedida: as chaves do servidor não têm vírgula.
     *
     * Sem ETag: o conjunto de chaves muda a cada canal assistido. Gateway
     * anterior a esta rota responde 404 só nela
     * ([NotOfferedReason.ROUTE_MISSING]), com o resto do índice disponível:
     * o erro desta busca não deve alimentar [indexCapability], que trataria a
     * rota ausente como servidor sem índice.
     */
    suspend fun lookup(
        keys: Collection<String>,
        expectedRunId: String? = null,
        /**
         * Países do recorte em uso (o filtro `country` da grade): o card com
         * edição pedida vem com ela na frente, como principal. Card sem ela
         * vem igual. Vazio não manda o parâmetro.
         */
        countries: Set<String> = emptySet(),
    ): IndexResult<IndexLookup> {
        val country = IndexFilters(countries = countries)
        country.invalidParameter()?.let { return IndexResult.Failure(IndexError.InvalidFilter(it)) }
        val countryParam = country.toQuery().filter { it.first == "country" }
        val asked = keys.map { it.trim() }.filter { it.isNotEmpty() && ',' !in it }.distinct()
        var runId = expectedRunId?.trim()?.takeIf { it.isNotEmpty() }
        val cards = LinkedHashMap<String, IndexCard>(asked.size * 2)
        for (batch in asked.chunked(LOOKUP_BATCH_SIZE)) {
            val expected = runId
            val params = listOf("keys" to batch.joinToString(",")) + countryParam
            val result = get("api/channel-groups/lookup", params, pageMaxBytes, null) { stream, _ ->
                val wire = decode<WireLookup>(stream)
                if (!wire.ok) throw IndexFailure(IndexError.InvalidBody)
                // Servidor sem índice responde pelo catálogo antigo, sem `source`.
                if (wire.source != INDEX_SOURCE) throw IndexFailure(legacyFormat(wire.run_id))
                if (expected != null && wire.run_id != expected) throw IndexFailure(IndexError.RunChanged(wire.run_id))
                wire
            }
            when (result) {
                is IndexResult.Ok -> {
                    runId = result.value.run_id
                    // Só o que foi pedido entra: chave a mais na resposta é ignorada.
                    for (key in batch) {
                        val card = result.value.groups[key]?.let(ChannelIndexMapper::toCard) ?: continue
                        cards[key] = card
                    }
                }
                is IndexResult.Failure -> return result
                // Sem If-None-Match enviado o cliente nunca devolve NotModified.
                IndexResult.NotModified -> return IndexResult.Failure(IndexError.InvalidBody)
            }
        }
        return IndexResult.Ok(IndexLookup(runId = runId.orEmpty(), cards = cards))
    }

    private fun legacyFormat(runId: String) = IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, runId)

    @OptIn(kotlinx.serialization.ExperimentalSerializationApi::class)
    private inline fun <reified T> decode(stream: InputStream): T = json.decodeFromStream<T>(stream)

    /** Pedido pronto, ou o motivo de não fazê-lo. */
    private class Prepared(val request: Request?, val host: String, val sentEtag: String, val error: IndexError?)

    /**
     * Monta o pedido. Roda fora da thread principal: a URL e o token vêm de
     * preferências e do cofre de credenciais, que leem disco.
     */
    private fun prepare(
        path: String,
        params: List<Pair<String, String>>,
        ifNoneMatch: String?,
        correlationId: String,
    ): Prepared {
        fun refused(error: IndexError) = Prepared(null, "", "", error)
        val base = runCatching { baseUrl().trim().trimEnd('/') }.getOrDefault("")
        val url = runCatching { endpoint(base, path, params) }.getOrNull() ?: return refused(IndexError.NotConfigured)
        // Token com caractere inválido nunca seria aceito e não pode ir no
        // cabeçalho; cofre que falha ao ler também não entrega credencial.
        // Os dois valem como credencial recusada, sem fazer o pedido.
        val token = try {
            validatedHttpToken(bearerToken(base))
        } catch (error: CancellationException) {
            throw error
        } catch (error: Exception) {
            return refused(IndexError.Unauthorized)
        }
        val builder = Request.Builder()
            .url(url)
            .header("User-Agent", userAgent)
            .header("Accept", "application/json")
            .header("X-Streamworks-Correlation-ID", correlationId)
        if (token.isNotBlank()) builder.header("Authorization", "Bearer $token")
        val sentEtag = sendableEtag(ifNoneMatch)
        if (sentEtag.isNotEmpty()) builder.header("If-None-Match", sentEtag)
        return Prepared(builder.build(), url.host, sentEtag, null)
    }

    private suspend fun <T> get(
        path: String,
        params: List<Pair<String, String>>,
        maxBytes: Int,
        ifNoneMatch: String?,
        read: (InputStream, String) -> T,
    ): IndexResult<T> = withContext(Dispatchers.IO) {
        val correlationId = UUID.randomUUID().toString()
        val prepared = prepare(path, params, ifNoneMatch, correlationId)
        val request = prepared.request ?: return@withContext IndexResult.Failure(prepared.error ?: IndexError.NotConfigured)
        val outcome = withTimeoutOrNull(totalDeadlineMs) {
            cancellationAware {
                httpClient.withCancellableResponse(request) { response ->
                    when {
                        response.code in setOf(401, 403) -> throw IndexFailure(IndexError.Unauthorized)
                        response.code == 304 -> {
                            // 304 sem ETag enviado não descreve nada que o app tenha.
                            if (prepared.sentEtag.isEmpty()) throw IndexFailure(IndexError.InvalidBody)
                            IndexResult.NotModified
                        }
                        // Gateway anterior à CAT-02 (ou servidor sem a rota).
                        response.code in setOf(404, 406, 501) ->
                            throw IndexFailure(IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING))
                        // Inclui 3xx: redirecionamento não é seguido.
                        !response.isSuccessful -> throw IndexFailure(IndexError.Http(response.code))
                        else -> {
                            if (response.body.contentLength() > maxBytes) throw IndexFailure(IndexError.TooLarge)
                            // Em stream e com teto de bytes já descomprimidos:
                            // o corpo nunca vira ByteArray nem String inteira.
                            val value = BoundedInputStream(response.body.byteStream(), maxBytes).buffered().use {
                                read(it, sendableEtag(response.header("ETag")))
                            }
                            IndexResult.Ok(value)
                        }
                    }
                }
            }.getOrElse { IndexResult.Failure(errorOf(it)) }
        } ?: IndexResult.Failure(IndexError.Timeout)
        if (outcome is IndexResult.Failure) {
            // Só rota, host e tipo do erro: filtros e busca não vão para o diagnóstico.
            DiagnosticsLogger.log(
                "catalog",
                "channel_index_failed",
                mapOf(
                    "route" to path,
                    "endpoint_host" to prepared.host,
                    "error" to outcome.error.javaClass.simpleName,
                    "correlation_id" to correlationId,
                ),
            )
        }
        outcome
    }

    /**
     * URL da rota preservando o prefixo de path do endpoint salvo (`/catalog`).
     *
     * Endereço com `usuario:senha@`, `?` ou `#` não é um endpoint válido (o
     * [com.streamworks.android.data.ControlRoomEndpoint] também os recusa):
     * credencial na URL vaza em log, e a query se misturaria aos filtros.
     */
    private fun endpoint(base: String, path: String, params: List<Pair<String, String>>): HttpUrl? {
        if (base.isEmpty()) return null
        val parsed = base.toHttpUrlOrNull() ?: return null
        if (parsed.username.isNotEmpty() || parsed.password.isNotEmpty()) return null
        if (parsed.query != null || parsed.fragment != null) return null
        val builder = parsed.newBuilder()
        builder.addPathSegments(path)
        params.forEach { (name, value) -> builder.addQueryParameter(name, value) }
        return builder.build()
    }

    internal companion object {
        const val INDEX_SOURCE = "channel_index"

        /** Aba da vitrine: resposta fixa de até 24 cards, sem facetas. */
        const val FEATURED_CATEGORY = "destaque"

        /** Padrão do servidor; uma página cabe numa tela da TV com folga. */
        const val DEFAULT_PAGE_SIZE = 40

        /**
         * O servidor aceita até 500. Valor provisório, como [PAGE_MAX_BYTES]:
         * nenhum dos dois foi medido na caixa de 1 GB (fica para a fase 2).
         */
        const val MAX_PAGE_SIZE = 100

        /**
         * Chaves por pedido de [lookup]. O servidor aceita até 500; com 100 a
         * URL fica em poucos KB e a resposta dentro de [PAGE_MAX_BYTES].
         */
        const val LOOKUP_BATCH_SIZE = 100

        const val TOTAL_DEADLINE_MS = 30_000L
        const val CATEGORIES_MAX_BYTES = 256 * 1024
        const val BRANDS_MAX_BYTES = 1024 * 1024

        /**
         * Teto de uma página, em bytes já descomprimidos. Provisório: o
         * tamanho real de uma página do servidor de produção e o que ela
         * custa de heap na caixa ainda não foram medidos.
         */
        const val PAGE_MAX_BYTES = 2 * 1024 * 1024

        private const val ETAG_MAX_LENGTH = 512

        /**
         * ETag que pode ir num cabeçalho: ASCII imprimível, sem controle. O
         * OkHttp aceita outros caracteres na resposta, mas lança ao montar o
         * pedido com eles. ETag inválido vale como nenhum: o pedido sai sem
         * `If-None-Match` e o app recebe a resposta inteira.
         */
        fun sendableEtag(raw: String?): String {
            val etag = raw?.trim().orEmpty()
            return if (etag.length <= ETAG_MAX_LENGTH && etag.all { it.code in 32..126 }) etag else ""
        }

        fun errorOf(error: Throwable): IndexError = when {
            error is IndexFailure -> error.error
            error is SizeLimitExceeded -> IndexError.TooLarge
            // JSON cortado, campo de tipo errado ou obrigatório ausente.
            error is SerializationException || error is IllegalArgumentException -> IndexError.InvalidBody
            // Antes das falhas de rede: SSLException também é IOException.
            error is SSLException || error.cause is CertificateException -> IndexError.Tls
            PublishedCatalogClient.isUnreachable(error) -> IndexError.Unreachable
            // Corpo interrompido no meio (conexão caiu, tamanho declarado maior).
            error is IOException -> IndexError.Unreachable
            else -> IndexError.InvalidBody
        }
    }
}

/** Saúde pedida ao servidor (parâmetro `health`). */
sealed interface IndexHealth {
    /** "Funcionando": `ok` e `instavel`. É o padrão do Hub. */
    data object Working : IndexHealth

    /** Todas, inclusive as que falharam e as que descansam no cofre. */
    data object All : IndexHealth

    /** Só estas: `ok`, `instavel`, `nao_testado`, `descansando`, `falhou`. */
    data class Only(val values: Set<String>) : IndexHealth
}

/** Classificação (parâmetro `adult`). */
enum class IndexRating(val param: String) {
    /** "Livre": sem canais +18. É o padrão do Hub. */
    FREE("0"),
    ADULT_ONLY("1"),
    ALL("all"),
}

/** Ordem da lista (parâmetro `sort`). */
enum class IndexSort(val param: String) { NAME("name"), COUNTRY("country") }

/**
 * Filtros de uma consulta ao índice, como valor: duas telas com os mesmos
 * filtros fazem o mesmo pedido. Conjunto vazio = sem filtro na dimensão.
 *
 * Os nomes dos parâmetros são os de `Filters.from_query` do servidor.
 */
data class IndexFilters(
    /** Aba (`category`): slug de gênero, aba antiga ou `destaque`. */
    val category: String = "",
    /** `country`: códigos ISO; [UNKNOWN_COUNTRY] pede os canais sem país. */
    val countries: Set<String> = emptySet(),
    /** `genre`: slugs de categoria (`esportes`, `noticias`). */
    val genres: Set<String> = emptySet(),
    /** `quality`: `4K`, `FHD`, `HD`, `SD`. */
    val qualities: Set<String> = emptySet(),
    /** `format`: `HLS`, `TS`, `DASH`, `MP4`, `RTMP`, `RTSP`, `Outro`. */
    val formats: Set<String> = emptySet(),
    val health: IndexHealth = IndexHealth.Working,
    val rating: IndexRating = IndexRating.FREE,
    /** `sport`: modalidades. */
    val sports: Set<String> = emptySet(),
    /** `brand`: emissoras (o servidor também aceita modalidade aqui). */
    val brands: Set<String> = emptySet(),
    /** `q`: busca por nome, marca ou chave do card. */
    val query: String = "",
    val sort: IndexSort = IndexSort.NAME,
) {
    /**
     * Parâmetros na ordem fixa abaixo e com os valores de cada conjunto
     * ordenados: o mesmo filtro gera sempre a mesma URL, e o ETag do servidor
     * (que leva em conta a query) vale entre aberturas. `health` e `adult`
     * vão sempre, mesmo no padrão, para o pedido não depender do padrão do
     * servidor.
     *
     * País vazio é o valor que a faceta `country` devolve para "sem país" e
     * vai como [UNKNOWN_COUNTRY]. Valor com vírgula não cabe numa lista do
     * servidor: fica fora daqui e [invalidParameter] o acusa, para o cliente
     * recusar o pedido em vez de aplicar outro filtro.
     */
    fun toQuery(): List<Pair<String, String>> = buildList {
        fun put(name: String, value: String) { if (value.isNotEmpty()) add(name to value) }
        fun put(name: String, values: Set<String>) = put(name, listed(values).joinToString(","))
        put("category", category.trim())
        put("genre", genres)
        put("country", countryValues().filter { ',' !in it }.joinToString(","))
        put("quality", listed(qualities.map { it.uppercase(Locale.ROOT) }.toSet()).joinToString(","))
        put("format", formats)
        put(
            "health",
            when (health) {
                IndexHealth.Working -> "working"
                IndexHealth.All -> "all"
                // Conjunto vazio no servidor viraria "Funcionando"; pede todas.
                is IndexHealth.Only -> listed(health.values).joinToString(",").ifEmpty { "all" }
            },
        )
        put("adult", rating.param)
        put("sport", sports)
        put("brand", brands)
        put("q", query.trim())
        if (sort != IndexSort.NAME) put("sort", sort.param)
    }

    /**
     * Nome do primeiro parâmetro com um valor que o servidor não consegue
     * receber (com vírgula, o separador das listas), ou nulo.
     */
    fun invalidParameter(): String? {
        val sets = listOf(
            "genre" to genres,
            "country" to countries,
            "quality" to qualities,
            "format" to formats,
            "health" to ((health as? IndexHealth.Only)?.values ?: emptySet()),
            "sport" to sports,
            "brand" to brands,
        )
        return sets.firstOrNull { (_, values) -> values.any { ',' in it } }?.first
    }

    private fun listed(values: Set<String>): List<String> =
        values.map { it.trim() }.filter { it.isNotEmpty() && ',' !in it }.distinct().sorted()

    private fun countryValues(): List<String> =
        countries.map { it.trim().uppercase(Locale.ROOT).ifEmpty { UNKNOWN_COUNTRY } }.distinct().sorted()

    companion object {
        /** Marcador do servidor para "sem país" no filtro `country`. */
        const val UNKNOWN_COUNTRY = "__UNKNOWN__"
    }
}

/** Por que a rota não é a do índice. */
enum class NotOfferedReason {
    /** 404/406/501: gateway ou servidor sem a rota. */
    ROUTE_MISSING,
    /**
     * 200 no formato antigo, sem `source == "channel_index"`. Servidor sem
     * índice responde assim, e servidor com índice também, na janela entre
     * publicar um run e regravar o índice dele.
     */
    LEGACY_FORMAT,
}

/** Falha tipada de uma leitura do índice; nenhuma carrega URL, host ou token. */
sealed interface IndexError {
    /** Sem URL-base (modo standalone) ou URL que não é http/https. */
    data object NotConfigured : IndexError

    /** Sem rede até o servidor, servidor mudo ou conexão cortada no meio. */
    data object Unreachable : IndexError

    /** O pedido passou do teto total de tempo. */
    data object Timeout : IndexError

    /** 401/403: token do aparelho ausente, errado ou revogado. */
    data object Unauthorized : IndexError

    /** Certificado ou negociação TLS recusados; a tela pode dar a dica de certificado. */
    data object Tls : IndexError

    /** Falha que o cliente não previu; tratada como passageira. */
    data object Unexpected : IndexError

    /**
     * A rota não respondeu pelo índice: o app usa o catálogo móvel. [runId] é
     * o run que a resposta no formato antigo informou, quando informou.
     */
    data class NotOffered(val reason: NotOfferedReason, val runId: String = "") : IndexError

    /** Filtro com valor que o servidor não recebe (vírgula); [parameter] é o nome dele. */
    data class InvalidFilter(val parameter: String) : IndexError

    /** JSON cortado ou fora do formato da rota. */
    data object InvalidBody : IndexError

    /** Corpo acima do limite de bytes da rota; nada dele é aproveitado. */
    data object TooLarge : IndexError

    /** Outro status HTTP (5xx, 4xx fora dos tratados). */
    data class Http(val code: Int) : IndexError

    /** O servidor publicou outro run no meio da paginação. */
    data class RunChanged(val runId: String) : IndexError
}

sealed interface IndexResult<out T> {
    data class Ok<T>(val value: T) : IndexResult<T>

    /** 304: o que o app guardou com o ETag enviado continua valendo. */
    data object NotModified : IndexResult<Nothing>

    data class Failure(val error: IndexError) : IndexResult<Nothing>
}

/** De onde a lista de canais deve vir no modo conectado. */
sealed interface IndexCapability {
    /** O servidor tem o índice; [runId] vem vazio quando a sonda respondeu 304. */
    data class Available(val runId: String) : IndexCapability

    /**
     * Usar o catálogo móvel. [permanent] diz que o servidor não tem a rota
     * (não adianta sondar de novo até trocar de servidor); falso é falha
     * passageira, e a próxima abertura ou o próximo run pode sondar outra vez.
     */
    data class MobileCatalog(val error: IndexError, val permanent: Boolean) : IndexCapability

    /**
     * Token recusado. Não é fallback: o catálogo móvel usa a mesma credencial
     * e seria recusado do mesmo jeito; a tela precisa pedir o token.
     */
    data object CredentialRefused : IndexCapability
}

/**
 * Critério de capacidade, a partir da sonda em `/api/categories`
 * ([ChannelIndexClient.categories]).
 *
 * - `source == "channel_index"`: o índice atende.
 * - 404, 406 ou 501 (gateway ou servidor sem a rota): catálogo móvel, e não
 *   adianta sondar de novo nesse servidor.
 * - 200 no formato antigo: catálogo móvel agora e nova sonda depois. O
 *   servidor com índice responde assim enquanto regrava o índice de um run
 *   recém-publicado; [IndexError.NotOffered.runId] diz em que run isso foi
 *   visto, para a sonda ser refeita quando o run mudar.
 * - 401/403: erro de credencial, sem fallback.
 * - Rede, TLS, prazo, 5xx, corpo inválido ou grande demais: catálogo móvel
 *   agora (ele tem cache em disco), e nova sonda depois.
 */
fun indexCapability(probe: IndexResult<IndexCategories>): IndexCapability = when (probe) {
    is IndexResult.Ok -> IndexCapability.Available(probe.value.runId)
    IndexResult.NotModified -> IndexCapability.Available("")
    is IndexResult.Failure -> when (val error = probe.error) {
        IndexError.Unauthorized -> IndexCapability.CredentialRefused
        IndexError.NotConfigured -> IndexCapability.MobileCatalog(error, permanent = true)
        is IndexError.NotOffered ->
            IndexCapability.MobileCatalog(error, permanent = error.reason == NotOfferedReason.ROUTE_MISSING)
        else -> IndexCapability.MobileCatalog(error, permanent = false)
    }
}

data class IndexCategories(val runId: String, val categories: List<Category>, val etag: String = "")

/** Valor de uma faceta: quantos cards sobram se ele for escolhido. */
@Serializable
data class IndexFacetValue(val value: String = "", val label: String = "", val count: Int = 0)

/** Modalidade (`kind == "sport"`) ou emissora (`kind == "brand"`) da categoria. */
@Serializable
data class IndexBrand(val brand: String = "", val count: Int = 0, val kind: String = "brand") {
    fun toBrand() = Brand(brand, count)
}

data class IndexBrands(
    val category: String,
    val brands: List<IndexBrand>,
    val facets: Map<String, List<IndexFacetValue>>,
    val etag: String = "",
)

/** O que a rota diz de uma fonte e o [ChannelVariant] da tela não guarda. */
data class IndexSource(
    val variant: ChannelVariant,
    /** `ok`, `instavel`, `nao_testado`, `descansando` ou `falhou`. */
    val health: String,
    /** `HLS`, `TS`, `DASH`, `MP4`, `RTMP`, `RTSP` ou `Outro`. */
    val format: String,
    /** Motivo da última falha, quando o servidor informa. */
    val reason: String = "",
) {
    val working: Boolean get() = health in WORKING_HEALTH

    companion object {
        /** "Funcionando" do servidor (`channel_index.WORKING`). */
        val WORKING_HEALTH = setOf("ok", "instavel")
    }
}

/** Card da rota: o modelo que a tela já consome mais os dados só do índice. */
data class IndexCard(
    /** Mesmo [ChannelGroup] do catálogo móvel; `variants` na ordem do servidor. */
    val group: ChannelGroup,
    /**
     * Saúde e formato de cada fonte de `group.variants`. A tela reordena e
     * tira fontes repetidas, então a fonte se acha pelo id ([source]), não
     * pela posição.
     */
    val sources: List<IndexSource>,
    /** Slug da categoria (`esportes`); `group.group` leva o rótulo. */
    val genre: String,
    val adult: Boolean,
    val sports: List<String>,
    val formats: List<String>,
    /** Melhor saúde entre as fontes do card. */
    val health: String,
) {
    private val byId: Map<String, IndexSource> by lazy {
        // Id repetido no mesmo card: vale a primeira, a de melhor saúde.
        LinkedHashMap<String, IndexSource>(sources.size).apply { sources.forEach { putIfAbsent(it.variant.id, it) } }
    }

    /** Dados do índice da fonte com este id, ou nulo se o card não a tem. */
    fun source(id: String): IndexSource? = byId[id]

    fun source(variant: ChannelVariant): IndexSource? = source(variant.id)
}

data class IndexPage(
    val runId: String,
    /** Cards que casam com os filtros, em todas as páginas. */
    val total: Int,
    val offset: Int,
    val limit: Int,
    /** Cards que o servidor mandou nesta página, antes de descartar inválidos. */
    val received: Int,
    val groups: List<IndexCard>,
    /** Facetas por dimensão; só na primeira página (`offset = 0`). */
    val facets: Map<String, List<IndexFacetValue>>?,
    val etag: String = "",
) {
    /**
     * Offset da próxima página, ou nulo no fim. Conta o que o servidor mandou
     * ([received]), não o que sobrou da conversão; página vazia encerra, para
     * um servidor com `total` errado não prender a tela num laço.
     */
    val nextOffset: Int?
        get() = (offset + received).takeIf { received > 0 && it < total }
}

/** Resultado de [ChannelIndexClient.lookup]. */
data class IndexLookup(
    /** Run que respondeu; sem chave pedida, o run esperado por quem chamou (ou vazio). */
    val runId: String,
    /** Card por chave pedida (chave do card ou id de fonte); só as achadas. */
    val cards: Map<String, IndexCard>,
)

/** Conversão dos cards da rota para os modelos da tela; pura, sem rede. */
internal object ChannelIndexMapper {
    /**
     * Card da rota como [IndexCard]. Fonte sem URL não toca e sai antes de
     * o card ser montado, para a principal nunca ser uma fonte vazia; card
     * sem nenhuma fonte tocável é descartado (devolve nulo).
     *
     * A chave do card é a do servidor, a mesma do catálogo móvel: é com ela
     * que "Continuar assistindo" reencontra o canal do histórico.
     */
    fun toCard(wire: WireGroup): IndexCard? {
        val rows = wire.variants.ifEmpty { listOfNotNull(wire.primary) }.filter { it.url.isNotBlank() }
        if (rows.isEmpty() || wire.key.isBlank()) return null
        val sources = rows.map { row ->
            IndexSource(
                variant = toVariant(row),
                health = row.health,
                format = row.format,
                reason = row.reason,
            )
        }
        val variants = sources.map { it.variant }
        val group = ChannelGroup(
            key = wire.key,
            display_name = wire.display_name,
            brand = wire.brand,
            logo = wire.logo,
            group = wire.group,
            quality = wire.quality,
            qualities = wire.qualities,
            country = wire.country,
            countries = wire.countries,
            variant_count = variants.size,
            primary = variants.first(),
            variants = variants,
        )
        return IndexCard(
            group = group,
            sources = sources,
            genre = wire.genre,
            adult = wire.adult,
            sports = wire.sports,
            formats = wire.formats,
            health = wire.health,
        )
    }

    private fun toVariant(row: WireVariant) = ChannelVariant(
        id = row.id,
        title = row.title,
        url = row.url,
        logo = row.logo,
        group = row.group,
        source = row.source,
        quality = row.quality.ifBlank { "SD" },
        country = row.country,
        tvg_id = row.tvg_id,
        label = row.label,
        headers = headersOf(row.headers),
        indexHealth = row.health,
    )

    /**
     * O servidor manda `headers` como objeto ou, quando a fonte não tem
     * cabeçalho, como texto vazio. Só pares de texto entram.
     */
    private fun headersOf(raw: JsonElement): Map<String, String> {
        if (raw !is JsonObject) return emptyMap()
        val headers = LinkedHashMap<String, String>(raw.size)
        raw.forEach { (name, value) ->
            if (value is JsonPrimitive && value !is JsonNull && value.isString) headers[name] = value.content
        }
        return headers
    }
}

@Serializable
internal data class WireCategories(
    val ok: Boolean = false,
    val run_id: String = "",
    val categories: List<WireCategory> = emptyList(),
    val source: String = "",
)

/** Aba como vem na rota; o formato antigo pode omitir campos. */
@Serializable
internal data class WireCategory(val slug: String = "", val title: String = "", val count: Int = 0)

@Serializable
internal data class WireVariant(
    val id: String = "",
    val title: String = "",
    val url: String = "",
    val headers: JsonElement = JsonNull,
    val logo: String = "",
    val source: String = "",
    val tvg_id: String = "",
    val label: String = "",
    val country: String = "",
    val quality: String = "",
    val format: String = "",
    val health: String = "",
    val reason: String = "",
    val group: String = "",
)

@Serializable
internal data class WireGroup(
    val key: String = "",
    val display_name: String = "",
    val brand: String = "",
    val sports: List<String> = emptyList(),
    val logo: String = "",
    val group: String = "",
    val genre: String = "",
    val adult: Boolean = false,
    val country: String = "",
    val countries: List<String> = emptyList(),
    val quality: String = "SD",
    val qualities: List<String> = emptyList(),
    val formats: List<String> = emptyList(),
    val health: String = "",
    val primary: WireVariant? = null,
    val variants: List<WireVariant> = emptyList(),
)

@Serializable
internal data class WireGroupsPage(
    val ok: Boolean = false,
    val run_id: String = "",
    val total: Int = 0,
    val offset: Int = 0,
    val limit: Int = 0,
    val groups: List<WireGroup> = emptyList(),
    val source: String = "",
    val facets: Map<String, List<IndexFacetValue>>? = null,
)

@Serializable
internal data class WireLookup(
    val ok: Boolean = false,
    val run_id: String = "",
    val groups: Map<String, WireGroup> = emptyMap(),
    val source: String = "",
)

@Serializable
internal data class WireBrands(
    val ok: Boolean = false,
    val category: String = "",
    val brands: List<IndexBrand> = emptyList(),
    val facets: Map<String, List<IndexFacetValue>>? = null,
)

/** Falha interna com o erro tipado; não sai do cliente. */
private class IndexFailure(val error: IndexError) : IOException("leitura do índice recusada")

/** O corpo passou do teto; separado de [IOException] comum para não virar "sem rede". */
private class SizeLimitExceeded : IOException("resposta do índice excede limite de bytes")

/** Corta a leitura quando o corpo, já descomprimido, passa de [limit] bytes. */
private class BoundedInputStream(input: InputStream, private val limit: Int) : FilterInputStream(input) {
    private var total = 0L

    private fun count(read: Int): Int {
        if (read > 0) {
            total += read
            if (total > limit) throw SizeLimitExceeded()
        }
        return read
    }

    override fun read(): Int = super.read().also { if (it >= 0) count(1) }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int = count(super.read(buffer, offset, length))
}
