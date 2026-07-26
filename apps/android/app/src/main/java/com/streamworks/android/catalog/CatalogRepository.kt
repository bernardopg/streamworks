package com.streamworks.android.catalog

import android.app.ActivityManager
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.util.Base64
import android.util.AtomicFile
import com.streamworks.android.data.ControlRoomEndpoint
import com.streamworks.android.data.DiagnosticsLogger
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.async
import kotlinx.serialization.json.Json
import kotlin.coroutines.resume
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.URI
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * Repositório local-first do catálogo. Quando configurado, consome primeiro o
 * snapshot completo e atômico publicado pelo Control Room. Se o Hub estiver
 * indisponível ou a resposta não cumprir o contrato, permanece standalone:
 * baixa as fontes M3U embarcadas, parseia, normaliza, agrupa e categoriza.
 *
 * Resultado é cacheado em filesDir/catalog.json para abertura offline.
 */
class CatalogRepository(private val context: Context) {

    private val json = Json { ignoreUnknownKeys = true }
    private val cachePath = File(context.filesDir, "catalog.json")
    private val cacheFile = AtomicFile(cachePath)
    private val syncMutex = Mutex()
    private val endpoint = ControlRoomEndpoint(context)

    /**
     * M2-ENDPOINT: a URL vem da configuração em runtime, não mais de
     * `BuildConfig`. Lida a cada uso porque o usuário pode trocá-la entre duas
     * sincronizações sem reiniciar o app.
     */
    private val publishedCatalogUrl: String
        get() = endpoint.url.value

    /** Configuração do Control Room, para a tela de ajustes. */
    val controlRoom: ControlRoomEndpoint
        get() = endpoint

    private val userAgent =
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .callTimeout(60, TimeUnit.SECONDS)
        .followRedirects(true)
        .followSslRedirects(true)
        .build()

    private val _snapshot = MutableStateFlow<CatalogSnapshot?>(null)
    val snapshot: StateFlow<CatalogSnapshot?> = _snapshot.asStateFlow()

    private val _progress = MutableStateFlow(SyncProgress.idle())
    val progress: StateFlow<SyncProgress> = _progress.asStateFlow()

    private data class SourceLoad(val entries: List<Entry>, val successful: Boolean)

    /** Carrega o snapshot do cache em disco, se existir. Retorna true se carregou. */
    suspend fun loadCached(): Boolean = withContext(Dispatchers.IO) {
        if (!cachePath.exists()) return@withContext false
        runCatching {
            val snap = cacheFile.openRead().bufferedReader().use { reader ->
                json.decodeFromString<CatalogSnapshot>(reader.readText())
            }
            _snapshot.value = snap
            DiagnosticsLogger.log(
                "catalog",
                "cache_loaded",
                mapOf(
                    "sources" to snap.sourceCount.toString(),
                    "channels" to snap.channelCount.toString(),
                    "age_ms" to (System.currentTimeMillis() - snap.builtAt).toString(),
                ),
            )
            true
        }.getOrElse {
            DiagnosticsLogger.logError("catalog", "cache_load_failed", it)
            false
        }
    }

    /**
     * Sincroniza o catálogo: baixa todas as fontes, parseia e reconstrói.
     * Emite progresso via [progress]. Persiste o resultado em disco.
     */
    private fun defaultConcurrency(): Int {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
        val cores = Runtime.getRuntime().availableProcessors()
        val memoryClass = am?.memoryClass ?: 128
        return when {
            am?.isLowRamDevice == true || memoryClass <= 192 -> 3
            memoryClass <= 256 || cores <= 4 -> 4
            else -> minOf(6, maxOf(4, cores / 2))
        }
    }

