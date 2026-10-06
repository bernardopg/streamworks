package com.streamworks.android.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.OperationStatus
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
    val status: OperationStatus? = null, val tokenConfigured: Boolean = false, val message: String? = null,
)

class RemoteHubViewModel(app: Application) : AndroidViewModel(app) {
    private val mutable = MutableStateFlow(RemoteHubState())
    val state = mutable.asStateFlow()
    private var client: RemoteHubClient? = null
    private var credentials: CatalogCredentialStore? = null
    private var job: Job? = null
    private var endpoint = ""

    fun connect(base: String, operations: Boolean) {
        job?.cancel()
        client = null
        credentials = null
        endpoint = base
        mutable.value = RemoteHubState()
        if (base.isBlank()) {
            mutable.value = mutable.value.copy(error = "Configure a máquina em Conexões para acessar Cinema e Operações.")
            return
        }
        val store = CatalogCredentialStore(getApplication(), control = true, scope = base)
        credentials = store
        client = try { RemoteHubClient(base) { store.bearerToken() } }
        catch (_: Exception) { mutable.value = mutable.value.copy(error = "Endereço da máquina inválido"); return }
        viewModelScope.launch {
            store.refresh()
            if (endpoint == base) mutable.value = mutable.value.copy(tokenConfigured = store.configured.value)
        }
        if (operations) refreshStatus() else load()
    }
    fun disconnect() { job?.cancel(); job = null }
    fun load(kind: String = state.value.kind, query: String = state.value.query, offset: Int = 0) {
        val api = client ?: return
        job?.cancel()
        mutable.value = state.value.copy(kind = kind, query = query, offset = offset, series = null, seasons = emptyList(), items = emptyList(), total = 0, loading = true, error = null)
        job = viewModelScope.launch {
            try {
                val page = api.titles(kind, query, offset)
                mutable.value = state.value.copy(items = page.items, total = page.total, loading = false,
                    message = if (!page.available) "O servidor ainda não publicou um catálogo VOD." else null)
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
    fun refreshStatus() {
        val api = client ?: return
        if (job?.isActive == true) return
        job = viewModelScope.launch {
            try { mutable.value = state.value.copy(status = api.status(), error = null) }
            catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    fun saveControlToken(token: String) = viewModelScope.launch {
        val store = credentials ?: return@launch
        store.save(token).onSuccess { mutable.value = state.value.copy(tokenConfigured = true, error = null, message = "Token de controle configurado para esta máquina") }
            .onFailure { failed(it) }
    }
    fun clearControlToken() = viewModelScope.launch {
        credentials?.clear()?.onSuccess { mutable.value = state.value.copy(tokenConfigured = false, message = "Token de controle removido") }?.onFailure { failed(it) }
    }
    fun operate(action: String) {
        val api = client ?: return
        if (job?.isActive == true) return
        mutable.value = state.value.copy(loading = true, error = null)
        job = viewModelScope.launch {
            try {
                api.operation(action, state.value.status?.job_id.orEmpty())
                mutable.value = state.value.copy(status = api.status(), loading = false, message = "Solicitação enviada; acompanhe o estado do job abaixo")
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { failed(error) }
        }
    }
    private fun failed(error: Throwable) {
        mutable.value = state.value.copy(loading = false, error = if (error is kotlinx.serialization.SerializationException) "Resposta do servidor incompatível" else error.message ?: "Não foi possível consultar o servidor")
    }
}

fun VodTitle.toPlaybackGroup(): ChannelGroup {
    val variant = ChannelVariant(id = "vod:$id", title = title, url = url, source = source, logo = logo, quality = quality, headers = headers)
    return ChannelGroup(key = "vod:$id", display_name = meta?.title?.ifBlank { title } ?: title, brand = "Cinema", group = "Cinema", primary = variant, variants = listOf(variant), variant_count = 1)
}
