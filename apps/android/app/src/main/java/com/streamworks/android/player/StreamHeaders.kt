package com.streamworks.android.player

import java.net.URLDecoder
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import java.nio.charset.StandardCharsets

/** Só metadados de reprodução; nunca Host/Authorization/headers de transporte. */
object StreamHeaders {
    private val names = mapOf("user-agent" to "User-Agent", "referer" to "Referer", "referrer" to "Referer", "origin" to "Origin", "cookie" to "Cookie")
    fun sameOrigin(original: String, destination: String): Boolean {
        val source = original.toHttpUrlOrNull() ?: return false
        val target = destination.toHttpUrlOrNull() ?: return false
        return source.scheme == target.scheme && source.host == target.host && source.port == target.port
    }

    fun sanitize(input: Map<String, String>): Map<String, String> = buildMap {
        input.forEach { (raw, value) ->
            val name = names[raw.trim().lowercase().removePrefix("http-")] ?: return@forEach
            val clean = value.trim().removeSurrounding("\"")
            if (clean.isNotEmpty() && clean.length <= 2048 && clean.none { it.code < 32 || it.code >= 127 }) put(name, clean)
        }
    }
    fun parse(value: String): Map<String, String> = sanitize(value.split('&').mapNotNull { part ->
        if (!part.contains('=')) return@mapNotNull null
        runCatching {
            URLDecoder.decode(part.substringBefore('='), StandardCharsets.UTF_8.name()) to
                URLDecoder.decode(part.substringAfter('='), StandardCharsets.UTF_8.name())
        }.getOrNull()
    }.toMap())
    fun splitUrl(value: String): Pair<String, Map<String, String>> =
        value.substringBefore('|') to if (value.contains('|')) parse(value.substringAfter('|')) else emptyMap()
}
