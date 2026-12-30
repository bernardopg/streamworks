package com.streamworks.android.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.security.SecureRandom
import java.util.concurrent.TimeUnit

/*
 * AUD-19: o app relata ao servidor se cada reprodução abriu.
 *
 * Uma tentativa começa quando o player recebe uma mídia nova (outro canal,
 * outra fonte ou "Recarregar") e relata uma vez: `started` no primeiro
 * READY, com o tempo desde o início, ou `failed` quando o player desiste sem
 * nunca ter chegado lá. Erro depois de começar não conta. O evento não leva
 * URL nem título: só o tipo (`live` ou `vod`), o tempo, a classe curta do
 * erro e o cliente (`android` ou `android-tv`). O servidor soma por run e o
 * funil do run mostra a taxa de sucesso.
 *
 * Quem abriu relata ainda um `ended` ao terminar (PIPE-08): tempo assistido,
 * travadas, tempo parado e trocas automáticas de fonte ([WatchMeter]). A
 * sessão atravessa essas trocas e termina quando o usuário escolhe outra
 * coisa ou fecha o player.
 *
 * Os eventos esperam num arquivo do app e saem alguns segundos depois. Sem
 * servidor configurado (modo standalone) nada é guardado.
 */

@Serializable
data class PlaybackEvent(
    val id: String,
    val kind: String,
    val outcome: String,
    val client: String,
    val startup_ms: Long? = null,
    val error: String? = null,
    val watched_ms: Long? = null,
    val stalled_ms: Long? = null,
    val stalls: Int? = null,
    val switches: Int? = null,
)

/** Destino dos relatos; o [PlaybackReporter] em produção, um falso nos testes. */
interface PlaybackSink {
    fun started(kind: String, startupMs: Long)
    fun failed(kind: String, error: String)
    fun ended(kind: String, watch: WatchSummary)
}

/**
 * Classe curta e segura para o servidor a partir do nome do código do Media3
 * (`ERROR_CODE_IO_BAD_HTTP_STATUS` vira `io_bad_http_status`).
 */
fun playbackErrorClass(codeName: String): String {
    val cleaned = codeName.removePrefix("ERROR_CODE_").lowercase()
        .replace(Regex("[^a-z0-9_.-]+"), "_")
        .trimStart('_', '.', '-')
        .take(40)
    return cleaned.ifEmpty { "desconhecido" }
}

/**
 * A tentativa em curso. Vive no `PlaybackController`, e não na composição:
 * recriar a tela (rotação, PiP) com o player já pronto não é outra tentativa.
 */
class PlaybackAttemptTracker(
    private val clock: () -> Long,
    private val sink: PlaybackSink,
) {
    private class Attempt(val kind: String, val startedAtMs: Long) {
        var reported = false
    }

    private var current: Attempt? = null
    private var meter = WatchMeter(clock)
    private var sessionKind = ""

    /** Mídia nova pedida pelo usuário: a sessão anterior termina aqui. */
    @Synchronized
    fun begin(kind: String) {
        end()
        sessionKind = kind
        current = Attempt(kind, clock())
    }

    /** O player reabriu ou trocou a fonte sozinho; a sessão continua. */
    @Synchronized
    fun beginAutomatic(kind: String, otherSource: Boolean) {
        if (otherSource) meter.switched()
        sessionKind = kind
        current = Attempt(kind, clock())
    }

    @Synchronized
    fun watch(state: WatchState) = meter.set(state)

    /** Fim da sessão; sem uma em curso, nada acontece. */
    @Synchronized
    fun end() {
        val watch = meter.finish()
        meter = WatchMeter(clock)
        // Zapear passa por canais em menos de um segundo; não há o que medir.
        if (watch != null && watch.watchedMs + watch.stalledMs >= MIN_SESSION_MS) sink.ended(sessionKind, watch)
    }

    /** Primeiro quadro pronto; só a primeira chamada de cada tentativa conta. */
    @Synchronized
    fun ready() {
        val attempt = current?.takeUnless { it.reported } ?: return
        attempt.reported = true
        sink.started(attempt.kind, (clock() - attempt.startedAtMs).coerceAtLeast(0))
    }

    /** O player desistiu; depois de [ready] o erro não muda o relato. */
    @Synchronized
    fun failed(codeName: String) {
        val attempt = current?.takeUnless { it.reported } ?: return
        attempt.reported = true
        sink.failed(attempt.kind, playbackErrorClass(codeName))
    }

    private companion object {
        const val MIN_SESSION_MS = 1_000L
    }
}

/** Fila em arquivo: sobrevive ao app fechado e guarda só os mais recentes. */
class PlaybackEventQueue(private val file: File, private val max: Int = MAX_PENDING) {
    private val codec = ListSerializer(PlaybackEvent.serializer())
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    @Synchronized
    fun all(): List<PlaybackEvent> = runCatching {
        if (file.isFile) json.decodeFromString(codec, file.readText()) else emptyList()
    }.getOrDefault(emptyList())

    @Synchronized
    fun add(event: PlaybackEvent) = write((all() + event).takeLast(max))

    @Synchronized
    fun remove(ids: Set<String>) = write(all().filterNot { it.id in ids })