    suspend fun sync(concurrency: Int? = null): Result<CatalogSnapshot> = syncMutex.withLock {
        withContext(Dispatchers.IO) {
            val effectiveConcurrency = (concurrency ?: defaultConcurrency()).coerceIn(1, 6)
            runCatching {
            fetchPublishedSnapshot()?.let { snap ->
                writeCached(snap)
                _snapshot.value = snap
                _progress.value = SyncProgress(
                    phase = SyncPhase.DONE,
                    total = 1,
                    done = 1,
                    ok = 1,
                )
                DiagnosticsLogger.log(
                    "catalog",
                    "published_snapshot_loaded",
                    mapOf(
                        "run_id" to snap.runId,
                        "channels" to snap.channelCount.toString(),
                        "endpoint_host" to safeHost(publishedCatalogUrl),
                    ),
                )
                return@runCatching snap
            }
            val sources = SourcesLoader.loadSources(context)
            val profiles = SourcesLoader.loadProfiles(context)
            val customFilters = SourcesLoader.loadFilters(context)
            DiagnosticsLogger.log(
                "catalog",
                "sync_started",
                mapOf(
                    "sources" to sources.size.toString(),
                    "profiles" to profiles.size.toString(),
                    "filters" to customFilters.size.toString(),
                    "concurrency" to effectiveConcurrency.toString(),
                ),
            )

            val semaphore = Semaphore(effectiveConcurrency)

            // Logo após o device acordar, o Wi-Fi ainda não validou e o DNS não
            // resolve: sem esperar, todas as fontes falhariam de uma vez. Espera
            // uma rede validada (com teto) e, se ainda assim nenhuma fonte
            // responder, tenta de novo com backoff exponencial.
            var perSourceEntries: List<List<Entry>> = emptyList()
            var okTotal = 0
            var failTotal = 0
            var attempt = 0
            while (true) {
                if (attempt == 0 || okTotal == 0) awaitNetworkValidated(NETWORK_WAIT_MS)
                val doneCount = AtomicInteger(0)
                val okCount = AtomicInteger(0)
                val failCount = AtomicInteger(0)
                _progress.value = SyncProgress(
                    phase = SyncPhase.FETCHING,
                    total = sources.size,
                    done = 0,
                    ok = 0,
                    failed = 0,
                )
                perSourceEntries = coroutineScope {
                    sources.map { spec ->
                        async {
                            val sourceLoad = semaphore.withPermit { fetchAndParse(spec) }
                            val d = doneCount.incrementAndGet()
                            if (sourceLoad.successful) okCount.incrementAndGet() else failCount.incrementAndGet()
                            _progress.value = _progress.value.copy(
                                done = d,
                                ok = okCount.get(),
                                failed = failCount.get(),
                            )
                            sourceLoad.entries
                        }
                    }.map { it.await() }
                }
                okTotal = okCount.get()
                failTotal = failCount.get()
                // Sucesso parcial já basta; só a falha em massa (nenhuma fonte)
                // dispara retry, pois indica rede indisponível, não fontes mortas.
                if (okTotal > 0 || attempt >= SYNC_MAX_RETRIES) break
                attempt++
                val backoffMs = SYNC_BACKOFF_BASE_MS shl (attempt - 1)
                DiagnosticsLogger.log(
                    "catalog",
                    "sync_retry",
                    mapOf(
                        "attempt" to attempt.toString(),
                        "backoff_ms" to backoffMs.toString(),
                        "failed" to failTotal.toString(),
                    ),
                )
                delay(backoffMs)
            }

            check(okTotal > 0) {
                "Nenhuma fonte respondeu com canais. O catálogo em cache foi preservado."
            }
            _progress.value = _progress.value.copy(phase = SyncPhase.BUILDING)

            // Merge + normalize (dedup global por URL).
            val merged = perSourceEntries.flatten()
            val normalized = M3uParser.normalize(merged, customFilters)

            // Canais limpos (espelha ChannelStore.refresh).
            val channels = ArrayList<Channel>(normalized.size)
            val schemes = listOf("http://", "https://")
            for (e in normalized) {
                val url = e.url.trim()
                if (schemes.none { url.startsWith(it, ignoreCase = true) }) continue
                val rawTitle = e.title.ifBlank { e.attrs["tvg-name"].orEmpty() }.ifBlank { "Canal" }.trim()
                if (ChannelGrouping.isGarbageTitle(rawTitle)) continue
                channels.add(
                    Channel(
                        id = ChannelGrouping.channelId(url),
                        title = ChannelGrouping.cleanTitle(rawTitle),
                        url = url,
                        logo = e.attrs["tvg-logo"].orEmpty(),
                        group = e.attrs["group-title"].orEmpty(),
                        source = e.source,
                        quality = ChannelGrouping.detectQuality(rawTitle),
                        tvg_id = e.attrs["tvg-id"].orEmpty(),
                    ),
                )
            }

            check(channels.isNotEmpty()) {
                "Nenhum canal compatível foi carregado. O catálogo em cache foi preservado."
            }
            android.util.Log.i("Streamworks", "merge=${merged.size} normalized=${normalized.size} channels=${channels.size}")
            DiagnosticsLogger.log(
                "catalog",
                "sync_merged",
                mapOf(
                    "merged" to merged.size.toString(),
                    "normalized" to normalized.size.toString(),
                    "channels" to channels.size.toString(),
                ),
            )
            val t0 = System.currentTimeMillis()
            val result = Categorizer.build(channels, profiles)
            android.util.Log.i("Streamworks", "categorize ${System.currentTimeMillis() - t0}ms cats=${result.categories.size}")
            DiagnosticsLogger.log(
                "catalog",
                "categorized",
                mapOf(
                    "duration_ms" to (System.currentTimeMillis() - t0).toString(),
                    "categories" to result.categories.size.toString(),
                ),
            )
            val snap = CatalogSnapshot(
                builtAt = System.currentTimeMillis(),
                sourceCount = sources.size,
                channelCount = result.channelCount,
                categories = result.categories,
                groupsByCategory = result.groupsByCategory,
                brandsByCategory = result.brandsByCategory,
                origin = "embedded",
            )

            writeCached(snap)
            _snapshot.value = snap
            DiagnosticsLogger.log(
                "catalog",
                "sync_finished",
                mapOf(
                    "sources" to sources.size.toString(),
                    "ok" to okTotal.toString(),
                    "failed" to failTotal.toString(),
                    "channels" to snap.channelCount.toString(),
                ),
            )
            _progress.value = SyncProgress(
                phase = SyncPhase.DONE,
                total = sources.size,
                done = sources.size,
                ok = okTotal,
                failed = failTotal,
            )
            snap
            }.onFailure {
                _progress.value = _progress.value.copy(phase = SyncPhase.ERROR, error = it.message)
                DiagnosticsLogger.logError("catalog", "sync_failed", it)
            }
        }
    }

