package com.streamworks.android.player

import android.content.Context
import androidx.core.content.edit
import java.security.MessageDigest

/** Só hash da URL e posição; nenhum segredo ou título é persistido neste histórico. */
internal class PlaybackProgress(context: Context) {
    private val preferences = context.getSharedPreferences("streamworks_vod_progress", Context.MODE_PRIVATE)
    private fun key(url: String) = MessageDigest.getInstance("SHA-256").digest(url.toByteArray()).joinToString("") { "%02x".format(it) }
    fun read(url: String): Long = preferences.getLong(key(url), 0).coerceAtLeast(0)
    /**
     * Posição do título [key]. Sem registro próprio, adota o de uma das
     * fontes dele em [aliases] e o apaga lá: quem termina o filme não volta a
     * encontrar o ponto antigo.
     */
    fun claim(key: String, aliases: List<String>): Long {
        if (preferences.contains(key(key))) return read(key)
        val alias = aliases.firstOrNull { it != key && read(it) > 0 } ?: return 0
        val position = read(alias)
        preferences.edit { putLong(key(key), position); remove(key(alias)) }
        return position
    }
    fun save(url: String, position: Long, duration: Long) {
        preferences.edit {
            putLong(key(url), resumePosition(position, duration))
            // Mantém o histórico limitado sem guardar URLs como chaves.
            preferences.all.keys.filter { it != key(url) }.take((preferences.all.size - 255).coerceAtLeast(0)).forEach { remove(it) }
        }
    }
}

internal fun resumePosition(position: Long, duration: Long): Long = when {
    position < 5000 -> 0
    duration > 0 && position >= duration - 30_000 -> 0
    else -> position.coerceAtMost(7 * 24 * 60 * 60 * 1000L)
}
