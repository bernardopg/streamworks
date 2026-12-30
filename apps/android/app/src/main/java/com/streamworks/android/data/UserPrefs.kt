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
        forgetFavoritesRead()
    }

    /**
     * Junta os favoritos do servidor com o que mudou aqui desde a última lista
     * lida dele, como `rebaseFavorites` no Hub. Sem isso, um aparelho atrasado
     * que só abriu um canal mandava a lista velha e apagava os favoritos feitos
     * nos outros. Sem saber o que ele já leu daquele servidor, nada conta como
     * exclusão. Os recentes seguem a regra do documento: vale o mais novo.
     */
    internal fun mergeRemote(server: String, remote: RemotePreferences) {
        // Marca zero é servidor sem documento: a lista vazia dele não quer
        // dizer que a pessoa desmarcou tudo.
        val read = if (remote.updatedAt == 0L) emptySet() else ids(KEY_FAVORITES_READ, server)
        // Envio sem resposta: o que ele levava e saiu daqui depois é exclusão.
        val sent = if (remote.updatedAt == 0L) emptySet() else ids(KEY_FAVORITES_SENT, server)
        val here = _favorites.value.mapTo(HashSet()) { it.id }
        val there = remote.favorites.mapTo(HashSet()) { it.id }
        val kept = remote.favorites.filter { it.id in here || (it.id !in read && it.id !in sent) }
        // No limite, quem fica de fora é o que ainda não foi gravado.
        val added = _favorites.value.filter { it.id !in there && it.id !in read }
            .take((PreferencesDocument.MAX_FAVORITES - remote.unread - kept.size).coerceAtLeast(0))
        val favorites = added + kept
        val newer = remote.updatedAt > _updatedAt.value
        val history = if (newer) remote.history.take(MAX_HISTORY) else _history.value
        val stamp = when {
            // Já à frente do servidor: outra marca aqui pediria novo envio a
            // cada tentativa recusada.
            _updatedAt.value > remote.updatedAt -> _updatedAt.value
            added.isNotEmpty() || kept.size != remote.favorites.size ->
                maxOf(System.currentTimeMillis(), remote.updatedAt + 1)
            else -> remote.updatedAt
        }
        _favorites.value = favorites
        _history.value = history
        prefs.edit {
            putString(KEY_FAVORITES, json.encodeToString(favorites))
            putString(KEY_HISTORY, json.encodeToString(history))
            putLong(KEY_UPDATED_AT, stamp)
            putIds(KEY_FAVORITES_READ, server, there)
            remove(KEY_FAVORITES_SENT)
        }
        _updatedAt.value = stamp
    }

    /** Antes de enviar: a resposta pode se perder depois de o servidor gravar. */
    internal fun favoritesSending(server: String, sent: List<Channel>) =
        prefs.edit { putIds(KEY_FAVORITES_SENT, server, sent.map { it.id }) }

    /** O servidor gravou [sent]. A lista de agora pode já ser outra. */
    internal fun favoritesSaved(server: String, sent: List<Channel>) =
        prefs.edit { putIds(KEY_FAVORITES_READ, server, sent.map { it.id }); remove(KEY_FAVORITES_SENT) }

    /** Num servidor sem `revision` a lista muda sem passar por aqui, e a lida deixa de valer. */
    internal fun forgetFavoritesRead() = prefs.edit { remove(KEY_FAVORITES_READ); remove(KEY_FAVORITES_SENT) }

    private fun ids(key: String, server: String): Set<String> =
        loadStrings(key).takeIf { it.firstOrNull() == server }?.drop(1)?.toSet().orEmpty()

    private fun android.content.SharedPreferences.Editor.putIds(key: String, server: String, ids: Collection<String>) {
        putString(key, json.encodeToString(listOf(server) + ids))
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
        const val KEY_FAVORITES_READ = "favorites_read_v1"
        const val KEY_FAVORITES_SENT = "favorites_sent_v1"
        const val KEY_HISTORY = "history_v1"
        const val KEY_SEARCH = "search_v1"
        const val KEY_REPORTED = "reported_v1"
        const val KEY_UPDATED_AT = "library_updated_at_v1"
        const val MAX_HISTORY = 20
        const val MAX_SEARCH = 12
    }
}
