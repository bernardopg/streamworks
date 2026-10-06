package com.streamworks.android.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.MediaType.Companion.toMediaType
import java.util.concurrent.TimeUnit

@Serializable
data class VodMeta(val title: String = "", val poster_path: String = "", val overview: String = "", val year: Int? = null, val genres: List<String> = emptyList())
@Serializable
data class VodTitle(
    val id: String, val title: String, val url: String = "", val source: String = "", val logo: String = "",
    val quality: String = "", val genre: String = "", val country: String = "", val year: Int? = null,
    val headers: Map<String, String> = emptyMap(), val season: Int? = null, val episode: Int? = null,
    val episode_count: Int = 0, val season_count: Int = 0, val meta: VodMeta? = null,
)
@Serializable
data class VodPage(val ok: Boolean = false, val available: Boolean = false, val total: Int = 0, val items: List<VodTitle> = emptyList())
@Serializable
data class VodSeason(val season: Int, val episode_count: Int = 0)
@Serializable
data class VodEpisodes(val ok: Boolean = false, val available: Boolean = false, val seasons: List<VodSeason> = emptyList(), val items: List<VodTitle> = emptyList())
@Serializable
data class OperationStatus(val ok: Boolean = false, val running: Boolean = false, val job_id: String = "", val preset: String = "", val kind: String = "", val log: List<String> = emptyList(), val exitcode: Int? = null)

/** API nativa: origem fixa, respostas limitadas, cancelamento e credencial só de controle. */
class RemoteHubClient(base: String, private val controlToken: () -> String = { "" }) {
    private val baseUrl = ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrThrow().toHttpUrl()
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }
    private val client = OkHttpClient.Builder().callTimeout(20, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build()

    private suspend fun request(path: String, params: Map<String, String> = emptyMap(), payload: String? = null): String = withContext(Dispatchers.IO) {
        val url = baseUrl.newBuilder().addPathSegments(path.removePrefix("/"))
        params.forEach { (key, value) -> url.addQueryParameter(key, value) }
        val builder = Request.Builder().url(url.build())
        if (payload != null) {
            val token = validatedHttpToken(controlToken())
            require(token.isNotBlank()) { "Configure um token de controle; o token de catálogo não autoriza operações." }
            builder.header("X-IPTV-Control-Token", token).post(payload.toRequestBody("application/json".toMediaType()))
        }
        client.withCancellableResponse(builder.build()) {
            check(it.isSuccessful) { when (it.code) {
                401, 403 -> "Servidor recusou a autenticação/permissão (HTTP ${it.code})"
                404 -> "Rota não disponível neste servidor (HTTP 404)"
                else -> "Servidor respondeu HTTP ${it.code}"
            } }
            val output = java.io.ByteArrayOutputStream()
            it.body.byteStream().use { input ->
                val buffer = ByteArray(8192)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    check(output.size() + count <= 8 * 1024 * 1024) { "Resposta excede o limite de 8 MiB" }
                    output.write(buffer, 0, count)
                }
            }
            val text = output.toByteArray().toString(Charsets.UTF_8)
            val objectValue = json.decodeFromString<JsonObject>(text)
            check(objectValue["ok"]?.jsonPrimitive?.booleanOrNull == true) { "Resposta recusada ou incompatível" }
            text
        }
    }
    suspend fun titles(kind: String, query: String, offset: Int): VodPage {
        require(kind in setOf("movies", "series", "recordings"))
        require(offset >= 0)
        return json.decodeFromString(request("api/vod/$kind", mapOf("q" to query, "limit" to "40", "offset" to offset.toString())))
    }
    suspend fun episodes(id: String, season: Int? = null): VodEpisodes {
        require(id.matches(Regex("[A-Za-z0-9_-]{1,128}"))) { "Identificador de série inválido" }
        return json.decodeFromString(request("api/vod/series/$id/episodes", if (season == null) emptyMap() else mapOf("season" to season.toString())))
    }
    suspend fun status(): OperationStatus = json.decodeFromString(request("api/validate/status"))
    suspend fun operation(action: String, jobId: String = ""): JsonObject {
        require(action in ACTIONS) { "Operação não suportada" }
        val payload = when (action) {
            "validate" -> "{\"preset\":\"fast\"}"
            "cancel" -> {
                require(jobId.isNotBlank()) { "Não há job ativo para cancelar" }
                json.encodeToString(mapOf("job_id" to jobId))
            }
            else -> "{}"
        }
        return json.decodeFromString(request("api/$action", payload = payload))
    }
    companion object { val ACTIONS = setOf("validate", "update", "fetch", "merge", "normalize", "profiles", "archive", "dashboard", "cancel") }
}
