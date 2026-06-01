package com.streamworks.android.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.streamworks.android.catalog.CatalogRepository
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.UserPrefs
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class CatalogViewModel(app: Application) : AndroidViewModel(app) {

    private val repo = CatalogRepository(app)
    val prefs = UserPrefs(app)

    val snapshot: StateFlow<CatalogSnapshot?> = repo.snapshot
    val progress: StateFlow<SyncProgress> = repo.progress

    val favorites = prefs.favorites
    val history = prefs.history

    private val _selectedCategory = MutableStateFlow<String?>(null)
    val selectedCategory: StateFlow<String?> = _selectedCategory.asStateFlow()

    private val _query = MutableStateFlow("")
    val query: StateFlow<String> = _query.asStateFlow()

    private val _nowPlaying = MutableStateFlow<PlayerRequest?>(null)
    val nowPlaying: StateFlow<PlayerRequest?> = _nowPlaying.asStateFlow()

    private val _searchOpen = MutableStateFlow(false)
    val searchOpen: StateFlow<Boolean> = _searchOpen.asStateFlow()

    fun openSearch() { _searchOpen.value = true }
    fun closeSearch() { _searchOpen.value = false; _query.value = "" }

    /** Itens do hero = grupos da categoria "destaque". */
    fun heroItems(snap: CatalogSnapshot): List<ChannelGroup> =
        snap.groupsByCategory["destaque"].orEmpty()

    init {
        viewModelScope.launch {
            val hadCache = repo.loadCached()
            // Sincroniza sempre na primeira abertura; se já tinha cache, atualiza em segundo plano.
            if (!hadCache) repo.sync()
        }
    }

    fun sync() {
        viewModelScope.launch { repo.sync() }
    }

    fun selectCategory(slug: String?) { _selectedCategory.value = slug }
    fun setQuery(q: String) { _query.value = q }

    fun play(group: ChannelGroup) {
        _nowPlaying.value = PlayerRequest(group = group, variant = group.primary)
        prefs.pushHistory(group.primary.toChannel())
    }

    fun playVariant(group: ChannelGroup, variantUrl: String) {
        val v = group.variants.firstOrNull { it.url == variantUrl } ?: group.primary
        _nowPlaying.value = PlayerRequest(group = group, variant = v)
        prefs.pushHistory(v.toChannel())
    }

    fun closePlayer() { _nowPlaying.value = null }

    fun toggleFavorite(channel: Channel) = prefs.toggleFavorite(channel)
    fun isFavorite(id: String) = prefs.isFavorite(id)

    /** Busca global em todos os grupos do catálogo (usado quando query != ""). */
    fun searchGroups(snap: CatalogSnapshot, q: String): List<ChannelGroup> {
        val needle = q.lowercase()
        val seen = HashSet<String>()
        val out = ArrayList<ChannelGroup>()
        for (groups in snap.groupsByCategory.values) {
            for (g in groups) {
                if (g.key in seen) continue
                val match = g.display_name.lowercase().contains(needle) ||
                    g.group.lowercase().contains(needle) ||
                    g.variants.any { it.source.lowercase().contains(needle) }
                if (match) { seen.add(g.key); out.add(g) }
            }
        }
        return out
    }

    val isSyncing: Boolean
        get() = progress.value.phase == SyncPhase.FETCHING || progress.value.phase == SyncPhase.BUILDING
}

data class PlayerRequest(
    val group: ChannelGroup,
    val variant: com.streamworks.android.catalog.ChannelVariant,
)

private fun com.streamworks.android.catalog.ChannelVariant.toChannel() = Channel(
    id = id, title = title, url = url, logo = logo, group = group,
    source = source, quality = quality, tvg_id = tvg_id,
)
