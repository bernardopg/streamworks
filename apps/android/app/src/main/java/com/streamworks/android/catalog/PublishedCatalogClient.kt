package com.streamworks.android.catalog

import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.data.cancellationAware
import com.streamworks.android.data.withCancellableResponse
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.decodeFromStream
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.URI
import java.net.UnknownHostException
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.util.UUID
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException

/**
 * T3-REPO: download e validação do catálogo publicado (v3 incremental ou v2), sem Android.
 *
 * Extraído do [CatalogRepository] para ser testado na JVM com MockWebServer:
 * limites de bytes/chunks, SHA-256 por chunk, ETag/304, prefixo de path do
 * gateway e recusa de 401/403 sem fallback silencioso. O repositório continua
 * dono do cache em disco, do progresso e da escolha entre publicado e fontes.
 */
internal class PublishedCatalogClient(
    httpClient: OkHttpClient,
    filesDir: File,
    private val baseUrl: () -> String,
    private val bearerToken: (String) -> String,
    private val currentSnapshot: () -> CatalogSnapshot?,
    private val onProgress: (SyncProgress) -> Unit,
    private val userAgent: String = DEFAULT_USER_AGENT,
    connectTimeoutMs: Long = CONNECT_TIMEOUT_MS,
    readTimeoutMs: Long = READ_TIMEOUT_MS,
    private val totalDeadlineMs: Long = TOTAL_DEADLINE_MS,
    /** ATV-14: país do recorte pedido ao servidor (`BR`); vazio pede tudo. */
    private val countryScope: () -> String = { "" },
) {
    // ATV-07: servidor fora do ar não pode prender a sincronização. Conexão e
    // leitura curtas acusam o servidor mudo em segundos; o teto total só corta
    // download que se arrasta, porque o catálogo inteiro pode ser grande.
    private val httpClient: OkHttpClient = httpClient.newBuilder()
        .connectTimeout(connectTimeoutMs, TimeUnit.MILLISECONDS)
        .readTimeout(readTimeoutMs, TimeUnit.MILLISECONDS)
        .build()
    private val json = Json { ignoreUnknownKeys = true }
    // Mesmo diretório para os dois contratos: o hash identifica os bytes.
    private val chunkCacheDir = File(filesDir, "catalog-v2-chunks")
    private val manifestEtagPath = File(filesDir, "catalog-v2-manifest.etag")

    /** Por que a última [fetch] com servidor configurado não trouxe catálogo. */
    @Volatile
    var lastFailure: String? = null
        private set

    @Volatile
    private var lastError: Throwable? = null

    private var pendingParts: Set<String>? = null

    /**
     * ATV-14: a última [fetch] pediu um recorte por país e o servidor entregou
     * o catálogo inteiro, e por quê. O app segue com o catálogo completo e a
     * tela avisa; não há nova tentativa.
     */
    @Volatile
    var scopeFallback: ScopeFallback = ScopeFallback.NONE
        private set

    val scopeIgnoredByServer: Boolean
        get() = scopeFallback != ScopeFallback.NONE

    /** O manifesto do recorte respondeu 404 `country_not_available`. */
    @Volatile
    private var countryNotAvailable = false

    /** Busca somente um snapshot completo e limitado; qualquer falha preserva o fallback. */
    suspend fun fetch(): CatalogSnapshot? {
        lastFailure = null
        lastError = null
        pendingParts = null
        countryNotAvailable = false
        if (baseUrl().isBlank()) return null
        val scope = normalizedScope()
        var finished = false
        val snapshot = withTimeoutOrNull(totalDeadlineMs) {
            val result = cancellationAware {
                try {
                    fetchV3(scope, conditional = true)
                } catch (_: PartExpired) {
                    // Uma publicação entre pedidos pode ter retirado a parte.
                    try {
                        fetchV3(scope, conditional = false)
                    } catch (_: V3Unavailable) {
                        throw IOException("manifesto v3 expirou durante a atualização")
                    }
                }
            }.getOrElse {
                when (it) {
                    is CatalogAuthenticationException -> throw it
                    // Servidor sem v3, ou com um v3 que não confere: o v2 do mesmo
                    // servidor ainda serve. Queda de rede não repete o pedido.
                    is V3Unavailable, is IllegalArgumentException -> {
                        if (it is IllegalArgumentException) {
                            DiagnosticsLogger.logError("catalog", "published_snapshot_v3_invalid", it)
                        }
                        fetchPublishedSnapshotV2(scope)
                            ?: if (countryNotAvailable) fetchPublishedSnapshotV2(scope, urlScope = "") else null
                    }
                    else -> {
                        lastError = it
                        DiagnosticsLogger.logError("catalog", "published_snapshot_v3_failed", it)
                        null
                    }
                }
            }
            finished = true
            result
        }
        if (snapshot == null) {
            lastFailure = if (finished) serverFailureMessage(lastError) else serverFailureMessage(null, timedOut = true)
            DiagnosticsLogger.log(
                "catalog",
                "published_snapshot_failed",
                mapOf("endpoint_host" to safeHost(baseUrl()), "timed_out" to (!finished).toString()),
            )
        } else {
            scopeFallback = when {
                scope.isBlank() || snapshot.scope == scope -> ScopeFallback.NONE
                countryNotAvailable -> ScopeFallback.COUNTRY_WITHOUT_CHANNELS
                else -> ScopeFallback.SERVER_WITHOUT_SCOPE
            }
            if (scopeFallback != ScopeFallback.NONE) {
                DiagnosticsLogger.log(
                    "catalog",
                    "country_scope_ignored",
                    mapOf("scope" to scope, "reason" to scopeFallback.name),
                )
            }
        }
        return snapshot
    }

    /** Duas letras ASCII em maiúsculas; qualquer outra coisa pede o catálogo inteiro. */
    private fun normalizedScope(): String {
        val raw = countryScope().trim()
        return if (SCOPE_PATTERN.matches(raw)) raw.uppercase(java.util.Locale.ROOT) else ""
    }

    private fun requestBuilder(server: String, url: String, correlationId: String): Request.Builder {
        val builder = Request.Builder()
            .url(url)
            .header("User-Agent", userAgent)
            .header("Accept", "application/json")
            .header("X-Streamworks-Correlation-ID", correlationId)
        com.streamworks.android.data.validatedHttpToken(bearerToken(server)).takeIf { it.isNotBlank() }?.let {
            builder.header("Authorization", "Bearer $it")
        }
        return builder
    }

    /** Snapshot completo do servidor em memória; o recorte da tela inicial não conta. */
    private fun fullPublishedSnapshot(): CatalogSnapshot? =
        currentSnapshot()?.takeIf { it.origin == "published" && !it.partial }

    /**
     * ETag guardado e o run que ele descreve (ATV-15), para o escopo [scope].
     *
     * O arquivo tem o ETag na primeira linha e o run na segunda. Arquivo de
     * versão anterior, só com o ETag, não confere com run nenhum: custa uma
     * sincronização completa e passa a ter as duas linhas.
     *
     * ATV-14: a terceira linha é o escopo pedido quando o ETag foi gravado e
     * a quarta, o que o servidor entregou (arquivo de duas linhas vale como
     * "todos os países" nas duas). ETag de outro escopo nunca é enviado: o
     * arquivo sai e a sincronização é completa.
     */
    private fun storedEtag(scope: String): StoredEtag? {
        val lines = runCatching { manifestEtagPath.readLines() }.getOrNull() ?: return null
        val etag = lines.getOrNull(0)?.trim().orEmpty()
        val runId = lines.getOrNull(1)?.trim().orEmpty()
        val requested = lines.getOrNull(2)?.trim().orEmpty()
        val delivered = lines.getOrNull(3)?.trim().orEmpty()
        if (requested != scope) {
            manifestEtagPath.delete()
            DiagnosticsLogger.log("catalog", "manifest_etag_scope_changed", mapOf("scope" to scope))
            return null
        }
        return if (etag.isBlank() || runId.isBlank()) null else StoredEtag(etag, runId, delivered)
    }

    /** ETag do manifesto, o run e o escopo entregue que ele descreve. */
    private data class StoredEtag(val etag: String, val runId: String, val deliveredScope: String) {
        fun describes(snapshot: CatalogSnapshot?): Boolean =
            snapshot != null && snapshot.v3Etag.isEmpty() && snapshot.runId == runId && snapshot.scope == deliveredScope
    }

    @OptIn(kotlinx.serialization.ExperimentalSerializationApi::class)
    private suspend fun fetchPublishedSnapshotV2(
        scope: String,
        /** País que vai na URL; difere de [scope] só quando o servidor não tem canais dele. */
        urlScope: String = scope,
        conditional: Boolean = true,
    ): CatalogSnapshot? {
        val base = baseUrl().trimEnd('/')
        val manifestUrl = "$base/api/catalog-v2/manifest" + if (urlScope.isBlank()) "" else "?country=$urlScope"
        val correlationId = UUID.randomUUID().toString()
        var retryWithoutEtag = false
        val result = cancellationAware {
            val builder = requestBuilder(base, manifestUrl, correlationId)
            // O ETag só vale junto do snapshot que ele descreve. Sem snapshot
            // completo em memória (cache local ilegível, só o recorte da tela
            // inicial) o 304 não teria o que devolver.
            val sent = storedEtag(scope)?.takeIf { conditional && it.describes(fullPublishedSnapshot()) }
            sent?.let { builder.header("If-None-Match", it.etag) }
            httpClient.withCancellableResponse(builder.build()) responseBlock@{ response ->
                if (response.code in setOf(401, 403)) throw CatalogAuthenticationException()
                if (response.code == 304) {
                    if (sent == null) throw IOException("manifesto v2 respondeu 304 sem If-None-Match")
                    // O 304 fala do run do ETag enviado: só serve se o
                    // snapshot em memória ainda for desse run.
                    val current = fullPublishedSnapshot()
                    if (sent.describes(current)) return@responseBlock current
                    // O snapshot mudou entre o pedido e a resposta: refaz uma
                    // vez sem o cabeçalho em vez de desistir do v2.
                    retryWithoutEtag = true
                    return@responseBlock null
                }
                // ATV-14: só o 404 que diz `country_not_available` leva ao
                // catálogo inteiro pelo v2. Outro 404 preserva o cache.
                if (response.code == 404 && urlScope.isNotBlank() && isCountryNotAvailable(response)) {
                    countryNotAvailable = true
                    return@responseBlock null
                }
                if (!response.isSuccessful) throw IOException("manifesto v2 respondeu HTTP ${response.code}")
                val raw = response.body.byteStream().use {
                    it.readAtMost(V2_MANIFEST_MAX_BYTES, "manifesto v2")
                }
                val manifest = json.decodeFromString<CatalogV2Manifest>(raw.toString(Charsets.UTF_8))
                require(manifest.ok && manifest.contract == V2_MANIFEST_CONTRACT) {
                    "contrato de manifesto v2 incompatível"
                }
                require(manifest.run_id.isNotBlank() && manifest.chunks.isNotEmpty()) {
                    "manifesto v2 incompleto"
                }
                // O run entra no path dos chunks: `../x` sairia de `chunks/`.
                require(RUN_ID_PATTERN.matches(manifest.run_id) && ".." !in manifest.run_id) {
                    "run_id de manifesto v2 inválido"
                }
                // ATV-14: o manifesto diz qual recorte é. Sem o campo, o
                // servidor é anterior ao recorte e entregou o catálogo
                // inteiro, que é aceito como tal; outro país, ou recorte que
                // ninguém pediu, é recusado.
                require(manifest.country.isEmpty() || manifest.country == urlScope) {
                    "manifesto v2 de outro escopo de país"
                }
                require(manifest.chunks.size <= V2_MAX_CHUNKS) { "manifesto v2 excede limite de chunks" }
                val totalDeclared = manifest.chunks.sumOf { it.bytes }
                require(totalDeclared in 1..PUBLISHED_SNAPSHOT_MAX_BYTES.toLong()) {
                    "catálogo v2 excede 64 MiB"
                }
                chunkCacheDir.mkdirs()
                val groups = linkedMapOf<String, MutableList<ChannelGroup>>()
                val brands = linkedMapOf<String, List<Brand>>()
                onProgress(SyncProgress(
                    phase = SyncPhase.FETCHING,
                    total = manifest.chunks.size,
                ))
                manifest.chunks.sortedWith(compareBy({ it.category }, { it.page })).forEachIndexed {
                        index, descriptor ->
                    require(descriptor.bytes in 1..V2_CHUNK_MAX_BYTES.toLong()) {
                        "chunk v2 excede limite"
                    }
                    val chunkFile = validatedChunkFile(
                        base, chunkUri(URI(base), manifest.run_id, descriptor.path).toString(),
                        descriptor.sha256, descriptor.bytes, correlationId,
                    )
                    // Streaming: o pedaço tem até 8 MiB, e lê-lo como String
                    // dobrava isso em UTF-16 por cima do catálogo já na tela.
                    // Na caixa de 1 GB (heap de 192 MB) isso deu OutOfMemoryError
                    // na primeira sincronização de 42 mil canais (2026-12-05).
                    val chunk = chunkFile.inputStream().buffered().use {
                        json.decodeFromStream<CatalogV2Chunk>(it)
                    }
                    require(
                        chunk.contract == V2_CHUNK_CONTRACT &&
                            chunk.run_id == manifest.run_id &&
                            chunk.category == descriptor.category &&
                            chunk.page == descriptor.page
                    ) { "chunk v2 não corresponde ao manifesto" }
                    groups.getOrPut(chunk.category) { mutableListOf() }.addAll(chunk.groups)
                    if (chunk.page == 0) brands[chunk.category] = chunk.brands
                    onProgress(SyncProgress(
                        phase = SyncPhase.FETCHING,
                        total = manifest.chunks.size,
                        done = index + 1,
                        ok = index + 1,
                    ))
                }
                require(manifest.snapshot.channelCount > 0 && groups.values.any { it.isNotEmpty() }) {
                    "catálogo v2 vazio"
                }
                // Só aqui, com todos os chunks do manifesto novo conferidos:
                // se a sincronização para no meio, os do run anterior ficam.
                pruneChunkCache(manifest.chunks.map { it.sha256 }.toSet())
                // ETag e run na mesma gravação; sem ETag na resposta, o
                // antigo sai para não ser enviado a outro run. Falha de disco
                // aqui não derruba um catálogo que já foi conferido.
                val newEtag = response.header("ETag")?.trim().orEmpty()
                runCatching {
                    if (newEtag.isNotBlank()) {
                        // Sem recorte o arquivo continua com as duas linhas da ATV-15.
                        val scopeLines = if (scope.isEmpty() && manifest.country.isEmpty()) {
                            ""
                        } else {
                            "$scope\n${manifest.country}\n"
                        }
                        manifestEtagPath.writeText("$newEtag\n${manifest.run_id}\n$scopeLines")
                    } else {
                        manifestEtagPath.delete()
                    }
                }.onFailure {
                    manifestEtagPath.delete()
                    DiagnosticsLogger.logError("catalog", "manifest_etag_write_failed", it)
                }
                CatalogSnapshot(
                    builtAt = manifest.snapshot.builtAt,
                    sourceCount = manifest.snapshot.sourceCount,
                    channelCount = manifest.snapshot.channelCount,
                    categories = manifest.snapshot.categories,
                    groupsByCategory = groups,
                    brandsByCategory = brands,
                    runId = manifest.run_id,
                    origin = "published",
                    scope = manifest.country,
                )
            }
        }.getOrElse {
            if (it is CatalogAuthenticationException) throw it
            lastError = it
            DiagnosticsLogger.logError(
                "catalog",
                "published_snapshot_v2_unavailable",
                it,
                mapOf("endpoint_host" to safeHost(base), "correlation_id" to correlationId),
            )
            null
        }
        if (!retryWithoutEtag) return result
        DiagnosticsLogger.log(
            "catalog",
            "manifest_etag_dropped",
            mapOf("endpoint_host" to safeHost(base), "correlation_id" to correlationId),
        )
        manifestEtagPath.delete()
        return fetchPublishedSnapshotV2(scope, urlScope, conditional = false)
    }

    private fun isCountryNotAvailable(response: okhttp3.Response): Boolean = runCatching {
        val raw = response.body.byteStream().use { it.readAtMost(ERROR_BODY_MAX_BYTES, "erro do manifesto v2") }
        json.decodeFromString<CatalogV2Error>(raw.toString(Charsets.UTF_8)).error == COUNTRY_NOT_AVAILABLE
    }.getOrDefault(false)

    private class PartExpired : IOException()
    private class V3Unavailable : IOException()

    private suspend fun fetchV3(scope: String, conditional: Boolean): CatalogSnapshot {
        val server = baseUrl().trimEnd('/')
        val base = "$server/api/catalog-v3"
        val query = if (scope.isEmpty()) "" else "?country=$scope"
        val correlation = UUID.randomUUID().toString()
        val current = fullPublishedSnapshot()?.takeIf {
            conditional && it.scope == scope && it.v3Etag.isNotBlank()
        }
        val request = requestBuilder(server, "$base/manifest$query", correlation)
        current?.let { request.header("If-None-Match", it.v3Etag) }
        val responseData = httpClient.withCancellableResponse(request.build()) { response ->
            when (response.code) {
                401, 403 -> throw CatalogAuthenticationException()
                404 -> throw V3Unavailable()
                304 -> return@withCancellableResponse null
                200 -> Unit
                else -> throw IOException("manifesto v3 respondeu HTTP ${response.code}")
            }
            val raw = response.body.byteStream().use { it.readAtMost(V2_MANIFEST_MAX_BYTES, "manifesto v3") }
            val obj = json.parseToJsonElement(raw.toString(Charsets.UTF_8))
            if (obj !is JsonObject || obj["contract"] != JsonPrimitive("streamworks_catalog_v3")) {
                throw V3Unavailable()
            }
            json.decodeFromJsonElement(V3Manifest.serializer(), obj) to response.header("ETag").orEmpty()
        }
        if (responseData == null) {
            requireNotNull(current)
            return if (current === fullPublishedSnapshot()) current else fetchV3(scope, conditional = false)
        }
        val (manifest, etag) = responseData
        manifest.validate(scope)
        val catalog = V3Catalog(manifest)
        chunkCacheDir.mkdirs()
        val total = manifest.parts.size
        onProgress(SyncProgress(SyncPhase.FETCHING, total = total))
        manifest.parts.forEachIndexed { index, part ->
            // O OkHttp negocia gzip e entrega o fluxo descomprimido ao verificador.
            val file = validatedChunkFile(
                server, "$base/parts/${part.sha256}$query", part.sha256, part.bytes, correlation, v3 = true,
            )
            catalog.append(json, file, part)
            onProgress(SyncProgress(SyncPhase.FETCHING, total = total, done = index + 1, ok = index + 1))
        }
        return catalog.snapshot(etag).also { pendingParts = manifest.parts.map { it.sha256 }.toSet() }
    }

    /** O repositório confirma a troca do catálogo antes de liberar a geração anterior. */
    fun committed() {
        pendingParts?.let {
            manifestEtagPath.delete()
            pruneChunkCache(it)
            pendingParts = null
        }
    }

    private suspend fun validatedChunkFile(
        server: String,
        url: String,
        hash: String,
        bytes: Long,
        correlationId: String,
        v3: Boolean = false,
    ): File {
        require(hash.matches(Regex("[0-9a-f]{64}"))) { "hash de chunk inválido" }
        val cached = File(chunkCacheDir, "${hash}.json")
        if (cached.isFile && cached.length() == bytes && sha256(cached) == hash) {
            cached.setLastModified(System.currentTimeMillis())
            return cached
        }
        val temp = File(chunkCacheDir, ".${hash}.${UUID.randomUUID()}.tmp")
        try {
            httpClient.withCancellableResponse(requestBuilder(server, url, correlationId).build()) { response ->
                if (response.code in setOf(401, 403)) throw CatalogAuthenticationException()
                if (v3 && response.code == 404) throw PartExpired()
                if (!response.isSuccessful) throw IOException("parte respondeu HTTP ${response.code}")
                response.body.byteStream().use { input ->
                    temp.outputStream().buffered().use { output ->
                        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                        var total = 0L
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            total += count
                            require(total <= bytes && total <= V2_CHUNK_MAX_BYTES) {
                                "parte excede tamanho declarado"
                            }
                            output.write(buffer, 0, count)
                        }
                    }
                }
            }
            require(temp.length() == bytes) { "parte truncada" }
            require(sha256(temp) == hash) { "hash de parte incorreto" }
            if (!temp.renameTo(cached)) throw IOException("não foi possível promover parte")
            return cached
        } finally {
            temp.delete()
        }
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    /**
     * Poda por run (ATV-15): ficam só os chunks do manifesto que acabou de
     * fechar. O corpo do chunk leva o `run_id`, então o hash muda a cada run
     * e os antigos nunca voltam a servir; o limite anterior, por contagem de
     * arquivos, deixou 113 MB para um catálogo de ~40 MB na caixa de 1 GB.
     * Temporário de sincronização interrompida (processo morto) sai junto:
     * o repositório roda uma sincronização por vez, então todo `.tmp` que
     * sobra aqui é órfão. Só arquivos `.json` e `.tmp` do próprio diretório.
     */
    private fun pruneChunkCache(active: Set<String>) {
        var removed = 0
        var freed = 0L
        chunkCacheDir.listFiles().orEmpty().forEach { file ->
            val stale = file.isFile && when (file.extension) {
                "json" -> file.nameWithoutExtension !in active
                "tmp" -> true
                else -> false
            }
            if (!stale) return@forEach
            val bytes = file.length()
            if (file.delete()) {
                removed += 1
                freed += bytes
            }
        }
        if (removed > 0) {
            DiagnosticsLogger.log(
                "catalog",
                "chunk_cache_pruned",
                mapOf("files" to removed.toString(), "bytes" to freed.toString()),
            )
        }
    }

    /** Lê no máximo [limit] bytes e recusa respostas truncadas. */
    private fun java.io.InputStream.readAtMost(limit: Int, label: String): ByteArray {
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
        var total = 0
        while (true) {
            val read = read(buffer)
            if (read < 0) break
            total += read
            require(total <= limit) { "$label excede limite de bytes" }
            output.write(buffer, 0, read)
        }
        return output.toByteArray()
    }

    private fun safeHost(url: String): String =
        runCatching { URI(url).host.orEmpty() }.getOrElse { "" }

    internal companion object {
        const val CONNECT_TIMEOUT_MS = 8_000L
        const val READ_TIMEOUT_MS = 12_000L
        const val TOTAL_DEADLINE_MS = 180_000L

        /** Falha de rede até o host (e não resposta ruim dele). */
        fun isUnreachable(error: Throwable?): Boolean = when (error) {
            is UnknownHostException, is ConnectException, is NoRouteToHostException -> true
            // SocketTimeoutException é subclasse; o cancelamento de chamada também.
            is InterruptedIOException -> true
            else -> false
        }

        /** Mensagem curta para a tela, sem URL, host ou token. */
        fun serverFailureMessage(error: Throwable?, timedOut: Boolean = false): String = when {
            timedOut -> "O servidor não terminou de responder a tempo."
            error is UnknownHostException -> "Endereço do servidor não encontrado."
            error is ConnectException || error is NoRouteToHostException -> "O servidor recusou a conexão ou está fora do ar."
            error is InterruptedIOException -> "O servidor não respondeu a tempo."
            error is CatalogSizeLimitException -> "O catálogo do servidor passa do limite de tamanho do app."
            error is SSLException || error?.cause is CertificateException ->
                "Certificado do servidor recusado. No Android 7, confira se ele é da Let's Encrypt ou de outra autoridade conhecida."
            else -> "Servidor indisponível."
        }

        /**
         * Falha de um pedido avulso (Cinema, addons, guia, favoritos). A de rede
         * vinha do sistema em inglês e com o endereço do servidor.
         */
        fun requestFailureMessage(error: Throwable, fallback: String): String =
            if (isUnreachable(error) || error is SSLException) serverFailureMessage(error) else error.message ?: fallback

        const val DEFAULT_USER_AGENT =
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

        /**
         * Resolve o chunk preservando o prefixo de path do endpoint.
         *
         * O manifesto declara `path` a partir da raiz do Control Room
         * (`/api/catalog-v2/chunks/...`). Quando o endpoint público vive atrás
         * de um prefixo — o Caddy do droplet expõe o contrato de leitura em
         * `/catalog` — `URI.resolve` descartaria esse prefixo e o chunk
         * responderia 404. O prefixo entra de volta aqui e a checagem de origem
         * passa a exigi-lo, para que um manifesto adulterado continue sem
         * conseguir apontar para fora do Control Room.
         */
        fun chunkUri(baseUri: URI, runId: String, path: String): URI {
            val prefix = baseUri.path.orEmpty().trimEnd('/')
            val resolved = baseUri.resolve(if (path.startsWith("/")) prefix + path else path)
            require(
                resolved.scheme == baseUri.scheme && resolved.host == baseUri.host &&
                    resolved.port == baseUri.port &&
                    resolved.path.startsWith("$prefix/api/catalog-v2/chunks/$runId/")
            ) { "URL de chunk fora do Control Room" }
            return resolved
        }

        const val PUBLISHED_SNAPSHOT_CONTRACT = "streamworks_catalog_snapshot_v1"
        const val V2_MANIFEST_CONTRACT = "streamworks_catalog_manifest_v2"
        const val V2_CHUNK_CONTRACT = "streamworks_catalog_chunk_v2"
        const val PUBLISHED_SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024
        const val V2_MANIFEST_MAX_BYTES = 1024 * 1024
        const val V2_CHUNK_MAX_BYTES = 8 * 1024 * 1024
        const val V2_MAX_CHUNKS = 512

        const val COUNTRY_NOT_AVAILABLE = "country_not_available"
        const val ERROR_BODY_MAX_BYTES = 4_096

        /** País do recorte: duas letras ASCII, como o servidor aceita. */
        val SCOPE_PATTERN = Regex("^[A-Za-z]{2}$")

        /** Um segmento de path só, sem `/`, `%` nem `..`. */
        val RUN_ID_PATTERN = Regex("^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    }
}

/** 401/403 do catálogo: o repositório não cai em fallback silencioso. */
internal class CatalogAuthenticationException : IOException("credencial de catálogo recusada")

/** Resposta do catálogo acima do limite de bytes do app; nada dela é aproveitado. */
internal class CatalogSizeLimitException(label: String) : IOException("$label excede limite de bytes")
