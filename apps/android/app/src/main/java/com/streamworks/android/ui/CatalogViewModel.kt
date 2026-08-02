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
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.data.DiagnosticsShare
import com.streamworks.android.data.UserPrefs
import com.streamworks.android.data.ControlRoomEndpoint
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.text.Normalizer
import java.util.Locale

class CatalogViewModel(app: Application) : AndroidViewModel(app) {

    private val repo = CatalogRepository(app)
    val prefs = UserPrefs(app)

    val snapshot: StateFlow<CatalogSnapshot?> = repo.snapshot
    val progress: StateFlow<SyncProgress> = repo.progress

    /** M2-ENDPOINT: URL do Control Room configurada, ou vazio se standalone. */
    val controlRoomUrl: StateFlow<String> = repo.controlRoom.url
    val catalogTokenConfigured: StateFlow<Boolean> = repo.catalogCredentials.configured

    private val _endpointError = MutableStateFlow<String?>(null)
    val endpointError: StateFlow<String?> = _endpointError.asStateFlow()

    /**
     * Persiste a URL do Control Room e ressincroniza. URL inválida não é
     * gravada: o erro volta em [endpointError] e o catálogo atual fica intacto.
     */
    fun saveControlRoomUrl(raw: String, allowCleartext: Boolean, token: String = "") {
        val normalized = ControlRoomEndpoint.normalize(raw, allowCleartext)
        if (normalized.isFailure) {
            _endpointError.value = normalized.exceptionOrNull()?.message ?: "URL inválida"
            return
        }
        if (token.isNotBlank()) {
            val saved = repo.catalogCredentials.save(token)
            if (saved.isFailure) {
                _endpointError.value = saved.exceptionOrNull()?.message ?: "Token inválido"
                return
            }
        }
        repo.controlRoom.save(raw, allowCleartext)
            .onSuccess {
                _endpointError.value = null
                DiagnosticsLogger.log(
                    "endpoint",
                    "control_room_saved",
                    mapOf("cleartext" to allowCleartext.toString()),
                )
                sync()
            }
            .onFailure { _endpointError.value = it.message ?: "URL inválida" }
    }

    /** Volta ao modo standalone e reconstrói do catálogo embarcado. */
    fun clearControlRoomUrl() {
        repo.controlRoom.clear()
        repo.catalogCredentials.clear()
        _endpointError.value = null
        DiagnosticsLogger.log("endpoint", "control_room_cleared")
        sync()
    }

    val favorites = prefs.favorites
    val history = prefs.history
    val searchHistory = prefs.searchHistory
    val reportedUrls = prefs.reportedUrls

    private val _selectedCategory = MutableStateFlow<String?>(null)
    val selectedCategory: StateFlow<String?> = _selectedCategory.asStateFlow()

    private val _selectedSection = MutableStateFlow<String?>(null)
    val selectedSection: StateFlow<String?> = _selectedSection.asStateFlow()

    private val _homeFocus = MutableStateFlow<HomeFocus?>(null)
    val homeFocus: StateFlow<HomeFocus?> = _homeFocus.asStateFlow()

    private val _query = MutableStateFlow("")
    val query: StateFlow<String> = _query.asStateFlow()

    private val _qualityFilter = MutableStateFlow<String?>(null)
    val qualityFilter: StateFlow<String?> = _qualityFilter.asStateFlow()

    fun setQualityFilter(q: String?) {
        _qualityFilter.value = q
        DiagnosticsLogger.log("ui", "quality_filter_changed", mapOf("quality" to (q ?: "all")))
    }

    private val _nowPlaying = MutableStateFlow<PlayerRequest?>(null)
    val nowPlaying: StateFlow<PlayerRequest?> = _nowPlaying.asStateFlow()

    private val _details = MutableStateFlow<ChannelGroup?>(null)
    val details: StateFlow<ChannelGroup?> = _details.asStateFlow()

    private val _searchOpen = MutableStateFlow(false)
    val searchOpen: StateFlow<Boolean> = _searchOpen.asStateFlow()

    fun openSearch() {
        _searchOpen.value = true
        DiagnosticsLogger.log("ui", "search_opened")
    }
    fun closeSearch() {
        _searchOpen.value = false
        _query.value = ""
        DiagnosticsLogger.log("ui", "search_closed")
    }

    /** Itens do hero = grupos da categoria "destaque". */
    fun heroItems(snap: CatalogSnapshot): List<ChannelGroup> =
        snap.groupsByCategory["destaque"].orEmpty()

    init {
        viewModelScope.launch {
            repo.loadCached()
            // Mesmo com cache, atualiza em segundo plano para não perpetuar listas obsoletas.
            repo.sync()
        }
    }

