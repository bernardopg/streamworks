package com.streamworks.android.player

import android.content.Context
import androidx.core.content.edit
import java.security.MessageDigest

/** Só hash da URL e posição; nenhum segredo ou título é persistido neste histórico. */
internal class PlaybackProgress(context: Context) {
    private val preferences = context.getSharedPreferences("streamworks_vod_progress", Context.MODE_PRIVATE)
    private fun key(url: String) = MessageDigest.getInstance("SHA-256").digest(url.toByteArray()).joinToString("") { "%02x".format(it) }
    fun read(url: String): Long = preferences.getLong(key(url), 0).coerceAtLeast(0)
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
