package com.streamworks.android.ui

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.focus.FocusRequester

/** Um pedido por confirmação. Digitar outra coisa cancela o pedido anterior. */
internal class SearchScreenFocus {
    val cinema = FocusRequester()
    private var pending by mutableStateOf<String?>(null)
    var initial = true

    fun confirm(query: String) { pending = query.takeIf { it.isNotBlank() } }
    fun cancel() { pending = null }

    @Composable
    fun Follow(
        query: String,
        quality: String?,
        results: SearchResults,
        matches: CinemaMatches?,
        list: LazyListState,
        targets: SearchScopeFocus,
    ) {
        val current = matches?.takeIf { it.query == query }
        val target = when {
            !results.matches(query, quality) -> null
            !current?.movies.isNullOrEmpty() || !current?.series.isNullOrEmpty() -> cinema
            results.groups.isNotEmpty() -> targets.firstResult
            matches == null || current != null -> targets.keyboard
            else -> null
        }
        LaunchedEffect(pending, query, target) {
            if (pending != query || target == null) return@LaunchedEffect
            // O teclado pode já estar fora da área composta, assim como os
            // resultados. A fileira dos filtros precede tanto Cinema como canais.
            list.scrollToItem(if (target == targets.keyboard) 0 else 2)
            if (!requestFocusSoon(target)) requestFocusSoon(targets.keyboard)
            pending = null
        }
    }
}
