package com.streamworks.android.data

import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

@Serializable
data class VodMeta(
    val title: String = "", val poster_path: String = "", val backdrop_path: String = "",
    val overview: String = "", val year: Int? = null, val genres: List<String> = emptyList(),
    /** Minutos do filme, ou de um episódio da série. */
    val runtime: Int? = null,
    val certification: String? = null,
)
/** Uma das cópias de um filme ou episódio, na ordem em que o servidor manda tentar. */
@Serializable
data class VodSource(
    val id: String, val url: String = "", val source: String = "", val quality: String = "",
    val audio: String = "", val headers: Map<String, String> = emptyMap(),
)
@Serializable
data class VodSources(val ok: Boolean = false, val items: List<VodSource> = emptyList())
@Serializable
data class VodTitle(
    val id: String, val title: String, val url: String = "", val source: String = "", val logo: String = "",
    val quality: String = "", val genre: String = "", val country: String = "", val year: Int? = null,
    val headers: Map<String, String> = emptyMap(), val season: Int? = null, val episode: Int? = null,
    val episode_count: Int = 0, val season_count: Int = 0, val meta: VodMeta? = null,
    val audio: String = "",
    /** Gêneros canônicos do servidor; vazio no servidor anterior à 1.27.0. */
    val genres: List<String> = emptyList(),
    val sources: List<VodSource> = emptyList(),
    val episode_title: String? = null,
)
@Serializable
data class VodPage(val ok: Boolean = false, val available: Boolean = false, val total: Int = 0, val items: List<VodTitle> = emptyList(), val view: String = "", val sort: String = "") {
    /** O servidor já juntou as cópias: cada item é um título, com as fontes dele. */
    val grouped: Boolean get() = view == VOD_TITLES_VIEW
}
@Serializable
data class VodSeason(val season: Int, val episode_count: Int = 0)
@Serializable
data class VodEpisodes(
    val ok: Boolean = false, val available: Boolean = false, val seasons: List<VodSeason> = emptyList(),
    val items: List<VodTitle> = emptyList(), val season: Int? = null, val series: VodTitle? = null,
)
/**
 * API nativa só de leitura (Cinema e Estatísticas): origem fixa, respostas
 * limitadas e cancelamento. Pelo gateway essas rotas exigem o mesmo bearer do
 * catálogo; o app não dispara operações no servidor.
 */
private const val VOD_TITLES_VIEW = "titles"
private const val ADDON_MAX_BYTES = 4 * 1024 * 1024
private const val RESOLUTION_MAX_BYTES = 64 * 1024
/** ADD-08: caminho do stream que o próprio servidor entrega (torrent pelo motor). */
private const val SERVER_STREAM_PATH = "/api/addons/torrent/"

