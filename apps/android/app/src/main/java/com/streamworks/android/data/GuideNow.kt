package com.streamworks.android.data

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelIndexMapper
import com.streamworks.android.catalog.WireGroup
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
private data class NowResponse(
    val ok: Boolean = false, val ready: Boolean = false, val now: Long = 0,
    val sections: List<NowSection> = emptyList(),
)

@Serializable
private data class NowSection(
    val slug: String, val title: String = "",
    val live: List<NowItem> = emptyList(), val upcoming: List<NowItem> = emptyList(),
)

@Serializable
private data class NowItem(val group: WireGroup, val now: GuideProgramme? = null, val next: GuideProgramme? = null)

internal data class LiveRow(
    val key: String, val title: String, val groups: List<ChannelGroup>,
    val guide: Map<String, GuideEntry>, val now: Long, val category: String,
)

private val guideJson = Json { ignoreUnknownKeys = true; coerceInputValues = true }

internal fun parseGuideNow(text: String): List<LiveRow> {
    val response = guideJson.decodeFromString<NowResponse>(text)
    if (!response.ok || !response.ready) return emptyList()
    return buildList {
        for (section in response.sections.distinctBy { it.slug }.sortedBy { it.slug != "esportes" }) {
            val sports = section.slug == "esportes"
            fun row(items: List<NowItem>, upcoming: Boolean) {
                val guide = mutableMapOf<String, GuideEntry>()
                val groups = items.mapNotNull { item ->
                    val entry = if (upcoming) GuideEntry(next = item.next ?: return@mapNotNull null)
                        else GuideEntry(now = item.now ?: return@mapNotNull null)
                    val wire = item.group
                    // Como no Hub, só a edição da primeira fonte com EPG recebe o programa.
                    val owner = wire.variants.firstOrNull { it.tvg_id.isNotBlank() } ?: wire.primary ?: wire.variants.firstOrNull()
                        ?: return@mapNotNull null
                    val variants = (listOfNotNull(wire.primary) + wire.variants).filter { it.country == owner.country }
                        .distinctBy { it.id.ifBlank { it.url } }
                    val card = ChannelIndexMapper.toCard(wire.copy(
                        country = owner.country, countries = listOf(owner.country), variants = variants,
                    ))?.group ?: return@mapNotNull null
                    if (card.key in guide) return@mapNotNull null
                    guide[card.key] = entry
                    card
                }
                if (groups.isEmpty()) return
                val title = when {
                    upcoming -> "Esportes a seguir"
                    sports -> "Esportes no ar"
                    else -> section.title.ifBlank { section.slug }
                }
                add(LiveRow("${section.slug}-$upcoming", title, groups, guide, response.now, section.slug))
            }
            row(section.live, false)
            if (sports) row(section.upcoming, true)
        }
    }
}
