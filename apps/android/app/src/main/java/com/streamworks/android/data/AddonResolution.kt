package com.streamworks.android.data

import com.streamworks.android.player.StreamHeaders
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient

@Serializable
data class AddonOffer(val service: String = "", val name: String = "", val cached: Boolean? = null)

@Serializable
internal data class ResolutionReply(val ok: Boolean = false, val code: String = "", val url: String = "")

internal const val REMOTE_PATH = "/api/addons/remote/"
internal const val ACE_PATH = "/api/addons/acestream/"
internal const val ADDON_HANDLE = "streamworks-addon:"

internal class ResolutionFailure(code: String = "") : Exception(when (code) {
    "invalid_key", "expired", "refused", "not_configured" -> "Confira a conta debrid nas configurações do servidor."
    "rate_limited" -> "Limite de solicitações atingido. Tente mais tarde."
    "not_cached", "no_video" -> "Vídeo indisponível nesta fonte. Escolha outra."
    "no_usenet" -> "Esta conta não aceita Usenet."
    "unknown_source" -> "A fonte expirou. Abra o título novamente."
    "unauthorized" -> "Confira o acesso deste aparelho ao servidor."
    else -> "Não foi possível preparar a fonte. Tente novamente ou escolha outra."
})

internal fun AddonStream.edition() = Triple(addon, name, title)

/** O seletor guarda a receita, nunca o resultado do POST. */
class AddonSource internal constructor(
    internal val api: RemoteHubClient,
    private val stream: AddonStream,
    private val type: String,
    private val id: String,
    private val occurrence: Int = 0,
) {
    val ace = stream.kind == "acestream"
    val notice = stream.notice.ifBlank { "P2P: outros participantes podem ver o IP do motor AceStream." }
    private val remote = stream.url.startsWith(REMOTE_PATH)

    internal suspend fun open(confirmed: Boolean): AddonSession {
        if (ace && !confirmed) throw ResolutionFailure()
        val api = api.pinned()
        if (remote) {
            // O bilhete expira. Uma nova consulta também renova as legendas da edição.
            val fresh = api.rawStreams(type, id).filter {
                it.url.startsWith(REMOTE_PATH) && it.playable && it.edition() == stream.edition()
            }.getOrNull(occurrence) ?: throw ResolutionFailure("unknown_source")
            return AddonSession(api, fresh.url, remote = true, subtitles = fresh.subtitles)
        }
        val payload = buildJsonObject {
            put("filename", JsonPrimitive(stream.filename))
            if (stream.kind == "infoHash") {
                put("info_hash", JsonPrimitive(stream.info_hash))
                put("file_idx", JsonPrimitive(stream.file_idx))
            } else {
                put("kind", JsonPrimitive(stream.kind))
                put("id", JsonPrimitive(if (ace) stream.ace_id else stream.nzb_id))
            }
        }
        // O servidor já abriu a sessão do AceStream quando responde. Se a tela
        // desistir entre a resposta e a volta para cá, ninguém mais a encerraria.
        var opened: String? = null
        val path = try {
            api.resolve(payload.toString()) { opened = it }
        } catch (error: CancellationException) {
            if (ace) opened?.takeIf { it.startsWith(ACE_PATH) }?.let { AddonSession(api, it, ace = true).close(0, 0) }
            throw error
        } catch (error: Exception) {
            // Só o próprio item pode oferecer o motor de torrent como reserva.
            if (stream.kind != "infoHash" || !stream.url.startsWith("/api/addons/torrent/")) throw error
            stream.url
        }
        if (ace && !path.startsWith(ACE_PATH)) throw ResolutionFailure()
        return AddonSession(api, path, ace = ace)
    }
}

/** Uma fila por reprodução mantém a ordem dos eventos, inclusive ao sair da tela. */
class AddonSession internal constructor(
    val api: RemoteHubClient,
    private val path: String,
    private val ace: Boolean = false,
    private val remote: Boolean = false,
    val subtitles: List<AddonSubtitle> = emptyList(),
) {
    val url = when {
        path.startsWith("/api/addons/") -> api.serverStreamUrl(path)
        else -> path.toHttpUrlOrNull()?.toString() ?: throw ResolutionFailure()
    }
    private val events = Channel<String>(capacity = 8, onBufferOverflow = kotlinx.coroutines.channels.BufferOverflow.DROP_OLDEST)
    init {
        if (remote || ace) CoroutineScope(Dispatchers.IO).launch {
            for (body in events) {
                // Falha no envio não interrompe o vídeo nem descarta o próximo evento.
                cancellationAware { api.playbackEvent(ace, body) }.getOrNull()
            }
        }
    }

    fun report(event: String, positionMs: Long, durationMs: Long) {
        if (remote) events.trySend(buildJsonObject {
            put("stream", JsonPrimitive(path))
            put("event", JsonPrimitive(event))
            put("position", JsonPrimitive(positionMs.coerceAtLeast(0) / 1000.0))
            put("duration", JsonPrimitive(durationMs.coerceAtLeast(0) / 1000.0))
        }.toString())
    }

    fun close(positionMs: Long, durationMs: Long) {
        if (ace) events.trySend(buildJsonObject { put("url", JsonPrimitive(path)) }.toString())
        report("stop", positionMs, durationMs)
        events.close()
    }
}

/** Verifica cada salto HTTP, inclusive segmentos HLS e redirecionamentos. */
internal fun OkHttpClient.forGateway(server: String, token: String): OkHttpClient = newBuilder()
    .addNetworkInterceptor { chain ->
        val request = chain.request()
        val builder = request.newBuilder().removeHeader("Authorization")
        if (token.isNotEmpty() && StreamHeaders.sameOrigin(server, request.url.toString())) {
            builder.header("Authorization", "Bearer $token")
        }
        chain.proceed(builder.build())
    }.build()
