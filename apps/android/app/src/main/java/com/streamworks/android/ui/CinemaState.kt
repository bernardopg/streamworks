package com.streamworks.android.ui

import com.streamworks.android.data.VodEpisodes
import com.streamworks.android.data.VodSeason
import com.streamworks.android.data.VodPage
import com.streamworks.android.data.VodTitle

/** O offset conta linhas lidas no servidor, inclusive as que viraram um só pôster. */
internal fun RemoteHubState.appendTitles(page: VodPage): RemoteHubState {
    val next = offset + page.items.size
    return copy(
        // Com as cópias já juntas no servidor, dois itens de mesmo nome são
        // filmes diferentes: só a repetição de id entre páginas sai.
        items = items + if (page.grouped) newTitles(items, page.items) else withoutRepeatedTitles(items, page.items),
        // Um snapshot antigo também diz "title", mas não tem ordem de destaques.
        canSort = page.sort == "featured" || (canSort && alphabetical && page.sort == "title"),
        alphabetical = alphabetical && page.sort == "title",
        offset = next,
        total = if (page.items.isEmpty()) offset else page.total,
        loading = false,
        error = null,
        message = if (!page.available && items.isEmpty()) "O servidor ainda não publicou um catálogo VOD." else null,
    )
}

private fun newTitles(existing: List<VodTitle>, page: List<VodTitle>): List<VodTitle> {
    val ids = existing.mapTo(HashSet()) { it.id }
    return page.filter { ids.add(it.id) }
}

internal fun RemoteHubState.canLoadMore(): Boolean =
    !loading && series == null && if (kind == "addons") moreAddonRows else offset < total

/** Emenda na grade os títulos das fileiras lidas até [rowsRead]; aqui o offset conta fileiras. */
internal fun RemoteHubState.appendAddonRows(found: List<VodTitle>, rowsRead: Int, more: Boolean): RemoteHubState {
    val joined = items + newTitles(items, found)
    return copy(items = joined, total = joined.size, offset = rowsRead, moreAddonRows = more, loading = false)
}

internal fun RemoteHubState.showEpisodes(result: VodEpisodes): RemoteHubState {
    val episodes = result.items.distinctBy { it.id }
    val page = result.series?.takeIf { it.id == series?.id }
    return copy(
        series = if (page == null || series == null) series else series.copy(
            logo = page.logo.ifBlank { series.logo },
            meta = page.meta?.let { meta ->
                meta.copy(
                    poster_path = meta.poster_path.ifBlank { series.meta?.poster_path.orEmpty() },
                    overview = meta.overview.ifBlank { series.meta?.overview.orEmpty() },
                )
            } ?: series.meta,
        ),
        items = episodes,
        seasons = result.seasons,
        season = result.season ?: season ?: result.items.firstOrNull()?.season ?: result.seasons.firstOrNull()?.season,
        total = episodes.size,
        loading = false,
        message = if (result.items.isEmpty()) "Nenhum episódio disponível nesta temporada." else null,
    )
}

internal fun RemoteHubState.returnToPosters(saved: RemoteHubState): RemoteHubState =
    saved.copy(loading = false, hasAddons = hasAddons, sections = sections, resolving = false, notice = null)

internal fun episodeLabel(ep: VodTitle, seriesTitle: String): String {
    val fallback = "Episódio ${ep.episode ?: "?"}"
    ep.episode_title?.trim()?.takeIf { it.isNotEmpty() }?.let { return it }
    val prefix = seriesTitle.trim()
    val separators = charArrayOf(' ', '-', '–', '—', ':', '·', '|', '.', '_')
    // Há fonte que repete a série depois do código: "Série S01E01 - Série - Título".
    val named = dropSeries(ep.displayTitle().trim(), prefix).trim(*separators)
    val coded = named.replaceFirst(episodeCode, "").trim(*separators)
    val label = if (coded == named) named else dropSeries(coded, prefix).trim(*separators)
    return label.ifBlank { fallback }
}

/** Tira o nome da série do começo, também quando as aspas dele mudam de forma. */
private fun dropSeries(title: String, prefix: String): String =
    withoutSeriesPrefix(title, prefix)?.trimStart(*QUOTES) ?: title

/** O título sem o nome da série na frente, ou nulo quando ele não começa por ela. */
private fun withoutSeriesPrefix(title: String, prefix: String): String? {
    val rest = title.drop(prefixEnd(title, prefix) ?: return null)
    // "Anatomia" não é a série "Ana" seguida de "tomia".
    return rest.takeUnless { it.firstOrNull()?.isLetterOrDigit() == true }
}

/**
 * Onde [prefix] termina em [title], só com letras e números: a ficha diz
 * "Império: O Início", e a fonte escreve "Império_ O Inicio S01E01".
 */
private fun prefixEnd(title: String, prefix: String): Int? {
    var at = 0
    var matched = false
    for (wanted in prefix) {
        if (!wanted.isLetterOrDigit()) continue
        while (at < title.length && !title[at].isLetterOrDigit()) at++
        if (at == title.length || plain(title[at]) != plain(wanted)) return null
        at++
        matched = true
    }
    return at.takeIf { matched }
}

private fun plain(char: Char): Char =
    java.text.Normalizer.normalize(char.toString(), java.text.Normalizer.Form.NFD).first().lowercaseChar()

private val QUOTES = charArrayOf('"', '\'', '“', '”', '‘', '’', '`', '´')

/**
 * Total que o cabeçalho mostra. O servidor conta linhas, e a grade junta as
 * repetidas num pôster: com tudo carregado, vale o que está na tela (a busca
 * dizia "3 títulos" sobre 2 pôsteres).
 */
internal fun RemoteHubState.shownTotal(): Int =
    if (series == null && !loading && kind != "addons" && items.isNotEmpty() && offset >= total) items.size else total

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

/**
 * Para onde rolar a grade para o pôster em foco ficar inteiro na tela: o
 * índice e o deslocamento de `scrollToItem`, ou nulo quando ele já está.
 * `top` é nulo quando o item nem está composto.
 */
internal fun posterReveal(index: Int, top: Int?, height: Int, viewportStart: Int, viewportEnd: Int): Pair<Int, Int>? {
    if (index < 0) return null
    // Fora da tela ou cortado em cima: o item vai para o topo.
    if (top == null || top < viewportStart) return index to 0
    // Cortado embaixo: o item encosta no fim da área visível.
    val room = viewportEnd - viewportStart - height
    if (top + height > viewportEnd && room >= 0) return index to -room
    return null
}

/** O episódio seguinte na mesma temporada. Há temporada com buraco: vale o próximo número que existe. */
internal fun nextInSeason(items: List<VodTitle>, current: VodTitle): VodTitle? {
    val number = current.episode ?: return null
    return items.filter { (it.episode ?: -1) > number }.minByOrNull { it.episode ?: Int.MAX_VALUE }
}

/** A temporada seguinte. Os especiais (0) não emendam em nada nem são continuação. */
internal fun nextSeason(seasons: List<VodSeason>, current: Int?): Int? {
    if (current == null || current == 0) return null
    return seasons.map { it.season }.filter { it > current }.minOrNull()
}
