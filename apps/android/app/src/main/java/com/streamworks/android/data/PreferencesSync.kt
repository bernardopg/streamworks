package com.streamworks.android.data

import com.streamworks.android.catalog.Channel
import com.streamworks.android.player.cleanProgressMap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/**
 * HUB-F5-ANDROID: favoritos e recentes compartilhados com o Hub.
 *
 * O documento é o mesmo `/api/preferences` da PWA/Electron (última escrita
 * vence por `updated_at` em ms). O progresso tem marca própria por título.
 */
data class RemotePreferences(
    val updatedAt: Long,
    val favorites: List<Channel>,
    val history: List<Channel>,
    val raw: JsonObject,
    /** Favoritos que este app não sabe ler: ocupam lugar no limite e voltam como vieram. */
    val unread: Int = 0,
)

/** [revision] identifica a lista de favoritos; servidor até a 1.28.0 não a manda. */
data class PreferencesReply(val document: JsonObject, val revision: String?, val saved: Boolean)

enum class PreferencesDecision { ADOPT_REMOTE, PUSH_LOCAL, IN_SYNC }

object PreferencesDocument {
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true; explicitNulls = false }

    /** Hub guarda favoritos como `{key, channel, addedAt}`; recentes como Channel. */
    fun parse(document: JsonObject): RemotePreferences {
        val updatedAt = (document["updated_at"] as? JsonPrimitive)?.longOrNull
            ?: (document["updated_at"] as? JsonPrimitive)?.content?.toDoubleOrNull()?.toLong()
            ?: 0L
        val favorites = (document["favorites"] as? JsonArray).orEmpty().mapNotNull { entry ->
            (entry as? JsonObject)?.get("channel")?.let(::decodeChannel)
        }
        val history = (document["history"] as? JsonArray).orEmpty().mapNotNull(::decodeChannel)
        return RemotePreferences(
            updatedAt, favorites.distinctBy { it.id }, history.distinctBy { it.id }, document, unreadFavorites(document).size,
        )
    }

    private fun unreadFavorites(document: JsonObject?): List<JsonObject> =
        (document?.get("favorites") as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }
            .filter { entry -> channelId(entry).isNotBlank() && decodeChannel(entry.getValue("channel")) == null }

    private fun channelId(entry: JsonObject): String =
        ((entry["channel"] as? JsonObject)?.get("id") as? JsonPrimitive)?.contentOrNull.orEmpty()

    private fun decodeChannel(element: JsonElement): Channel? = runCatching {
        json.decodeFromJsonElement<Channel>(element).takeIf { it.id.isNotBlank() && it.url.isNotBlank() }
            ?.let { it.copy(id = localId(it.id), source_ids = it.source_ids.map(::localId)) }
    }.getOrNull()

    /**
     * Filme e episódio têm o id do catálogo (`vod_…`) no Hub e o prefixo `vod:`
     * aqui. Sem a troca, o que um aparelho guarda o outro lê como canal ao
     * vivo: não busca as fontes atuais e toca a URL do dia em que foi salvo.
     */
    private fun localId(id: String) = if (id.startsWith(CATALOG_TITLE)) LOCAL_TITLE + id else id
    private fun hubId(id: String) = if (id.startsWith(LOCAL_TITLE + CATALOG_TITLE)) id.removePrefix(LOCAL_TITLE) else id
    private const val CATALOG_TITLE = "vod_"
    private const val LOCAL_TITLE = "vod:"

    /**
     * Canal no formato que o Hub lê. O serializador omite campo no valor
     * padrão, e o Hub web trata estes campos como texto obrigatório: um canal
     * sem logo chegava sem `logo` e derrubava a PWA de todos os aparelhos que
     * compartilham o documento.
     */
    internal fun encodeChannel(channel: Channel): JsonObject {
        val shared = channel.copy(id = hubId(channel.id), source_ids = channel.source_ids.map(::hubId))
        val encoded = json.encodeToJsonElement(shared).jsonObject
        return buildJsonObject {
            if (shared.id.startsWith(CATALOG_TITLE)) put("catalog", buildJsonObject { put("kind", "movie") })
            HUB_TEXT_FIELDS.forEach { name -> put(name, encoded[name] ?: JsonPrimitive("")) }
            put("quality", encoded["quality"] ?: JsonPrimitive(channel.quality))
            encoded.forEach { (name, value) -> if (name !in HUB_TEXT_FIELDS && name != "quality") put(name, value) }
        }
    }

    private val HUB_TEXT_FIELDS = listOf("id", "title", "url", "logo", "group", "source", "tvg_id")

    /**
     * Documento a enviar: preserva `vod_progress`, campos extras e a chave de
     * grupo (`key`)/`addedAt` dos favoritos que o Hub já conhecia. Favorito que
     * este app não sabe ler volta como veio: ele não está na lista daqui, e
     * deixá-lo de fora o apagaria para todos.
     */
    fun build(base: JsonObject?, updatedAt: Long, favorites: List<Channel>, history: List<Channel>): JsonObject {
        val unread = unreadFavorites(base)
        val previous = (base?.get("favorites") as? JsonArray).orEmpty()
            .mapNotNull { it as? JsonObject }
            .associateBy(::channelId)
        val favoriteEntries = favorites.take((MAX_FAVORITES - unread.size).coerceAtLeast(0)).map { channel ->
            val known = previous[hubId(channel.id)] ?: previous[channel.id]
            buildJsonObject {
                put("key", known?.get("key") ?: JsonPrimitive(hubId(channel.id)))
                put("channel", encodeChannel(channel))
                put("addedAt", known?.get("addedAt") ?: JsonPrimitive(updatedAt))
            }
        } + unread.take(MAX_FAVORITES)
        return buildJsonObject {
            base?.forEach { (name, value) ->
                if (name == "progress" && value is JsonObject) put(name, cleanProgressMap(value))
                else if (name !in setOf("progress", "updated_at", "favorites", "history")) put(name, value)
            }
            if (base?.containsKey("vod_progress") != true) put("vod_progress", JsonObject(emptyMap()))
            put("updated_at", updatedAt)
            put("favorites", JsonArray(favoriteEntries))
            put("history", JsonArray(history.take(MAX_HISTORY).map(::encodeChannel)))
        }
    }

    fun decide(localUpdatedAt: Long, remote: RemotePreferences): PreferencesDecision = when {
        remote.updatedAt > localUpdatedAt -> PreferencesDecision.ADOPT_REMOTE
        localUpdatedAt > remote.updatedAt -> PreferencesDecision.PUSH_LOCAL
        else -> PreferencesDecision.IN_SYNC
    }

    const val MAX_FAVORITES = 500
    const val MAX_HISTORY = 20
}