    private fun write(events: List<PlaybackEvent>) {
        runCatching {
            if (events.isEmpty()) {
                file.delete()
                return
            }
            file.parentFile?.mkdirs()
            val tmp = File(file.parentFile, "${file.name}.tmp")
            tmp.writeText(json.encodeToString(codec, events))
            if (!tmp.renameTo(file)) {
                file.delete()
                tmp.renameTo(file)
            }
        }
    }

    companion object {
        const val MAX_PENDING = 500
    }
}

/** POST `<base>/api/playback-events` com o bearer do aparelho. */
class PlaybackEventsClient(
    private val base: String,
    private val bearer: (String) -> String,
    private val client: OkHttpClient = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build(),
) {
    private val json = Json { explicitNulls = false }

    /** Status HTTP da resposta, ou 0 sem resposta (rede, endereço, token). */
    suspend fun send(events: List<PlaybackEvent>): Int = withContext(Dispatchers.IO) {
        runCatching {
            val url = ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrThrow()
                .trimEnd('/') + "/api/playback-events"
            val token = validatedHttpToken(bearer(base))
            val body = buildJsonObject {
                put("events", json.encodeToJsonElement(ListSerializer(PlaybackEvent.serializer()), events))
            }.toString()
            val builder = Request.Builder().url(url)
                .header("Accept", "application/json")
                .post(body.toRequestBody("application/json".toMediaType()))
            if (token.isNotBlank()) builder.header("Authorization", "Bearer $token")
            client.withCancellableResponse(builder.build()) { it.code }
        }.getOrDefault(0)
    }
}

/**
 * O relato em produção: guarda o evento e manda o lote [FLUSH_DELAY_MS] depois.
 * Configurado pelo `CatalogViewModel`, que conhece o servidor e o token.
 */
object PlaybackReporter : PlaybackSink {
    const val FLUSH_DELAY_MS = 5_000L
    const val MAX_BATCH = 200

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    // Uma gravação por vez e na ordem dos relatos.
    private val writer = Dispatchers.IO.limitedParallelism(1)
    private val sending = Mutex()
    private val random = SecureRandom()

    @Volatile private var queue: PlaybackEventQueue? = null
    @Volatile private var base: () -> String = { "" }
    @Volatile private var bearer: (String) -> String = { "" }
    @Volatile private var clientLabel = "android"
    @Volatile private var scheduled: Job? = null
    @Volatile private var lastWrite: Job? = null

    /** Espera antes de mandar o lote; os testes a aumentam para mandar à mão. */
    @Volatile internal var flushDelayMs = FLUSH_DELAY_MS

    fun configure(filesDir: File, base: () -> String, bearer: (String) -> String, television: Boolean) {
        queue = PlaybackEventQueue(File(filesDir, "playback-events.json"))
        this.base = base
        this.bearer = bearer
        clientLabel = if (television) "android-tv" else "android"
        // O que ficou da última vez sai agora.
        lastWrite = scope.launch(writer) { flush() }
    }

    override fun started(kind: String, startupMs: Long) =
        record(PlaybackEvent(eventId(), kind, "started", clientLabel, startup_ms = startupMs))

    override fun failed(kind: String, error: String) =
        record(PlaybackEvent(eventId(), kind, "failed", clientLabel, error = error))

    override fun ended(kind: String, watch: WatchSummary) = record(
        PlaybackEvent(
            eventId(), kind, "ended", clientLabel, watched_ms = watch.watchedMs,
            stalled_ms = watch.stalledMs, stalls = watch.stalls, switches = watch.switches,
        ),
    )

    private fun record(event: PlaybackEvent) {
        val target = queue ?: return
        if (base().isBlank()) return // Standalone: não há a quem relatar.
        // O listener do player chama daqui na thread principal: o arquivo da
        // fila é gravado fora dela, e o envio sai FLUSH_DELAY_MS depois.
        lastWrite = scope.launch(writer) {
            target.add(event)
            schedule(flushDelayMs)
        }
    }

    /** Só para testes: espera o envio da abertura e as gravações já pedidas. */
    internal suspend fun awaitPendingWritesForTests() {
        lastWrite?.join()
    }

    private fun schedule(delayMs: Long) {
        if (scheduled?.isActive == true) return
        scheduled = scope.launch {
            delay(delayMs)
            flush()
        }
    }

    /** Manda um lote; 2xx, 400 e 413 o tiram da fila, o resto guarda. */
    suspend fun flush() = sending.withLock {
        val target = queue ?: return@withLock
        val server = base()
        val batch = target.all().take(MAX_BATCH)
        if (batch.isEmpty() || server.isBlank()) return@withLock
        val status = PlaybackEventsClient(server, bearer).send(batch)
        if (status in 200..299 || status == 400 || status == 413) {
            target.remove(batch.map { it.id }.toSet())
        }
        DiagnosticsLogger.log("playback", "events_sent", mapOf("count" to batch.size.toString(), "status" to status.toString()))
    }

    private fun eventId(): String {
        val bytes = ByteArray(12).also(random::nextBytes)
        return "a" + bytes.joinToString("") { "%02x".format(it) }
    }
}
