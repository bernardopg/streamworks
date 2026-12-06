package com.streamworks.android.catalog

import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.data.cancellationAware
import com.streamworks.android.data.withCancellableResponse
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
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
 * T3-REPO: download e validação do catálogo publicado (v2 em chunks com
 * fallback v1), sem dependência do framework Android.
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
    private val bearerToken: () -> String,
    private val currentSnapshot: () -> CatalogSnapshot?,
    private val onProgress: (SyncProgress) -> Unit,
    private val userAgent: String = DEFAULT_USER_AGENT,
    connectTimeoutMs: Long = CONNECT_TIMEOUT_MS,
    readTimeoutMs: Long = READ_TIMEOUT_MS,
    private val totalDeadlineMs: Long = TOTAL_DEADLINE_MS,
) {
    // ATV-07: servidor fora do ar não pode prender a sincronização. Conexão e
    // leitura curtas acusam o servidor mudo em segundos; o teto total só corta
    // download que se arrasta, porque o catálogo inteiro pode ser grande.
    private val httpClient: OkHttpClient = httpClient.newBuilder()
        .connectTimeout(connectTimeoutMs, TimeUnit.MILLISECONDS)
        .readTimeout(readTimeoutMs, TimeUnit.MILLISECONDS)
        .build()
    private val json = Json { ignoreUnknownKeys = true }
    private val chunkCacheDir = File(filesDir, "catalog-v2-chunks")
    private val manifestEtagPath = File(filesDir, "catalog-v2-manifest.etag")

    /** Por que a última [fetch] com servidor configurado não trouxe catálogo. */
    @Volatile
    var lastFailure: String? = null
        private set

    @Volatile
    private var lastError: Throwable? = null

    /** Busca somente um snapshot completo e limitado; qualquer falha preserva o fallback. */
    suspend fun fetch(): CatalogSnapshot? {
        lastFailure = null
        lastError = null
        if (baseUrl().isBlank()) return null
        var finished = false
        val snapshot = withTimeoutOrNull(totalDeadlineMs) {
            val v2 = fetchPublishedSnapshotV2()
            // Sem rede até o servidor, o v1 no mesmo host só dobraria a espera.
            val result = v2 ?: if (isUnreachable(lastError)) null else fetchPublishedSnapshotV1()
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
        }
        return snapshot
    }

    private fun requestBuilder(url: String, correlationId: String): Request.Builder {
        val builder = Request.Builder()
            .url(url)
            .header("User-Agent", userAgent)
            .header("Accept", "application/json")
            .header("X-Streamworks-Correlation-ID", correlationId)
        com.streamworks.android.data.validatedHttpToken(bearerToken()).takeIf { it.isNotBlank() }?.let {
            builder.header("Authorization", "Bearer $it")
        }
        return builder
    }

    @OptIn(kotlinx.serialization.ExperimentalSerializationApi::class)
    private suspend fun fetchPublishedSnapshotV2(): CatalogSnapshot? {
        val base = baseUrl().trimEnd('/')
        val manifestUrl = "$base/api/catalog-v2/manifest"
        val correlationId = UUID.randomUUID().toString()
        return cancellationAware {
            val builder = requestBuilder(manifestUrl, correlationId)
            manifestEtagPath.takeIf { it.isFile }?.readText()?.trim()?.takeIf { it.isNotBlank() }
                ?.let { builder.header("If-None-Match", it) }
            httpClient.withCancellableResponse(builder.build()) responseBlock@{ response ->
                if (response.code in setOf(401, 403)) throw CatalogAuthenticationException()
                if (response.code == 304) {
                    return@responseBlock currentSnapshot()?.takeIf { it.origin == "published" && !it.partial }
                }
                if (response.code in setOf(404, 406, 501, 503)) return@responseBlock null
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
                    val chunkFile = validatedChunkFile(base, manifest.run_id, descriptor, correlationId)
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
                response.header("ETag")?.let { manifestEtagPath.writeText(it) }
                pruneChunkCache(manifest.chunks.map { it.sha256 }.toSet())
                CatalogSnapshot(
                    builtAt = manifest.snapshot.builtAt,
                    sourceCount = manifest.snapshot.sourceCount,
                    channelCount = manifest.snapshot.channelCount,
                    categories = manifest.snapshot.categories,
                    groupsByCategory = groups,
                    brandsByCategory = brands,
                    runId = manifest.run_id,
                    origin = "published",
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
    }

    /**
     * Resolve o chunk preservando o prefixo de path do endpoint.
     *
     * O manifesto declara `path` a partir da raiz do Control Room
     * (`/api/catalog-v2/chunks/...`). Quando o endpoint público vive atrás de um
     * prefixo — o Caddy do droplet expõe o contrato de leitura em `/catalog` —
     * `URI.resolve` descartaria esse prefixo e o chunk responderia 404. O
     * prefixo entra de volta aqui e a checagem de origem passa a exigi-lo, para
     * que um manifesto adulterado continue sem conseguir apontar para fora.
     */
    private suspend fun validatedChunkFile(
        base: String,
        runId: String,
        descriptor: CatalogV2ChunkDescriptor,
        correlationId: String,
    ): File {
        require(descriptor.sha256.matches(Regex("[0-9a-f]{64}"))) { "hash de chunk inválido" }
        val cached = File(chunkCacheDir, "${descriptor.sha256}.json")
        if (cached.isFile && cached.length() == descriptor.bytes && sha256(cached) == descriptor.sha256) {
            cached.setLastModified(System.currentTimeMillis())
            return cached
        }
        val baseUri = URI(base)
        val resolved = chunkUri(baseUri, runId, descriptor.path)
        val temp = File(chunkCacheDir, ".${descriptor.sha256}.${UUID.randomUUID()}.tmp")
        try {
            httpClient.withCancellableResponse(requestBuilder(resolved.toString(), correlationId).build()) { response ->
                if (response.code in setOf(401, 403)) throw CatalogAuthenticationException()
                if (!response.isSuccessful) throw IOException("chunk v2 respondeu HTTP ${response.code}")
                response.body.byteStream().use { input ->
                    temp.outputStream().buffered().use { output ->
                        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                        var total = 0L
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            total += count
                            require(total <= descriptor.bytes && total <= V2_CHUNK_MAX_BYTES) {
                                "chunk v2 excede tamanho declarado"
                            }
                            output.write(buffer, 0, count)
                        }
                    }
                }
            }
            require(temp.length() == descriptor.bytes) { "chunk v2 truncado" }
            require(sha256(temp) == descriptor.sha256) { "hash de chunk v2 incorreto" }
            if (!temp.renameTo(cached)) throw IOException("não foi possível promover chunk v2")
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

    private fun pruneChunkCache(active: Set<String>) {
        chunkCacheDir.listFiles { file -> file.extension == "json" }
            .orEmpty()
            .sortedByDescending { it.lastModified() }
            .drop(V2_CACHE_MAX_FILES)
            .filterNot { it.nameWithoutExtension in active }
            .forEach { it.delete() }
    }

    internal suspend fun fetchPublishedSnapshotV1(): CatalogSnapshot? {
        if (baseUrl().isBlank()) return null
        val endpoint = runCatching {
            val base = URI(baseUrl())
            require(base.scheme in setOf("http", "https")) { "esquema não suportado" }
            require(!base.host.isNullOrBlank()) { "host ausente" }
            baseUrl().trimEnd('/') + "/api/catalog-snapshot"
        }.getOrElse {
            DiagnosticsLogger.logError("catalog", "published_snapshot_url_invalid", it)
            return null
        }
        onProgress(SyncProgress(phase = SyncPhase.FETCHING, total = 1))
        val correlationId = UUID.randomUUID().toString()
        return cancellationAware {
            val request = requestBuilder(endpoint, correlationId).build()
            httpClient.withCancellableResponse(request) { response ->
                if (response.code in setOf(401, 403)) {
                    throw CatalogAuthenticationException()
                }
                if (!response.isSuccessful) {
                    throw IOException("snapshot publicado respondeu HTTP ${response.code}")
                }
                val declared = response.body.contentLength()
                require(declared <= PUBLISHED_SNAPSHOT_MAX_BYTES) { "snapshot publicado excede 64 MiB" }
                val body = response.body.byteStream().use { input ->
                    input.readAtMost(PUBLISHED_SNAPSHOT_MAX_BYTES, "snapshot publicado")
                }
                val envelope = json.decodeFromString<PublishedCatalogEnvelope>(body.toString(Charsets.UTF_8))
                require(envelope.ok) { "snapshot publicado recusado pelo servidor" }
                require(envelope.contract == PUBLISHED_SNAPSHOT_CONTRACT) { "contrato de snapshot incompatível" }
                require(envelope.run_id.isNotBlank()) { "run_id ausente no snapshot publicado" }
                val snapshot = requireNotNull(envelope.snapshot) { "snapshot publicado ausente" }
                require(snapshot.channelCount > 0 && snapshot.categories.isNotEmpty()) {
                    "snapshot publicado vazio"
                }
                require(snapshot.groupsByCategory.isNotEmpty()) { "grupos ausentes no snapshot publicado" }
                snapshot.copy(runId = envelope.run_id, origin = "published")
            }
        }.getOrElse {
            if (it is CatalogAuthenticationException) throw it
            lastError = it
            DiagnosticsLogger.logError(
                "catalog",
                "published_snapshot_unavailable",
                it,
                mapOf("endpoint_host" to safeHost(baseUrl())),
            )
            null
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
            error is SSLException || error?.cause is CertificateException ->
                "Certificado do servidor recusado. No Android 7, confira se ele é da Let's Encrypt ou de outra autoridade conhecida."
            else -> "Servidor indisponível."
        }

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
        const val V2_CACHE_MAX_FILES = 256
    }
}

/** 401/403 do catálogo: o repositório não cai em fallback silencioso. */
internal class CatalogAuthenticationException : IOException("credencial de catálogo recusada")
