package com.streamworks.android.catalog

import java.util.Locale

/**
 * Porte da categorização de `control_room_server.py` (_CATEGORY_MAP,
 * _CATEGORY_LABELS, _PREFERRED_ORDER, _profile_matches_channel) e da montagem de
 * `by_category` / `by_category_groups` / `destaque` feita em ChannelStore.refresh().
 */
object Categorizer {

    private val CATEGORY_LABELS = linkedMapOf(
        "destaque" to "Em Destaque",
        "esportes" to "Esportes",
        "noticias" to "Notícias",
        "filmes-series" to "Filmes e Séries",
        "infantil" to "Infantil",
        "musica" to "Música",
        "religiosos" to "Religiosos",
        "oficiais" to "Canais Oficiais",
        "todos" to "Todos os Canais",
        "latam" to "América Latina",
        "portugues" to "Em Português",
        "internacional" to "Internacional",
    )

    private val PREFERRED_ORDER = listOf(
        "destaque", "esportes", "noticias", "filmes-series", "infantil", "musica",
        "religiosos", "oficiais", "latam", "portugues", "internacional", "todos",
    )

    private val CATEGORY_MAP = mapOf(
        "brasil-esportes" to "esportes",
        "brasil-noticias" to "noticias",
        "brasil-filmes-series" to "filmes-series",
        "brasil-infantil" to "infantil",
        "brasil-musica" to "musica",
        "brasil-religiosos" to "religiosos",
        "brasil-todos" to "todos",
        "brasil-oficiais" to "oficiais",
        "brasil-comunidade" to "todos",
        "brasil-ramys" to "todos",
        "mexico" to "latam",
        "mexico-noticias" to "noticias",
        "mexico-esportes" to "esportes",
        "argentina" to "latam",
        "chile" to "latam",
        "colombia" to "latam",
        "venezuela" to "latam",
        "peru" to "latam",
        "latam-sul" to "latam",
        "latam-central-caribe" to "latam",
        "latam-priority" to "latam",
        "latam-esportes" to "esportes",
        "latam-noticias" to "noticias",
        "portugues" to "portugues",
        "iberia-focus" to "portugues",
        "us-wide" to "internacional",
        "north-america" to "internacional",
        "europa" to "internacional",
        "global-fast" to "internacional",
        "worldwide-ramys" to "internacional",
        "news-and-docs" to "noticias",
        "kodi-ready" to "oficiais",
        "brasil-abertos" to "oficiais",
    )

    private val FEATURED_POOL = listOf(
        "esportes", "noticias", "filmes-series", "infantil", "musica", "religiosos",
    )

    /** Canal + campos derivados pré-computados (evita recálculo no loop N×profiles). */
    private class Cached(
        val ch: Channel,
        val titleLower: String,
        val groupLower: String,
        val titleKey: String,
    )

    /** Profile com include/exclude já em minúsculas e sources como Set para lookup O(1). */
    private class CompiledProfile(
        val cat: String,
        val maxEntries: Int,
        val sources: Set<String>,
        val include: List<String>,
        val exclude: List<String>,
    )

    private fun matches(c: Cached, p: CompiledProfile): Boolean {
        if (p.sources.isNotEmpty() && c.ch.source !in p.sources) return false
        if (p.include.isNotEmpty() &&
            p.include.none { it in c.titleLower || it in c.groupLower }
        ) return false
        if (p.exclude.isNotEmpty() &&
            p.exclude.any { it in c.titleLower || it in c.groupLower }
        ) return false
        return true
    }

