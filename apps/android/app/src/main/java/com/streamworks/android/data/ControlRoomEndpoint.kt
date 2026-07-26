package com.streamworks.android.data

import android.content.Context
import androidx.core.content.edit
import com.streamworks.android.BuildConfig
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.net.URI

/**
 * M2-ENDPOINT: configuração em runtime do Control Room.
 *
 * O release conectado dependia de `-PstreamworksCatalogUrl` em tempo de build,
 * o que só funciona para `127.0.0.1` no emulador — um dispositivo físico não
 * tem como alcançar o Hub sem reinstalar o APK. Aqui a URL passa a ser editável
 * e persistida, com validação estrita antes de gravar.
 */
class ControlRoomEndpoint(context: Context) {

    private val prefs =
        context.getSharedPreferences("streamworks_endpoint", Context.MODE_PRIVATE)

    private val _url = MutableStateFlow(readPersisted())

    /** URL base normalizada, ou vazio quando o app está standalone. */
    val url: StateFlow<String> = _url.asStateFlow()

    private fun readPersisted(): String {
        if (prefs.contains(KEY_URL)) return prefs.getString(KEY_URL, "").orEmpty()
        // Primeira execução: o valor de build vira semente, para não quebrar
        // instalações que já dependiam de -PstreamworksCatalogUrl.
        val seed = BuildConfig.STREAMWORKS_CATALOG_URL.trim()
        if (seed.isBlank()) return ""
        return normalize(seed, allowCleartext = true).getOrElse { "" }
    }

    /** True quando há endpoint configurado; caso contrário o app é standalone. */
    fun isConnected(): Boolean = _url.value.isNotBlank()

    /**
     * Valida e persiste. Devolve a URL normalizada ou o motivo da recusa; uma
     * URL inválida nunca é gravada.
     */
    fun save(raw: String, allowCleartext: Boolean = false): Result<String> {
        val normalized = normalize(raw, allowCleartext)
        normalized.onSuccess { value ->
            prefs.edit { putString(KEY_URL, value) }
            _url.value = value
        }
        return normalized
    }

    /** Volta ao modo standalone: o catálogo passa a vir das fontes embarcadas. */
    fun clear() {
        prefs.edit { putString(KEY_URL, "") }
        _url.value = ""
    }

    companion object {
        private const val KEY_URL = "control_room_url_v1"

        /**
         * Normaliza a URL base do Control Room.
         *
         * Recusa credencial embutida, esquema fora de http/https, host ausente
         * e porta fora de faixa. `http://` exige [allowCleartext] explícito: um
         * endpoint de LAN é uma decisão do operador, não um downgrade silencioso
         * de `https://`.
         */
        fun normalize(raw: String, allowCleartext: Boolean = false): Result<String> {
            val trimmed = raw.trim().trimEnd('/')
            if (trimmed.isEmpty()) {
                return Result.failure(IllegalArgumentException("URL vazia"))
            }
            val uri = runCatching { URI(trimmed) }.getOrElse {
                return Result.failure(IllegalArgumentException("URL malformada"))
            }
            val scheme = uri.scheme?.lowercase()
            if (scheme != "http" && scheme != "https") {
                return Result.failure(
                    IllegalArgumentException("use http:// ou https:// no início")
                )
            }
            if (scheme == "http" && !allowCleartext) {
                return Result.failure(
                    IllegalArgumentException("http exige confirmar rede local")
                )
            }
            val host = uri.host
            if (host.isNullOrBlank()) {
                return Result.failure(IllegalArgumentException("host ausente"))
            }
            if (!uri.userInfo.isNullOrBlank()) {
                // Credencial em URL vaza em log, backup e diagnóstico.
                return Result.failure(
                    IllegalArgumentException("credencial na URL não é aceita")
                )
            }
            if (uri.port != -1 && uri.port !in 1..65535) {
                return Result.failure(IllegalArgumentException("porta inválida"))
            }
            if (!uri.query.isNullOrBlank() || !uri.fragment.isNullOrBlank()) {
                return Result.failure(
                    IllegalArgumentException("informe só o endereço base, sem ? ou #")
                )
            }
            val port = if (uri.port == -1) "" else ":${uri.port}"
            val path = uri.path.orEmpty().trimEnd('/')
            return Result.success("$scheme://$host$port$path")
        }
    }
}