class RemoteHubClient private constructor(
    base: String,
    private val catalogToken: () -> String,
    shared: OkHttpClient?,
) : AddonBackend, AddonPairService {
    constructor(base: String, catalogToken: () -> String = { "" }) : this(base, catalogToken, null)

    private val baseUrl = ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrThrow().toHttpUrl()
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }
    private val client = shared ?: OkHttpClient.Builder().callTimeout(20, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build()
    // Criar uma lista faz o servidor baixá-la antes de responder (até 3 min).
    private val patientClient by lazy { client.newBuilder().callTimeout(200, TimeUnit.SECONDS).build() }

    private suspend fun request(
        path: String,
        params: Map<String, String> = emptyMap(),
        maxBytes: Int = 8 * 1024 * 1024,
        checkOk: Boolean = true,
        segments: List<String> = emptyList(),
        body: String? = null,
        patient: Boolean = false,
        token: String? = null,
    ): String = withContext(Dispatchers.IO) {
        val url = baseUrl.newBuilder().addPathSegments(path.removePrefix("/"))
        // Ids de addon têm ":" e outros sinais: cada um entra como um segmento codificado.
        segments.forEach { url.addPathSegment(it) }
        params.forEach { (key, value) -> url.addQueryParameter(key, value) }
        val builder = Request.Builder().url(url.build())
        body?.let { builder.post(it.toRequestBody("application/json".toMediaType())) }
        validatedHttpToken(token ?: catalogToken()).takeIf { it.isNotBlank() }?.let {
            builder.header("Authorization", "Bearer $it")
        }
        (if (patient) patientClient else client).withCancellableResponse(builder.build()) {
            // Numa escrita recusada, o servidor explica o motivo em pt-BR
            // ("manifesto com id inválido"): vale mais que o código HTTP.
            if (body != null && it.code in 400..499 && it.code != 401 && it.code != 403) {
                val reason = runCatching {
                    json.decodeFromString<JsonObject>(it.body.string().take(4096))["error"]?.jsonPrimitive?.content
                }.getOrNull()
                check(reason.isNullOrBlank()) { reason.orEmpty() }
            }
            check(it.isSuccessful) { remoteHubStatusMessage(it.code) }
            val output = java.io.ByteArrayOutputStream()
            it.body.byteStream().use { input ->
                val buffer = ByteArray(8192)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    check(output.size() + count <= maxBytes) { "Resposta excede o limite de ${maxBytes / (1024 * 1024)} MiB" }
                    output.write(buffer, 0, count)
                }
            }
            val text = output.toByteArray().toString(Charsets.UTF_8)
            if (checkOk) {
                val objectValue = json.decodeFromString<JsonObject>(text)
                check(objectValue["ok"]?.jsonPrimitive?.booleanOrNull == true) { "Resposta recusada ou incompatível" }
            }
            text
        }
    }
    suspend fun titles(kind: String, query: String, offset: Int, alphabetical: Boolean = false): VodPage {
        require(kind in setOf("movies", "series", "recordings"))
        require(offset >= 0)
        return json.decodeFromString(request("api/vod/$kind", buildMap {
            put("q", query)
            put("limit", "40")
            put("offset", offset.toString())
            put("view", VOD_TITLES_VIEW)
            if (alphabetical) put("sort", "title")
        }))
    }
    suspend fun episodes(id: String, season: Int? = null): VodEpisodes {
        require(id.matches(Regex("[A-Za-z0-9_-]{1,128}"))) { "Identificador de série inválido" }
        return json.decodeFromString(request("api/vod/series/$id/episodes", buildMap {
            put("view", VOD_TITLES_VIEW)
            if (season != null) put("season", season.toString())
        }))
    }
    /** Fontes atuais de um filme ou episódio guardado; 404 quando ele saiu do catálogo. */
    suspend fun sources(id: String): List<VodSource> {
        require(id.matches(Regex("[A-Za-z0-9_-]{1,128}"))) { "Identificador de título inválido" }
        return json.decodeFromString<VodSources>(request("api/vod/sources", mapOf("id" to id))).items
    }
    /** [sources] do primeiro id que o catálogo ainda conhece; a falha do último, se nenhum serve. */
    suspend fun sourcesOfAny(ids: List<String>): List<VodSource> {
        ids.dropLast(1).forEach { id ->
            try {
                sources(id).takeIf { it.isNotEmpty() }?.let { return it }
            } catch (error: kotlinx.coroutines.CancellationException) {
                throw error
            } catch (_: Exception) {
                // Fora do catálogo: vale o id seguinte.
            }
        }
        return sources(ids.last())
    }
    // -- addons (ADD-05): só leitura; instalar e remover é no Hub ---------------
    private fun requireAddonPart(value: String, what: String) =
        require(value.isNotBlank() && value.length <= 256 && '/' !in value && value.none { it.isISOControl() }) { "$what de addon inválido" }

    /** Fileiras que os addons instalados no servidor oferecem. Servidor antigo responde 404. */
    override suspend fun addonCatalogs(): AddonCatalogs =
        json.decodeFromString(request("api/addons/catalogs", maxBytes = ADDON_MAX_BYTES))

    override suspend fun addonCatalog(row: AddonCatalogRow): AddonPage {
        listOf(row.addon to "Id", row.type to "Tipo", row.id to "Catálogo").forEach { (value, what) -> requireAddonPart(value, what) }
        // Repete só a fileira ausente, inclusive quando veio da busca.
        val params = if (row.query.isBlank()) emptyMap() else mapOf("q" to row.query)
        val page = json.decodeFromString<AddonPage>(request("api/addons/catalog", params + ("remote" to "1"), maxBytes = ADDON_MAX_BYTES, checkOk = false, segments = listOf(row.addon, row.type, row.id)))
        return page.copy(items = page.items.map { it.copy(poster = artwork(it.poster), background = artwork(it.background)) })
    }

    override suspend fun addonSearch(query: String): AddonSearch {
        require(query.trim().length in 2..200) { "Busca curta demais" }
        val result = json.decodeFromString<AddonSearch>(request("api/addons/search", mapOf("q" to query.trim(), "remote" to "1"), maxBytes = ADDON_MAX_BYTES))
        return result.copy(rows = result.rows.map { row -> row.copy(items = row.items.map { it.copy(poster = artwork(it.poster), background = artwork(it.background)) }) })
    }

    override suspend fun addonMeta(type: String, id: String): AddonMeta? {
        requireAddonPart(type, "Tipo"); requireAddonPart(id, "Id")
        return json.decodeFromString<AddonMetaEnvelope>(request("api/addons/meta", mapOf("remote" to "1"), maxBytes = ADDON_MAX_BYTES, checkOk = false, segments = listOf(type, id))).meta
            ?.let { meta ->
                meta.copy(poster = artwork(meta.poster), background = artwork(meta.background),
                    videos = meta.videos.map { it.copy(thumbnail = artwork(it.thumbnail)) })
            }
    }

    /** `audio` (`dub`/`leg`) e `binge` (grupo do episódio anterior) mudam só a ordem. */
    override suspend fun addonStreams(type: String, id: String, audio: String, binge: String): List<AddonStream> {
        requireAddonPart(type, "Tipo"); requireAddonPart(id, "Id")
        val occurrences = mutableMapOf<Triple<String, String, String>, Int>()
        return rawStreams(type, id, audio, binge).map { stream ->
            val prepare = when (stream.kind) {
                "infoHash" -> stream.debrid != null && stream.info_hash.isNotBlank()
                "acestream" -> stream.resolver != null && stream.ace_id.isNotBlank()
                "nzb" -> stream.resolver != null && stream.nzb_id.isNotBlank()
                else -> stream.playable && stream.url.startsWith(REMOTE_PATH)
            }
            when {
                prepare -> {
                    val occurrence = if (stream.url.startsWith(REMOTE_PATH)) {
                        val key = stream.edition()
                        val index = occurrences[key] ?: 0
                        occurrences[key] = index + 1
                        index
                    } else 0
                    stream.copy(url = "", preparation = AddonSource(this, stream, type, id, occurrence))
                }
                stream.url.startsWith(SERVER_STREAM_PATH) -> stream.copy(url = serverStreamUrl(stream.url))
                else -> stream
            }
        }
    }

    private fun artwork(url: String) = if (url.startsWith(REMOTE_PATH)) serverStreamUrl(url) else url

    internal suspend fun rawStreams(type: String, id: String, audio: String = "", binge: String = ""): List<AddonStream> {
        val params = buildMap {
            put("remote", "1")
            if (audio in setOf("dub", "leg")) put("audio", audio)
            if (binge.isNotBlank() && binge.length <= 120) put("binge", binge)
        }
        return json.decodeFromString<AddonStreams>(request("api/addons/streams", params = params, maxBytes = ADDON_MAX_BYTES, segments = listOf(type, id))).streams
    }

    /**
     * O mesmo servidor com a credencial de agora. Quem reproduz fala com ele até
     * o fim, mesmo que o aparelho troque de servidor no meio.
     */
    internal suspend fun pinned(): RemoteHubClient {
        val token = withContext(Dispatchers.IO) { catalogToken() }
        return RemoteHubClient(baseUrl.toString(), { token }, client)
    }

    internal fun mediaClient(client: OkHttpClient) =
        client.forGateway(baseUrl.toString(), validatedHttpToken(catalogToken()))

    internal suspend fun playbackEvent(ace: Boolean, body: String) {
        request(if (ace) "api/addons/acestream/stop" else "api/addons/progress", body = body)
    }

    // Nunca propaga o campo error nem exceções do parser, que podem conter o link.
    /** [onReply] corre antes de um cancelamento poder descartar a resposta. */
    internal suspend fun resolve(body: String, onReply: (String) -> Unit = {}): String {
        val builder = Request.Builder().url(baseUrl.newBuilder().addPathSegments("api/addons/resolve").build())
            .post(body.toRequestBody("application/json".toMediaType()))
        validatedHttpToken(catalogToken()).takeIf { it.isNotBlank() }?.let { builder.header("Authorization", "Bearer $it") }
        return patientClient.newBuilder().readTimeout(200, TimeUnit.SECONDS).build().withCancellableResponse(builder.build()) {
            if (it.code == 401 || it.code == 403) throw ResolutionFailure("unauthorized")
            val reply = runCatching {
                val source = it.body.source()
                check(!source.request(RESOLUTION_MAX_BYTES + 1L)) { "Resposta excede o limite" }
                json.decodeFromString<ResolutionReply>(source.readUtf8())
            }
                .getOrNull() ?: throw ResolutionFailure()
            if (!it.isSuccessful || !reply.ok) throw ResolutionFailure(reply.code)
            reply.url.also(onReply)
        }
    }

    /**
     * ADD-08: torrent tocado pelo motor do servidor. O servidor devolve só o caminho
     * (com o bilhete que autoriza o stream); a origem e o prefixo do gateway são daqui.
     */
    fun serverStreamUrl(path: String): String =
        baseUrl.newBuilder().addEncodedPathSegments(path.removePrefix("/")).build().toString()

    /** Addons instalados no servidor e se este aparelho pode geri-los. */
    override suspend fun addonsInstalled(): AddonsInstalled =
        json.decodeFromString(request("api/addons", maxBytes = ADDON_MAX_BYTES))

    private fun jsonBody(vararg pairs: Pair<String, kotlinx.serialization.json.JsonElement>): String =
        JsonObject(mapOf(*pairs)).toString()

    override suspend fun startPair(): AddonPairCode =
        json.decodeFromString(request("api/addons/pair", body = "{}"))

    override suspend fun pairStatus(ticket: String): AddonPairStatus =
        json.decodeFromString(request("api/addons/pair/status", body = jsonBody("ticket" to JsonPrimitive(ticket))))

    override suspend fun finishPair(ticket: String, installed: Boolean) {
        request("api/addons/pair/finish", body = jsonBody(
            "ticket" to JsonPrimitive(ticket), "installed" to JsonPrimitive(installed),
        ))
    }

    /** Instala pelo servidor. Exige o escopo "addons" na credencial do aparelho. */
    override suspend fun addonInstall(url: String) {
        require(looksLikeAddonUrl(url)) { "Cole a URL do manifesto do addon (https://…/manifest.json)" }
        val answer = json.decodeFromString<JsonObject>(
            request("api/addons", body = jsonBody("url" to kotlinx.serialization.json.JsonPrimitive(url.trim())), checkOk = false),
        )
        if (answer["ok"]?.jsonPrimitive?.booleanOrNull == true) return
        // `configurationRequired`: a URL de base não entrega nada; o servidor
        // devolve a página de configuração do addon para abrir no navegador.
        val page = configurePage(answer)
        if (page != null) throw AddonNeedsConfiguration(answer["error"]?.jsonPrimitive?.contentOrNull.orEmpty(), page)
        error("Resposta recusada ou incompatível")
    }

    /** Página de configuração de um addon instalado (leva a configuração atual). */
    override suspend fun addonConfigure(id: String): String {
        requireAddonPart(id, "Id")
        val answer = json.decodeFromString<JsonObject>(
            request("api/addons/configure", body = jsonBody("id" to kotlinx.serialization.json.JsonPrimitive(id))),
        )
        return configurePage(answer) ?: error("O servidor não devolveu a página de configuração")
    }

    private fun configurePage(answer: JsonObject): String? =
        answer["configure_url"]?.jsonPrimitive?.contentOrNull?.takeIf { page ->
            page.length <= 4096 && page.toHttpUrlOrNull() != null
        }

    /** ADD-09: lista M3U do usuário. O servidor a baixa e a instala como addon. */
    override suspend fun addonListCreate(name: String, url: String) {
        require(name.trim().length in 1..60) { "Dê um nome à lista" }
        require(looksLikeListUrl(url)) { "Cole a URL da lista (http://… ou https://…)" }
        request(
            "api/addons/lists", patient = true,
            body = jsonBody(
                "kind" to kotlinx.serialization.json.JsonPrimitive("m3u"),
                "name" to kotlinx.serialization.json.JsonPrimitive(name.trim()),
                "url" to kotlinx.serialization.json.JsonPrimitive(url.trim()),
            ),
        )
    }

    /** ADD-09: conta Xtream. A senha vai como digitada; o servidor monta a lista da conta. */
    override suspend fun addonAccountCreate(name: String, server: String, username: String, password: String) {
        require(name.trim().length in 1..60) { "Dê um nome à conta" }
        require(looksLikeListUrl(server)) { "Informe o servidor da conta (http://servidor:porta)" }
        require(username.isNotBlank() && password.isNotEmpty()) { "Informe usuário e senha da conta" }
        request(
            "api/addons/lists", patient = true,
            body = jsonBody(
                "kind" to kotlinx.serialization.json.JsonPrimitive("xtream"),
                "name" to kotlinx.serialization.json.JsonPrimitive(name.trim()),
                "server" to kotlinx.serialization.json.JsonPrimitive(server.trim()),
                "username" to kotlinx.serialization.json.JsonPrimitive(username.trim()),
                "password" to kotlinx.serialization.json.JsonPrimitive(password),
            ),
        )
    }

    override suspend fun addonSetEnabled(id: String, enabled: Boolean) {
        requireAddonPart(id, "Id")
        request("api/addons/update", body = jsonBody("id" to kotlinx.serialization.json.JsonPrimitive(id), "enabled" to kotlinx.serialization.json.JsonPrimitive(enabled)))
    }

    override suspend fun addonRemove(id: String) {
        requireAddonPart(id, "Id")
        request("api/addons/remove", body = jsonBody("id" to kotlinx.serialization.json.JsonPrimitive(id)))
    }

    /** Legendas que os addons de legenda têm para o título; servidor antigo responde 404. */
    override suspend fun addonSubtitles(type: String, id: String): List<AddonSubtitle> {
        requireAddonPart(type, "Tipo"); requireAddonPart(id, "Id")
        return json.decodeFromString<AddonSubtitles>(request("api/addons/subtitles", maxBytes = ADDON_MAX_BYTES, segments = listOf(type, id))).subtitles
    }

    override suspend fun subtitleTracks(originals: List<AddonSubtitle>): Map<String, String> =
        originals.associate { it.url to subtitleProxyUrl(it.url) }

    /** URL do proxy que entrega em WebVTT uma legenda que o servidor listou. */
    fun subtitleProxyUrl(original: String): String =
        baseUrl.newBuilder().addPathSegments("api/addons/subtitle").addQueryParameter("url", original).build().toString()

    private val nowLock = kotlinx.coroutines.sync.Mutex()
    private var nowToken = ""
    private var nowAt = 0L
    private var nowRows: List<LiveRow>? = null

    /** Um recorte por servidor e credencial, só em memória. */
    internal suspend fun guideNow(at: Long = android.os.SystemClock.elapsedRealtime()): List<LiveRow> =
        withContext(Dispatchers.IO) {
            nowLock.withLock {
                val token = catalogToken()
                val cached = nowRows
                if (cached != null && token == nowToken && at - nowAt in 0 until 30_000L) return@withLock cached
                val rows = parseGuideNow(request("api/guide/now", checkOk = false, token = token))
                nowToken = token
                nowAt = at
                nowRows = rows
                rows
            }
        }

    /** "Agora" e "a seguir" dos `tvg_id` pedidos; o servidor limita a 200 ids. */
    suspend fun guide(ids: List<String>): GuideEnvelope {
        require(ids.isNotEmpty() && ids.size <= 200) { "Lista de canais do guia inválida" }
        require(ids.none { ',' in it || it.isBlank() || it.length > 128 }) { "Identificador de canal inválido" }
        return json.decodeFromString(request("api/guide", mapOf("ids" to ids.joinToString(",")), maxBytes = 1024 * 1024))
    }
    /** Resultados dos pipelines e saúde das fontes; a resposta inteira tem ~1 MB. */
    suspend fun stats(): PipelineStats {
        val raw = request("api/stats", maxBytes = 16 * 1024 * 1024, checkOk = false)
        val envelope = json.decodeFromString<StatsEnvelope>(raw)
        check(envelope.ok) { "Resposta recusada ou incompatível" }
        return checkNotNull(envelope.stats) { "O servidor ainda não publicou estatísticas" }
    }
}

/** O addon precisa ser configurado antes: abra [configureUrl] no navegador. */
class AddonNeedsConfiguration(message: String, val configureUrl: String) :
    IllegalStateException(message.ifBlank { "Este addon precisa ser configurado antes" })

/**
 * Frase para um código HTTP de erro. 502, 503 e 504 são o gateway sem alcançar
 * o servidor, em geral por alguns segundos numa reinicialização: a frase diz
 * que passa, em vez de só mostrar o código.
 */
internal fun remoteHubStatusMessage(code: Int): String = when (code) {
    401, 403 -> "Servidor recusou a credencial deste aparelho (HTTP $code)"
    404 -> "Rota não disponível neste servidor (HTTP 404)"
    502, 503, 504 -> "Servidor reiniciando ou fora do ar por um instante (HTTP $code). Tente de novo em alguns segundos."
    else -> "Servidor respondeu HTTP $code"
}