/** Falha de autenticação é estado próprio: a sincronização para até trocar o token. */
class PreferencesUnauthorized(message: String) : IllegalStateException(message)

class PreferencesSyncClient(
    base: String,
    private val bearer: () -> String,
    private val client: OkHttpClient = OkHttpClient.Builder().callTimeout(20, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build(),
) {
    private val server = ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrThrow().trimEnd('/')
    private val url = "$server/api/preferences"
    private val json = Json { ignoreUnknownKeys = true }

    suspend fun fetch(): PreferencesReply = reply(call(null))

    /** Com [revision], o servidor só troca a lista se ela ainda for a que foi lida. */
    suspend fun push(document: JsonObject, revision: String? = null): PreferencesReply = reply(
        call(buildJsonObject {
            put("preferences", document)
            if (revision != null) put("revision", revision)
        }),
    )

    private fun reply(root: JsonObject) = PreferencesReply(
        root["preferences"] as? JsonObject ?: error("Resposta sem preferences"),
        (root["revision"] as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotBlank() },
        (root["saved"] as? JsonPrimitive)?.booleanOrNull != false,
    )

    internal suspend fun syncProgress(document: JsonObject, store: com.streamworks.android.player.SharedProgress) =
        withContext(Dispatchers.IO) {
            check(store.server == null || store.server == server)
            val remote = document["progress"] as? JsonObject ?: return@withContext
            store.merge(remote)
            val sent = store.pending()
            if (sent.isNotEmpty()) {
                val accepted = call(buildJsonObject { put("progress", sent) })["progress"] as? JsonObject
                    ?: error("Resposta sem progress")
                store.merge(accepted, sent)
            }
        }

    private suspend fun call(payload: JsonObject?): JsonObject = withContext(Dispatchers.IO) {
        val token = validatedHttpToken(bearer())
        if (token.isBlank()) throw PreferencesUnauthorized("Sem token do aparelho")
        val builder = Request.Builder().url(url).header("Authorization", "Bearer $token")
            .header("Accept", "application/json")
        if (payload != null) {
            builder.post(payload.toString().toRequestBody("application/json".toMediaType()))
        }
        client.withCancellableResponse(builder.build()) { response ->
            when (response.code) {
                401, 403 -> throw PreferencesUnauthorized(
                    "O token deste aparelho não autoriza favoritos (HTTP ${response.code}); emita um token de aparelho no Hub",
                )
                404 -> error("Servidor sem sincronização de favoritos (HTTP 404)")
            }
            check(response.isSuccessful) { "Servidor respondeu HTTP ${response.code}" }
            val output = java.io.ByteArrayOutputStream()
            response.body.byteStream().use { input ->
                val buffer = ByteArray(8192)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    check(output.size() + count <= MAX_RESPONSE_BYTES) { "Resposta excede 2 MiB" }
                    output.write(buffer, 0, count)
                }
            }
            val body = output.toByteArray().toString(Charsets.UTF_8)
            val root = json.parseToJsonElement(body).jsonObject
            check(root["ok"]?.jsonPrimitive?.booleanOrNull == true) { "Resposta recusada ou incompatível" }
            root
        }
    }

    private companion object {
        const val MAX_RESPONSE_BYTES = 2 * 1024 * 1024
    }
}

private fun JsonArray?.orEmpty(): List<JsonElement> = this ?: emptyList()
