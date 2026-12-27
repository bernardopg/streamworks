package com.streamworks.android.ui

import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.LiveRow

internal data class HomeRow(
    val title: String,
    val groups: List<ChannelGroup>,
    val category: String? = null,
    val live: Boolean = false,
    val library: HomeFocus? = null,
)

internal data class PhoneHome(
    val hero: List<ChannelGroup>,
    val rows: List<HomeRow>,
    val guide: Map<String, GuideEntry>,
)

/** A prioridade é da biblioteca. Uma fileira vazia não separa duas vizinhas. */
internal fun phoneHome(
    featured: List<ChannelGroup>,
    categories: List<Category>,
    rails: Map<String, List<ChannelGroup>>,
    recent: List<ChannelGroup>,
    favorites: List<ChannelGroup>,
    liveRows: List<LiveRow>,
): PhoneHome {
    val personal = (recent + favorites).mapTo(hashSetOf()) { it.key }
    val candidates = categories.asSequence().flatMap { rails[it.slug].orEmpty() }
    val hero = featured.asSequence().filterNot { it.key in personal }.distinctBy { it.key }.take(6).toList()
        .ifEmpty { listOfNotNull(candidates.firstOrNull { it.key !in personal } ?: featured.firstOrNull() ?: candidates.firstOrNull()) }
    val highlights = hero.mapTo(hashSetOf()) { it.key }
    val rows = mutableListOf<HomeRow>()
    var previous = emptySet<String>()
    fun append(row: HomeRow) {
        // A categoria completa abre em Ao vivo. Evita copiar milhares de cartões
        // a cada atualização do guia, sem limitar a biblioteca da pessoa.
        val visible = row.groups.asSequence().filterNot {
            it.key in previous || (row.library == null && rows.size < 2 && it.key in highlights)
        }
        val groups = if (row.library == null) visible.take(20).toList() else visible.toList()
        if (groups.isEmpty()) return
        rows += row.copy(groups = groups)
        previous = groups.mapTo(hashSetOf()) { it.key }
    }
    append(HomeRow("Continuar assistindo", recent, library = HomeFocus.RECENTS))
    val guide = mutableMapOf<String, GuideEntry>()
    var shown = 0
    for (row in liveRows) {
        val slug = row.category
        val now = row.groups.filter { row.guide[it.key]?.now != null }
        for (card in now) guide[card.key] = row.guide.getValue(card.key)
        if (shown >= 2) continue
        val category = categories.firstOrNull { it.slug == slug } ?: continue
        val before = rows.size
        append(HomeRow("No ar agora · ${category.title}", now.filterNot { it.key in personal }, slug, live = true))
        if (rows.size > before) shown++
    }
    append(HomeRow("Favoritos", favorites, library = HomeFocus.FAVORITES))
    for (category in categories) {
        append(HomeRow(category.title, rails[category.slug].orEmpty(), category.slug))
    }
    return PhoneHome(hero, rows, guide)
}