    fun sync() {
        DiagnosticsLogger.log("ui", "sync_requested")
        viewModelScope.launch { repo.sync() }
    }

    fun selectCategory(slug: String?) {
        _selectedCategory.value = slug
        _selectedSection.value = null
        _homeFocus.value = null
    }

    fun selectSection(title: String?) { _selectedSection.value = title }
    fun showFavorites() {
        _selectedCategory.value = null
        _selectedSection.value = null
        _homeFocus.value = HomeFocus.FAVORITES
    }
    fun showRecents() {
        _selectedCategory.value = null
        _selectedSection.value = null
        _homeFocus.value = HomeFocus.RECENTS
    }
    fun setQuery(q: String) { _query.value = q }
    fun submitSearch() {
        prefs.pushSearch(_query.value)
        DiagnosticsLogger.log("ui", "search_submitted", mapOf("length" to _query.value.length.toString()))
    }
    fun clearSearchHistory() {
        prefs.clearSearchHistory()
        DiagnosticsLogger.log("ui", "search_history_cleared")
    }
    fun reportBadSource(url: String) {
        prefs.reportBadSource(url)
        DiagnosticsLogger.log("player", "source_reported", mapOf("url_hash" to url.hashCode().toString()))
    }
    fun exportDiagnostics() {
        DiagnosticsShare.share(getApplication())
    }

    fun play(group: ChannelGroup) {
        val best = group.variants.firstOrNull { !prefs.isReported(it.url) } ?: group.primary
        _nowPlaying.value = PlayerRequest(group = group, variant = best)
        prefs.pushHistory(best.toChannel())
        DiagnosticsLogger.log(
            "player",
            "play_requested",
            mapOf(
                "channel" to group.display_name,
                "variants" to group.variant_count.toString(),
                "quality" to best.quality,
                "source" to best.source,
            ),
        )
    }

    fun playVariant(group: ChannelGroup, variantUrl: String) {
        val v = group.variants.firstOrNull { it.url == variantUrl } ?: group.primary
        _nowPlaying.value = PlayerRequest(group = group, variant = v)
        prefs.pushHistory(v.toChannel())
        DiagnosticsLogger.log(
            "player",
            "variant_selected",
            mapOf(
                "channel" to group.display_name,
                "quality" to v.quality,
                "source" to v.source,
                "url_hash" to v.url.hashCode().toString(),
            ),
        )
    }

    fun retryPlayer() {
        val current = _nowPlaying.value ?: return
        _nowPlaying.value = current.copy(reloadToken = current.reloadToken + 1)
        DiagnosticsLogger.log("player", "retry_requested", mapOf("url_hash" to current.variant.url.hashCode().toString()))
    }

    fun closePlayer() {
        _nowPlaying.value = null
        DiagnosticsLogger.log("player", "closed")
    }

    fun openDetails(group: ChannelGroup) { _details.value = group }
    fun closeDetails() { _details.value = null }
    fun playFromDetails(group: ChannelGroup) { _details.value = null; play(group) }

    fun toggleFavorite(channel: Channel) {
        prefs.toggleFavorite(channel)
        DiagnosticsLogger.log(
            "ui",
            "favorite_toggled",
            mapOf("channel" to channel.title, "source" to channel.source),
        )
    }
    fun isFavorite(id: String) = prefs.isFavorite(id)

    fun searchGroups(snap: CatalogSnapshot, q: String, quality: String?): List<ChannelGroup> {
        val needle = normalizeText(q)
        val seen = HashSet<String>()
        val scored = ArrayList<Pair<ChannelGroup, Int>>()
        for (groups in snap.groupsByCategory.values) {
            for (g in groups) {
                if (g.key in seen) continue
                if (quality != null && quality !in g.qualities) continue
                val score = fuzzyScore(g, needle)
                if (score > 0) {
                    seen.add(g.key)
                    scored.add(g to score)
                }
            }
        }
        return scored.sortedByDescending { it.second }.map { it.first }
    }

    private fun fuzzyScore(g: ChannelGroup, needle: String): Int {
        val exact = searchScore(g, needle)
        if (exact > 0) return exact
        if (needle.length < 3) return 0
        val name = normalizeText(g.display_name)
        return if (subsequenceMatch(name, needle)) 5 else 0
    }

    private fun subsequenceMatch(haystack: String, needle: String): Boolean {
        var i = 0
        for (c in haystack) {
            if (i < needle.length && c == needle[i]) i++
            if (i == needle.length) return true
        }
        return i == needle.length
    }

