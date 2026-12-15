package com.streamworks.android.ui

import com.streamworks.android.data.VodEpisodes
import com.streamworks.android.data.VodPage
import com.streamworks.android.data.VodTitle

/** O offset conta linhas lidas no servidor, inclusive as que viraram um só pôster. */
internal fun RemoteHubState.appendTitles(page: VodPage): RemoteHubState {
    val next = offset + page.items.size
    return copy(
        items = items + withoutRepeatedTitles(items, page.items),
        offset = next,
        total = if (page.items.isEmpty()) offset else page.total,
        loading = false,
        error = null,
        message = if (!page.available && items.isEmpty()) "O servidor ainda não publicou um catálogo VOD." else null,
    )
}

internal fun RemoteHubState.canLoadMore(): Boolean =
    !loading && series == null && kind != "addons" && offset < total

internal fun RemoteHubState.showEpisodes(result: VodEpisodes): RemoteHubState {
    val episodes = result.items.distinctBy { it.id }
    return copy(
        items = episodes,
        seasons = result.seasons,
        season = result.season ?: season ?: result.items.firstOrNull()?.season ?: result.seasons.firstOrNull()?.season,
        total = episodes.size,
        loading = false,
        message = if (result.items.isEmpty()) "Nenhum episódio disponível nesta temporada." else null,
    )
}

internal fun RemoteHubState.returnToPosters(saved: RemoteHubState): RemoteHubState =
    saved.copy(loading = false, hasAddons = hasAddons, resolving = false, notice = null)

internal fun episodeLabel(ep: VodTitle, seriesTitle: String): String {
    val title = ep.displayTitle().trim()
    val prefix = seriesTitle.trim()
    val rest = title.drop(prefix.length)
    val label = if (prefix.isNotEmpty() && title.startsWith(prefix, ignoreCase = true) &&
        rest.firstOrNull()?.isLetterOrDigit() != true) rest else title
    val separators = charArrayOf(' ', '-', '–', '—', ':', '·', '|', '.')
    return label.trim(*separators).replaceFirst(episodeCode, "").trim(*separators)
        .ifBlank { "Episódio ${ep.episode ?: "?"}" }
}

private val episodeCode = Regex("""(?i)^S\d{1,2}\s*E\d{1,3}\b""")

internal fun detailPoster(item: VodTitle, series: VodTitle?): String? =
    listOfNotNull(item, series).firstNotNullOfOrNull { title ->
        tmdbImage(title.meta?.poster_path.orEmpty(), "w342")
            ?: title.logo.takeIf { it.startsWith("https://") || it.startsWith("http://") }
    }

internal fun episodeHeading(item: VodTitle, series: VodTitle?): String {
    val label = episodeLabel(item, series?.displayTitle().orEmpty())
    val suffix = if (label == "Episódio ${item.episode}") "" else " · $label"
    return "Temporada ${item.season ?: 1} · Episódio ${item.episode}$suffix"
}

internal fun cinemaSubtitle(tab: String, total: Int, query: String): String {
    val count = when (total) {
        0 -> ""
        1 -> "1 título"
        else -> "${formatCountShort(total)} títulos"
    }
    return listOf(tab.replaceFirstChar { it.uppercase() }, count, query.trim().takeIf { it.isNotEmpty() }?.let { "“$it”" }.orEmpty())
        .filter { it.isNotEmpty() }.joinToString(" · ")
}
