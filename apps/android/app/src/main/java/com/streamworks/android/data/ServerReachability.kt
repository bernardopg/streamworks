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

/** Sonda explícita, sem token, redirects ou download do catálogo/log de operações. */
internal object ServerReachability {
    private val client = OkHttpClient.Builder()
        .callTimeout(6, TimeUnit.SECONDS)
        .followRedirects(false)
        .followSslRedirects(false)
        .build()

    suspend fun check(base: String): String {
        val normalized = ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrNull()
            ?: return "Configure um endereço válido primeiro"
        return suspendCancellableCoroutine { continuation ->
            val call = client.newCall(Request.Builder().url("$normalized/api/status").build())
            continuation.invokeOnCancellation { call.cancel() }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    continuation.resume(serverFailureLabel(e))
                }
                override fun onResponse(call: Call, response: Response) {
                    response.use { continuation.resume(serverResponseLabel(it.code)) }
                }
            })
        }
    }
}

/** Resposta HTTP não comprova saúde dos containers ou acesso aos streams. */
internal fun serverResponseLabel(code: Int): String = when (code) {
    in 200..299 -> "Servidor respondeu HTTP $code · veja operações no Hub"
    401, 403 -> "Servidor respondeu HTTP $code · autenticação/permissão necessária"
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