    private fun searchScore(g: ChannelGroup, needle: String): Int {
        if (needle.isBlank()) return 0
        val name = normalizeText(g.display_name)
        val brand = normalizeText(g.brand)
        val group = normalizeText(g.group)
        return when {
            name == needle -> 100
            name.startsWith(needle) -> 80
            brand.startsWith(needle) -> 70
            name.contains(needle) -> 50
            brand.contains(needle) -> 40
            group.contains(needle) -> 25
            g.variants.any { normalizeText(it.source).contains(needle) } -> 10
            else -> 0
        }
    }

    fun sectionsFor(slug: String, groups: List<ChannelGroup>): List<Pair<String, List<ChannelGroup>>> {
        val rules = SECTION_RULES[slug] ?: return listOf("" to groups)
        val buckets = LinkedHashMap<String, MutableList<ChannelGroup>>()
        rules.forEach { buckets[it.title] = ArrayList() }
        val others = ArrayList<ChannelGroup>()
        for (g in groups) {
            val hay = normalizeText("${g.display_name} ${g.brand} ${g.group}")
            val rule = rules.firstOrNull { r -> r.keywords.any { it in hay } }
            if (rule != null) buckets[rule.title]!!.add(g) else others.add(g)
        }
        val out = ArrayList<Pair<String, List<ChannelGroup>>>()
        for (r in rules) {
            val items = buckets[r.title]!!
            if (items.isNotEmpty()) out.add(r.title to items)
        }
        if (others.isNotEmpty()) out.add("Outros" to others)
        return out
    }

    private data class SectionRule(val title: String, val keywords: List<String>)

    private companion object {
        val SECTION_RULES: Map<String, List<SectionRule>> = mapOf(
            "esportes" to listOf(
                SectionRule("ESPN", listOf("espn")),
                SectionRule("SporTV", listOf("sportv", "sport tv")),
                SectionRule("Premiere", listOf("premiere")),
                SectionRule("Combate", listOf("combate")),
                SectionRule("UFC", listOf("ufc", "fight pass")),
                SectionRule("Band Sports", listOf("bandsport", "band sport")),
                SectionRule("Canal Off", listOf("canal off", "off")),
                SectionRule("TNT Sports", listOf("tnt sport", "tnt sports", "esporte interativo")),
                SectionRule("DAZN", listOf("dazn")),
                SectionRule("NBA / Basquete", listOf("nba", "basquete", "basketball")),
                SectionRule("Futebol", listOf("futebol", "football", "soccer", "liga", "league", "champions", "copa", "cup")),
                SectionRule("Fórmula / Motor", listOf("f1", "formula", "motor", "moto", "nascar", "wec")),
                SectionRule("Luta", listOf("wwe", "boxing", "boxe", "mma", "wrestling")),
            ),
            "noticias" to listOf(
                SectionRule("GloboNews", listOf("globonews", "globo news")),
                SectionRule("CNN", listOf("cnn")),
                SectionRule("Band News", listOf("bandnews", "band news")),
                SectionRule("Record News", listOf("record news")),
                SectionRule("Jovem Pan", listOf("jovem pan", "jp news")),
                SectionRule("Internacional", listOf("bbc", "euronews", "france 24", "al jazeera", "sky news", "dw")),
            ),
            "infantil" to listOf(
                SectionRule("Cartoon / Boomerang", listOf("cartoon", "boomerang")),
                SectionRule("Disney", listOf("disney")),
                SectionRule("Nickelodeon", listOf("nick", "nickelodeon")),
                SectionRule("Discovery Kids", listOf("discovery kids", "discoverykids")),
                SectionRule("Gloob", listOf("gloob")),
            ),
            "filmes-series" to listOf(
                SectionRule("Telecine", listOf("telecine")),
                SectionRule("HBO / Max", listOf("hbo", "max")),
                SectionRule("Megapix", listOf("megapix")),
                SectionRule("Universal / Studio", listOf("universal", "studio", "warner", "sony", "paramount", "fox", "axn", "tnt")),
                SectionRule("Space / TBS", listOf("space", "tbs")),
            ),
        )
    }

    private fun normalizeText(s: String): String =
        Normalizer.normalize(s.lowercase(Locale.ROOT), Normalizer.Form.NFKD)
            .replace(Regex("\\p{Mn}+"), "")
            .trim()

    val isSyncing: Boolean
        get() = progress.value.phase == SyncPhase.FETCHING || progress.value.phase == SyncPhase.BUILDING
}

data class PlayerRequest(
    val group: ChannelGroup,
    val variant: com.streamworks.android.catalog.ChannelVariant,
    val reloadToken: Long = 0,
)

enum class HomeFocus { FAVORITES, RECENTS }
