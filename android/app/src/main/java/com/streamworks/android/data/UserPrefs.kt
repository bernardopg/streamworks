package com.streamworks.android.data

import android.content.Context
import com.streamworks.android.catalog.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.Json

/**
 * Favoritos + histórico locais, espelhando os hooks do app desktop
 * (useFavorites/useHistory). Persistência simples via SharedPreferences (JSON).
 */
class UserPrefs(context: Context) {

    private val prefs = context.getSharedPreferences("streamworks_user", Context.MODE_PRIVATE)
    private val json = Json { ignoreUnknownKeys = true }

    private val _favorites = MutableStateFlow(load(KEY_FAVORITES))
    val favorites: StateFlow<List<Channel>> = _favorites.asStateFlow()

    private val _history = MutableStateFlow(load(KEY_HISTORY))
    val history: StateFlow<List<Channel>> = _history.asStateFlow()

    private fun load(key: String): List<Channel> =
        runCatching {
            val raw = prefs.getString(key, null) ?: return emptyList()
            json.decodeFromString<List<Channel>>(raw)
        }.getOrElse { emptyList() }

    private fun save(key: String, list: List<Channel>) {
        prefs.edit().putString(key, json.encodeToString(list)).apply()
    }

    fun isFavorite(id: String): Boolean = _favorites.value.any { it.id == id }

    fun toggleFavorite(channel: Channel) {
        val current = _favorites.value
        val next = if (current.any { it.id == channel.id }) {
            current.filterNot { it.id == channel.id }
        } else {
            listOf(channel) + current.filterNot { it.id == channel.id }
        }
        _favorites.value = next
        save(KEY_FAVORITES, next)
    }

    fun pushHistory(channel: Channel) {
        val next = (listOf(channel) + _history.value.filterNot { it.id == channel.id })
            .take(MAX_HISTORY)
        _history.value = next
        save(KEY_HISTORY, next)
    }

    fun clearHistory() {
        _history.value = emptyList()
        save(KEY_HISTORY, emptyList())
    }

    private companion object {
        const val KEY_FAVORITES = "favorites_v1"
        const val KEY_HISTORY = "history_v1"
        const val MAX_HISTORY = 20
    }
}