    private fun fetchAndParse(spec: SourceSpec): SourceLoad {
        val (cleanUrl, auth) = extractAuth(spec.url)
        return runCatching {
            val builder = Request.Builder()
                .url(cleanUrl)
                .header("User-Agent", userAgent)
                .header("Accept", "*/*")
            if (auth != null) builder.header("Authorization", auth)
            httpClient.newCall(builder.build()).execute().use { resp ->
                if (!resp.isSuccessful) {
                    DiagnosticsLogger.log(
                        "catalog",
                        "source_failed",
                        mapOf(
                            "source" to spec.name,
                            "group" to spec.group,
                            "status" to resp.code.toString(),
                            "host" to safeHost(cleanUrl),
                        ),
                    )
                    return SourceLoad(emptyList(), successful = false)
                }
                val entries = resp.body?.charStream()?.buffered()?.use { reader ->
                    M3uParser.parseM3u(reader, spec)
                }.orEmpty()
                if (entries.isEmpty()) {
                    DiagnosticsLogger.log(
                        "catalog",
                        "source_empty",
                        mapOf(
                            "source" to spec.name,
                            "group" to spec.group,
                            "host" to safeHost(cleanUrl),
                        ),
                    )
                    return SourceLoad(emptyList(), successful = false)
                }
                DiagnosticsLogger.log(
                    "catalog",
                    "source_loaded",
                    mapOf(
                        "source" to spec.name,
                        "group" to spec.group,
                        "host" to safeHost(cleanUrl),
                        "entries" to entries.size.toString(),
                    ),
                )
                SourceLoad(entries, successful = true)
            }
        }.getOrElse {
            DiagnosticsLogger.logError(
                "catalog",
                "source_exception",
                it,
                mapOf("source" to spec.name, "group" to spec.group, "host" to safeHost(cleanUrl)),
            )
            SourceLoad(emptyList(), successful = false)
        }
    }

    /**
     * Suspende até haver uma rede validada (INTERNET + VALIDATED), com teto de
     * [timeoutMs]. Timeout não é fatal: a tentativa de fetch decide e o retry
     * cobre instabilidade residual. Sem permissão/serviço, retorna de imediato.
     */
    private suspend fun awaitNetworkValidated(timeoutMs: Long) {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            ?: return
        if (isNetworkValidated(cm)) return
        withTimeoutOrNull(timeoutMs) {
            suspendCancellableCoroutine { cont ->
                val request = NetworkRequest.Builder()
                    .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    .addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
                    .build()
                val callback = object : ConnectivityManager.NetworkCallback() {
                    override fun onAvailable(network: Network) {
                        if (cont.isActive) cont.resume(Unit)
                    }
                }
                val registered = runCatching { cm.registerNetworkCallback(request, callback) }.isSuccess
                if (!registered && cont.isActive) cont.resume(Unit)
                cont.invokeOnCancellation {
                    runCatching { cm.unregisterNetworkCallback(callback) }
                }
                // Corrida: a rede pode ter validado entre a checagem e o registro.
                if (isNetworkValidated(cm) && cont.isActive) cont.resume(Unit)
            }
        }
    }

