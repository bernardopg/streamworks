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
class UserPrefs internal constructor(private val prefs: android.content.SharedPreferences) {

    constructor(context: Context) : this(context.getSharedPreferences("streamworks_user", Context.MODE_PRIVATE))
    private val json = Json { ignoreUnknownKeys = true }

    private val _favorites = MutableStateFlow(load(KEY_FAVORITES))
    val favorites: StateFlow<List<Channel>> = _favorites.asStateFlow()

    private val _history = MutableStateFlow(load(KEY_HISTORY))
    val history: StateFlow<List<Channel>> = _history.asStateFlow()

    private val _searchHistory = MutableStateFlow(loadStrings(KEY_SEARCH))
    val searchHistory: StateFlow<List<String>> = _searchHistory.asStateFlow()

    private val _reportedUrls = MutableStateFlow(loadStrings(KEY_REPORTED).toHashSet())
    val reportedUrls: StateFlow<Set<String>> = _reportedUrls.asStateFlow()

    /**
     * HUB-F5-ANDROID: carimbo (ms) da última mudança local de favoritos ou
     * recentes. Compara com o `updated_at` do Hub: a escrita mais nova vence.
     */
    private val _updatedAt = MutableStateFlow(prefs.getLong(KEY_UPDATED_AT, 0L))
    val updatedAt: StateFlow<Long> = _updatedAt.asStateFlow()

    private fun touch(now: Long = System.currentTimeMillis()) {
        // Monotônico: relógio do aparelho atrasado não pode "voltar" o carimbo.
        val next = maxOf(now, _updatedAt.value + 1)
        _updatedAt.value = next
        prefs.edit { putLong(KEY_UPDATED_AT, next) }
    }

    /** Adota o documento do Hub sem gerar novo carimbo local. */
    fun adoptRemote(favorites: List<Channel>, history: List<Channel>, updatedAt: Long) {
        val nextFavorites = favorites.distinctBy { it.id }
        val nextHistory = history.distinctBy { it.id }.take(MAX_HISTORY)
        _favorites.value = nextFavorites
        _history.value = nextHistory
        save(KEY_FAVORITES, nextFavorites)
        save(KEY_HISTORY, nextHistory)
        _updatedAt.value = updatedAt
        prefs.edit { putLong(KEY_UPDATED_AT, updatedAt) }
    }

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
        touch()
    }

    /** [replaces]: outros ids do mesmo título, que saem da lista para ele não aparecer duas vezes. */
    fun pushHistory(channel: Channel, replaces: Set<String> = emptySet()) {
        val next = (listOf(channel) + _history.value.filterNot { it.id == channel.id || it.id in replaces })
            .take(MAX_HISTORY)
        _history.value = next
        save(KEY_HISTORY, next)
        touch()
    }

    fun clearHistory() {
        _history.value = emptyList()
        save(KEY_HISTORY, emptyList())
        touch()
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
        const val KEY_UPDATED_AT = "library_updated_at_v1"
        const val MAX_HISTORY = 20
        const val MAX_SEARCH = 12
    }
}
