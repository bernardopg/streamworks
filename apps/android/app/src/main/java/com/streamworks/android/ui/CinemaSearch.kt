package com.streamworks.android.ui

import com.streamworks.android.data.VodPage
import com.streamworks.android.data.VodTitle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.mapLatest

internal data class CinemaMatches(
    val query: String = "",
    val movies: List<VodTitle> = emptyList(),
    val series: List<VodTitle> = emptyList(),
    val failed: Boolean = false,
)

/** A rede nunca segura os canais locais. Uma aba indisponível não apaga a outra. */
@OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
internal fun Flow<Pair<String, String>>.cinemaSearch(
    fetch: suspend (String, String, String) -> VodPage,
): Flow<CinemaMatches> = mapLatest { (base, query) ->
    if (base.isBlank() || query.isBlank()) return@mapLatest CinemaMatches(query)
    // Dentro de mapLatest para cancelar o HTTP anterior já na primeira tecla.
    delay(300)
    coroutineScope {
        fun page(kind: String) = async {
            try {
                RemoteHubState().appendTitles(fetch(base, kind, query.trim())).items
            } catch (error: CancellationException) {
                throw error
            } catch (_: Exception) {
                null
            }
        }
        val movies = page("movies")
        val series = page("series")
        val films = movies.await()
        val shows = series.await()
        CinemaMatches(query, films.orEmpty(), shows.orEmpty(), films == null || shows == null)
    }
}.flowOn(Dispatchers.Default)
