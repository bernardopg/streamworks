package com.streamworks.android.player

/** Recriar a superfície (PiP/rotação) não é um pedido de retry. */
internal fun shouldReplaceMedia(
    url: String, reloadToken: Long, currentUrl: String?, currentReloadToken: Long, hasMedia: Boolean,
): Boolean = !hasMedia || url != currentUrl || reloadToken != currentReloadToken

private val XTREAM_LIVE_TS = Regex("^/(?:live/)?[^/]+/[^/]+/\\d+\\.ts$", RegexOption.IGNORE_CASE)

/**
 * `.m3u8` equivalente de um live Xtream `/[live/]usuario/senha/id.ts`.
 *
 * Contas com mais conexões ativas que o limite têm o TS derrubado em 2–3 s
 * (medido em 2026-10-15); o HLS do mesmo painel sustentou 90 s sem falha.
 */
internal fun xtreamHlsCandidate(url: String): String? {
    val uri = runCatching { java.net.URI(url) }.getOrNull() ?: return null
    val path = uri.rawPath ?: return null
    if (uri.scheme?.lowercase() !in setOf("http", "https") || !XTREAM_LIVE_TS.matches(path)) return null
    return java.net.URI(uri.scheme, uri.rawAuthority, null, null, null).toString() +
        path.dropLast(3) + ".m3u8" + (uri.rawQuery?.let { "?$it" } ?: "")
}

/** Reaberturas seguidas de um TS live que termina sem nunca voltar a tocar. */
internal const val MAX_LIVE_TS_REOPENS = 6
