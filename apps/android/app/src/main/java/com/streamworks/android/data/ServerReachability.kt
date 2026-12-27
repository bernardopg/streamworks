package com.streamworks.android.data

import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * Sonda explícita do endereço salvo: sem redirects e sem log de operações.
 *
 * Pede o manifesto do catálogo (`/api/catalog-v3/manifest`, um arquivo pronto
 * no servidor), a leitura que existe tanto no Control Room direto (LAN) quanto
 * atrás do gateway (`/catalog/...`). A sonda antiga pedia `/api/status`, que o
 * gateway não expõe (traz o log de atualização): pelo homelab o teste respondia
 * 404 mesmo com tudo funcionando. Com token de aparelho salvo, ele vai junto,
 * para o resultado dizer se o servidor aceita este aparelho; é o mesmo endereço
 * a que a sincronização do catálogo já envia o token. Só o cabeçalho da
 * resposta é lido.
 *
 * Só um 404 leva ao manifesto v2, de servidor anterior ao v3: pedir o v2 faz o
 * servidor montá-lo na hora, o que passa do prazo desta sonda (AUD-53).
 */
internal object ServerReachability {
    private val client = OkHttpClient.Builder()
        .callTimeout(6, TimeUnit.SECONDS)
        .followRedirects(false)
        .followSslRedirects(false)
        .build()

    suspend fun check(base: String, bearer: String = ""): String {
        val normalized = ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrNull()
            ?: return "Configure um endereço válido primeiro"
        return try {
            var code = status("$normalized$PROBE_PATH", bearer)
            if (code == 404) code = status("$normalized$LEGACY_PROBE_PATH", bearer)
            serverResponseLabel(code, bearer.isNotBlank())
        } catch (e: IOException) {
            serverFailureLabel(e)
        }
    }

    private suspend fun status(url: String, bearer: String): Int = suspendCancellableCoroutine { continuation ->
        val request = Request.Builder().url(url)
        if (bearer.isNotBlank()) request.header("Authorization", "Bearer $bearer")
        val call = client.newCall(request.build())
        continuation.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) = continuation.resumeWithException(e)
            override fun onResponse(call: Call, response: Response) =
                response.use { continuation.resume(it.code) }
        })
    }
}

internal const val PROBE_PATH = "/api/catalog-v3/manifest"
internal const val LEGACY_PROBE_PATH = "/api/catalog-v2/manifest"

/** Resposta HTTP não comprova saúde dos containers ou acesso aos streams. */
internal fun serverResponseLabel(code: Int, sentToken: Boolean = false): String = when (code) {
    in 200..299 -> "Servidor respondeu HTTP $code · catálogo liberado para este aparelho"
    401, 403 -> if (sentToken) {
        "Servidor respondeu HTTP $code · token deste aparelho recusado; emita outro no Hub"
    } else {
        "Servidor respondeu HTTP $code · catálogo exige token de aparelho (permissão)"
    }
    in 300..399 -> "Servidor respondeu HTTP $code · confirme o endereço sem redirecionamento"
    else -> "Servidor respondeu HTTP $code · serviço indisponível ou rota incorreta"
}

/**
 * Falha antes de qualquer resposta. Certificado recusado ganha mensagem
 * própria (ATV-10): no Android 7 a causa costuma ser a raiz que falta, e
 * "verifique DNS e VPN" mandava o usuário procurar no lugar errado.
 */
internal fun serverFailureLabel(error: IOException): String = when (error) {
    is javax.net.ssl.SSLException ->
        "Certificado do servidor recusado · use um certificado de autoridade conhecida (ex.: Let's Encrypt)"
    else -> "Servidor não alcançado · verifique DNS, VPN e endereço"
}
