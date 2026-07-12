package com.streamworks.android.data

import android.content.Context
import androidx.core.content.edit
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

    private val _searchHistory = MutableStateFlow(loadStrings(KEY_SEARCH))
    val searchHistory: StateFlow<List<String>> = _searchHistory.asStateFlow()

    private val _reportedUrls = MutableStateFlow(loadStrings(KEY_REPORTED).toHashSet())
    val reportedUrls: StateFlow<Set<String>> = _reportedUrls.asStateFlow()

    private fun load(key: String): List<Channel> =
        runCatching {
            val raw = prefs.getString(key, null) ?: return emptyList()
            json.decodeFromString<List<Channel>>(raw)
        }.getOrElse { emptyList() }

    private fun save(key: String, list: List<Channel>) {
        prefs.edit { putString(key, json.encodeToString(list)) }
    }

    private fun loadStrings(key: String): List<String> =
        runCatching {
            val raw = prefs.getString(key, null) ?: return emptyList()
            json.decodeFromString<List<String>>(raw)
        }.getOrElse { emptyList() }

    private fun saveStrings(key: String, list: List<String>) {
        prefs.edit { putString(key, json.encodeToString(list)) }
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

    fun pushSearch(term: String) {
        val t = term.trim()
        if (t.isBlank()) return
        val next = (listOf(t) + _searchHistory.value.filterNot { it.equals(t, ignoreCase = true) })
            .take(MAX_SEARCH)
        _searchHistory.value = next
        saveStrings(KEY_SEARCH, next)
    }

    fun clearSearchHistory() {
        _searchHistory.value = emptyList()
        saveStrings(KEY_SEARCH, emptyList())
    }

    fun reportBadSource(url: String) {
        if (url.isBlank()) return
        val next = (_reportedUrls.value + url)
        _reportedUrls.value = next.toHashSet()
        saveStrings(KEY_REPORTED, next.toList())
    }

    fun isReported(url: String): Boolean = url in _reportedUrls.value

    private companion object {
        const val KEY_FAVORITES = "favorites_v1"
        const val KEY_HISTORY = "history_v1"
        const val KEY_SEARCH = "search_v1"
        const val KEY_REPORTED = "reported_v1"
        const val MAX_HISTORY = 20
        const val MAX_SEARCH = 12
    }
}