    private fun isNetworkValidated(cm: ConnectivityManager): Boolean {
        val active = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(active) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
    }

    /** Busca somente um snapshot completo e limitado; qualquer falha preserva o fallback. */
    private fun fetchPublishedSnapshot(): CatalogSnapshot? {
        if (publishedCatalogUrl.isBlank()) return null
        val endpoint = runCatching {
            val base = URI(publishedCatalogUrl)
            require(base.scheme in setOf("http", "https")) { "esquema não suportado" }
            require(!base.host.isNullOrBlank()) { "host ausente" }
            publishedCatalogUrl.trimEnd('/') + "/api/catalog-snapshot"
        }.getOrElse {
            DiagnosticsLogger.logError("catalog", "published_snapshot_url_invalid", it)
            return null
        }
        _progress.value = SyncProgress(phase = SyncPhase.FETCHING, total = 1)
        return runCatching {
            val request = Request.Builder()
                .url(endpoint)
                .header("User-Agent", userAgent)
                .header("Accept", "application/json")
                .build()
            httpClient.newCall(request).execute().use { response ->
                if (!response.isSuccessful) {
                    throw IOException("snapshot publicado respondeu HTTP ${response.code}")
                }
                val declared = response.body?.contentLength() ?: -1L
                require(declared <= PUBLISHED_SNAPSHOT_MAX_BYTES) { "snapshot publicado excede 64 MiB" }
                val body = response.body?.byteStream()?.use { input ->
                    input.readAtMost(PUBLISHED_SNAPSHOT_MAX_BYTES)
                } ?: throw IOException("snapshot publicado sem corpo")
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
            DiagnosticsLogger.logError(
                "catalog",
                "published_snapshot_unavailable",
                it,
                mapOf("endpoint_host" to safeHost(publishedCatalogUrl)),
            )
            null
        }
    }

    /** Lê no máximo [limit] bytes e recusa respostas truncadas. */
    private fun java.io.InputStream.readAtMost(limit: Int): ByteArray {
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
        var total = 0
        while (true) {
            val read = read(buffer)
            if (read < 0) break
            total += read
            require(total <= limit) { "snapshot publicado excede 64 MiB" }
            output.write(buffer, 0, read)
        }
        return output.toByteArray()
    }

    private fun writeCached(snapshot: CatalogSnapshot) {
        val stream = cacheFile.startWrite()
        try {
            stream.write(json.encodeToString(snapshot).toByteArray(Charsets.UTF_8))
            cacheFile.finishWrite(stream)
        } catch (error: Exception) {
            cacheFile.failWrite(stream)
            throw error
        }
    }

    /** Porte de extract_auth: Basic Auth embutido na URL → header + URL limpa. */
    private fun extractAuth(url: String): Pair<String, String?> {
        return runCatching {
            val uri = URI(url)
            val userInfo = uri.userInfo
            if (userInfo != null && userInfo.contains(":")) {
                val token = Base64.encodeToString(userInfo.toByteArray(), Base64.NO_WRAP)
                val clean = URI(
                    uri.scheme, null, uri.host, uri.port, uri.path, uri.query, uri.fragment,
                ).toString()
                clean to "Basic $token"
            } else {
                url to null
            }
        }.getOrElse { url to null }
    }

    private fun safeHost(url: String): String =
        runCatching { URI(url).host.orEmpty() }.getOrElse { "" }

    private companion object {
        const val PUBLISHED_SNAPSHOT_CONTRACT = "streamworks_catalog_snapshot_v1"
        const val PUBLISHED_SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024
        const val NETWORK_WAIT_MS = 20_000L
        const val SYNC_MAX_RETRIES = 3
        const val SYNC_BACKOFF_BASE_MS = 2_000L
    }
}

enum class SyncPhase { IDLE, FETCHING, BUILDING, DONE, ERROR }

data class SyncProgress(
    val phase: SyncPhase,
    val total: Int = 0,
    val done: Int = 0,
    val ok: Int = 0,
    val failed: Int = 0,
    val error: String? = null,
) {
    val fraction: Float get() = if (total == 0) 0f else done.toFloat() / total

    companion object {
        fun idle() = SyncProgress(SyncPhase.IDLE)
    }
}
