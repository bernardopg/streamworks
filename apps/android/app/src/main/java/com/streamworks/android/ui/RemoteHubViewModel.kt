package com.streamworks.android.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.PipelineStats
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.VodSeason
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

data class RemoteHubState(
    val kind: String = "movies", val query: String = "", val offset: Int = 0, val total: Int = 0,
    val loading: Boolean = false, val error: String? = null, val items: List<VodTitle> = emptyList(),
    val series: VodTitle? = null, val seasons: List<VodSeason> = emptyList(), val season: Int? = null,
    val stats: PipelineStats? = null, val message: String? = null,
)

class RemoteHubViewModel(app: Application) : AndroidViewModel(app) {
    private val mutable = MutableStateFlow(RemoteHubState())
    val state = mutable.asStateFlow()
    private var client: RemoteHubClient? = null
    private var job: Job? = null

    /** `stats` abre Estatísticas; qualquer outro destino abre o Cinema. */
    fun connect(base: String, destination: String) {
        job?.cancel()
        client = null
        mutable.value = RemoteHubState()
        if (base.isBlank()) {
            mutable.value = mutable.value.copy(error = "Configure o servidor em Conexões para ver o Cinema e as Estatísticas.")
            return
        }
        // Mesmo bearer do catálogo: pelo gateway, VOD e estatísticas exigem a credencial do aparelho.
        val store = CatalogCredentialStore(getApplication())
        client = try { RemoteHubClient(base) { store.bearerToken() } }
        catch (_: Exception) { mutable.value = mutable.value.copy(error = "Endereço do servidor inválido"); return }
        if (destination == "stats") loadStats() else load()
    }
    fun disconnect() { job?.cancel(); job = null }
    fun load(kind: String = state.value.kind, query: String = state.value.query, offset: Int = 0) {
        val api = client ?: return
        job?.cancel()
        mutable.value = state.value.copy(kind = kind, query = query, offset = offset, series = null, seasons = emptyList(), items = emptyList(), total = 0, loading = true, error = null)
        job = viewModelScope.launch {
            try {
                val page = api.titles(kind, query, offset)
                mutable.value = state.value.copy(items = withoutRepeatedTitles(emptyList(), page.items), total = page.total, loading = false,
                    message = if (!page.available) "O servidor ainda não publicou um catálogo VOD." else null)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    /** Próxima página do Cinema, emendada na grade (rolagem contínua, sem "Próxima"). */
    fun loadMore() {
        val api = client ?: return
        val current = state.value
        if (current.loading || current.series != null || current.items.size >= current.total) return
        val offset = current.items.size
        mutable.value = current.copy(loading = true, error = null)
        job = viewModelScope.launch {
            try {
                val page = api.titles(current.kind, current.query, offset)
                mutable.value = state.value.copy(
                    items = state.value.items + withoutRepeatedTitles(state.value.items, page.items),
                    total = page.total, offset = offset, loading = false,
                )
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    fun episodes(series: VodTitle, season: Int? = null) {
        val api = client ?: return
        job?.cancel()
        mutable.value = state.value.copy(series = series, season = season, items = emptyList(), loading = true, error = null)
        job = viewModelScope.launch {
            try {
                val result = api.episodes(series.id, season)
                mutable.value = state.value.copy(items = result.items, seasons = result.seasons, total = result.items.size, loading = false)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    fun loadStats() {
        val api = client ?: return
        job?.cancel()
        mutable.value = state.value.copy(loading = true, error = null)
        job = viewModelScope.launch {
            try { mutable.value = state.value.copy(stats = api.stats(), loading = false) }
            catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    private fun failed(error: Throwable) {
        mutable.value = state.value.copy(loading = false, error = if (error is kotlinx.serialization.SerializationException) "Resposta do servidor incompatível" else error.message ?: "Não foi possível consultar o servidor")
    }
}

fun VodTitle.toPlaybackGroup(): ChannelGroup {
    // O histórico ("Continue assistindo") guarda a variante: título traduzido e
    // pôster no lugar do nome cru da fonte e das iniciais.
    val name = displayTitle()
    val poster = tmdbImage(meta?.poster_path.orEmpty(), "w185") ?: logo
    val variant = ChannelVariant(id = "vod:$id", title = name, url = url, source = source, logo = poster, group = "Cinema", quality = quality, headers = headers)
    return ChannelGroup(key = "vod:$id", display_name = name, brand = "", logo = poster, group = "Cinema", quality = quality, primary = variant, variants = listOf(variant), variant_count = 1)
}

/**
 * O mesmo filme chega de várias fontes ("#Comvocê: Volume 2" duas vezes, lado a
 * lado). Na grade fica o primeiro de cada título e ano; as outras fontes não
 * somem do servidor, só deixam de repetir o pôster.
 */
internal fun withoutRepeatedTitles(existing: List<VodTitle>, page: List<VodTitle>): List<VodTitle> {
    val seen = existing.mapTo(HashSet()) { it.titleKey() }
    return page.filter { seen.add(it.titleKey()) }
}

private fun VodTitle.titleKey(): String =
    (meta?.title?.ifBlank { title } ?: title).lowercase().filter { it.isLetterOrDigit() } + "|" + (year ?: meta?.year ?: "")

