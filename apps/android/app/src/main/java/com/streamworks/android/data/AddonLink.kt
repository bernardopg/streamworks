package com.streamworks.android.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * ADD-05: link de instalação de addon que abriu o app. `streamworks://addon?url=…`
 * (página de configuração de um addon, QR lido pela câmera) ou o
 * `stremio://…/manifest.json` dos sites de addon. O link só preenche o campo da
 * tela Addons; instalar continua sendo um toque, depois de conferir o endereço.
 */
object AddonLink {
    private const val MAX_URL_LENGTH = 4096
    private val pending = MutableStateFlow<String?>(null)
    val flow: StateFlow<String?> = pending.asStateFlow()

    /** URL do addon dentro do link, ou `null` para qualquer outra coisa. */
    fun urlFrom(raw: String?): String? {
        val link = raw?.trim().orEmpty()
        if (link.isEmpty() || link.length > MAX_URL_LENGTH + 64 || link.any { it.isISOControl() }) return null
        val scheme = link.substringBefore(':', "").lowercase()
        if (scheme == "stremio") return link.takeIf { looksLikeAddonUrl(it) }
        if (scheme != "streamworks") return null
        // `streamworks://addon?url=…`: o OkHttp só lê http(s), então a parte
        // depois do esquema vai num endereço sintético para ler a consulta.
        val parsed = ("https:" + link.substringAfter(':')).toHttpUrlOrNull() ?: return null
        if (parsed.host != "addon" || parsed.pathSegments.any { it.isNotEmpty() }) return null
        val url = parsed.queryParameter("url")?.trim().orEmpty()
        if (url.length > MAX_URL_LENGTH || !looksLikeAddonUrl(url)) return null
        if (url.startsWith("http") && (url.toHttpUrlOrNull()?.let { it.username.isNotEmpty() || it.password.isNotEmpty() } != false)) return null
        return url
    }

    fun offer(url: String) { pending.value = url }

    fun take(): String? = pending.value.also { pending.value = null }
}