    /**
     * Constrói o catálogo final a partir de canais limpos + perfis.
     * Reproduz ChannelStore.refresh(): dedup por id/título, raw por categoria,
     * catch-all "todos", destaque (top-4 com logo de 6 categorias) e grupos.
     */
    fun build(channels: List<Channel>, profiles: List<Profile>): CatalogResult {
        // Pré-computa campos derivados uma única vez (em vez de profiles× por canal).
        val cached = channels.map {
            val tl = it.title.lowercase(Locale.ROOT)
            Cached(it, tl, it.group.lowercase(Locale.ROOT), tl)
        }

        val byCategory = LinkedHashMap<String, MutableList<Channel>>()
        val byCategoryRaw = LinkedHashMap<String, MutableList<Channel>>()
        val seenIds = HashMap<String, HashSet<String>>()
        val seenRawIds = HashMap<String, HashSet<String>>()
        // Entradas que pertencem a algum perfil não devem reaparecer no
        // catch-all apenas porque aquele perfil atingiu seu próprio limite.
        val matchedByProfiles = HashSet<String>()
        // título → índice na lista byCategory[cat] (substitui indexOfFirst O(n)).
        val titleIndex = HashMap<String, HashMap<String, Int>>()

        fun ensureCat(cat: String) {
            if (cat !in byCategory) {
                byCategory[cat] = ArrayList()
                byCategoryRaw[cat] = ArrayList()
                seenIds[cat] = HashSet()
                seenRawIds[cat] = HashSet()
                titleIndex[cat] = HashMap()
            }
        }

        for (profile in profiles) {
            val cat = CATEGORY_MAP[profile.slug] ?: continue
            ensureCat(cat)
            val compiled = CompiledProfile(
                cat = cat,
                maxEntries = profile.max_entries,
                sources = profile.sources.toHashSet(),
                include = profile.include.map { it.lowercase(Locale.ROOT) },
                exclude = profile.exclude.map { it.lowercase(Locale.ROOT) },
            )
            val list = byCategory[cat]!!
            val rawList = byCategoryRaw[cat]!!
            val ids = seenIds[cat]!!
            val rawIds = seenRawIds[cat]!!
            val tIndex = titleIndex[cat]!!
            var acceptedByProfile = 0

            for (c in cached) {
                if (!matches(c, compiled)) continue
                matchedByProfiles.add(c.ch.id)
                if (compiled.maxEntries > 0 && acceptedByProfile >= compiled.maxEntries) continue
                if (c.ch.id !in rawIds) {
                    rawList.add(c.ch)
                    rawIds.add(c.ch.id)
                }
                if (c.ch.id in ids) continue
                val existingIdx = tIndex[c.titleKey]
                if (existingIdx != null) {
                    val existing = list[existingIdx]
                    if (existing.logo.isBlank() && c.ch.logo.isNotBlank()) {
                        ids.remove(existing.id)
                        list[existingIdx] = c.ch
                        ids.add(c.ch.id)
                    }
                    acceptedByProfile++
                    continue
                }
                list.add(c.ch)
                ids.add(c.ch.id)
                tIndex[c.titleKey] = list.size - 1
                acceptedByProfile++
            }
        }

        // Catch-all "todos".
        val uncategorized = cached.filter { it.ch.id !in matchedByProfiles }
        if (uncategorized.isNotEmpty()) {
            ensureCat("todos")
            val list = byCategory["todos"]!!
            val rawList = byCategoryRaw["todos"]!!
            val ids = seenIds["todos"]!!
            val rawIds = seenRawIds["todos"]!!
            val tIndex = titleIndex["todos"]!!
            for (c in uncategorized) {
                if (c.ch.id !in rawIds) { rawList.add(c.ch); rawIds.add(c.ch.id) }
                if (c.ch.id in ids) continue
                if (c.titleKey !in tIndex) {
                    list.add(c.ch)
                    ids.add(c.ch.id)
                    tIndex[c.titleKey] = list.size - 1
                }
            }
        }

        // Destaque.
        val featured = ArrayList<Channel>()
        val featuredSeen = HashSet<String>()
        for (cat in FEATURED_POOL) {
            val catChs = byCategory[cat] ?: continue
            val withLogo = catChs.filter { it.logo.isNotBlank() }
            val pool = if (withLogo.isNotEmpty()) withLogo.take(4) else catChs.take(4)
            for (ch in pool) {
                if (ch.id !in featuredSeen) {
                    featured.add(ch)
                    featuredSeen.add(ch.id)
                }
            }
        }
        if (featured.isNotEmpty()) {
            val top = featured.take(24)
            byCategory["destaque"] = top.toMutableList()
            val featBase = top.map { ChannelGrouping.channelBaseName(it.title) }.toHashSet()
            val destRaw = ArrayList<Channel>()
            val destSeen = HashSet<String>()
            for (ch in top) {
                if (ch.id !in destSeen) { destRaw.add(ch); destSeen.add(ch.id) }
            }
            for (cat in FEATURED_POOL) {
                for (ch in byCategoryRaw[cat] ?: emptyList()) {
                    if (ch.id !in destSeen &&
                        ChannelGrouping.channelBaseName(ch.title) in featBase
                    ) {
                        destRaw.add(ch); destSeen.add(ch.id)
                    }
                }
            }
            byCategoryRaw["destaque"] = destRaw
        }

        // Grupos por categoria.
        val groupsByCategory = LinkedHashMap<String, List<ChannelGroup>>()
        for (cat in byCategory.keys) {
            groupsByCategory[cat] = ChannelGrouping.buildChannelGroups(byCategoryRaw[cat] ?: emptyList())
        }

        // Categorias ordenadas (só as não vazias).
        val orderedCats = byCategory.keys.sortedBy {
            val i = PREFERRED_ORDER.indexOf(it)
            if (i >= 0) i else 99
        }
        val categories = orderedCats
            .filter { byCategory[it]!!.isNotEmpty() }
            .map { cat ->
                Category(
                    slug = cat,
                    title = CATEGORY_LABELS[cat] ?: cat.replace("-", " ").replaceFirstChar { it.uppercase() },
                    count = (groupsByCategory[cat] ?: byCategory[cat]!!).size,
                )
            }

        // Marcas por categoria.
        val brandsByCategory = LinkedHashMap<String, List<Brand>>()
        for ((cat, groups) in groupsByCategory) {
            val counts = LinkedHashMap<String, Int>()
            for (g in groups) {
                val b = g.brand.ifBlank { g.display_name }
                counts[b] = (counts[b] ?: 0) + 1
            }
            brandsByCategory[cat] = counts.entries
                .sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
                .map { Brand(it.key, it.value) }
        }

        return CatalogResult(
            channelCount = channels.size,
            categories = categories,
            groupsByCategory = groupsByCategory,
            brandsByCategory = brandsByCategory,
        )
    }

    data class CatalogResult(
        val channelCount: Int,
        val categories: List<Category>,
        val groupsByCategory: Map<String, List<ChannelGroup>>,
        val brandsByCategory: Map<String, List<Brand>>,
    )
}
