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

    /**
     * Prateleiras que descrevem TEMA (e não país, língua ou curadoria de fonte).
     * Só elas recebem a repescagem por palavra-chave — espelha
     * `_THEMATIC_CATEGORIES` do backend.
     */
    private val THEMATIC_CATEGORIES = listOf(
        "esportes", "noticias", "filmes-series", "infantil", "musica", "religiosos",
    )

    /** Canal + campos derivados pré-computados (evita recálculo no loop N×profiles). */
    private class Cached(
        val ch: Channel,
        val titleLower: String,
        val groupLower: String,
        val titleKey: String,
        /** Rádio nunca é família nem entra nas prateleiras que a recusam. */
        val radio: Boolean,
        /** Família do registro (`ChannelFamilies`), vazia para rádio. */
        val family: ChannelFamilies.Family?,
        /** Conteúdo adulto: fica fora de toda prateleira, só em "Todos". */
        val adult: Boolean = false,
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
        if (c.adult) return false
        if (p.sources.isNotEmpty() && c.ch.source !in p.sources) return false
        if (p.include.isNotEmpty()) {
            // Começo de palavra, e palavra de família só para a família: espelha
            // `channel_families.keyword_matches` do backend.
            val familyId = c.family?.id.orEmpty()
            if (p.include.none {
                    ChannelFamilies.keywordMatches(it, c.titleLower, familyId) ||
                        ChannelFamilies.keywordMatches(it, c.groupLower, familyId)
                }
            ) return false
            if (c.radio && ChannelFamilies.radioBlocked(p.cat)) return false
        }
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
            val radio = ChannelFamilies.isRadio(it.title, it.group)
            val family = if (radio) null else ChannelFamilies.familyForKey(ChannelGrouping.channelGroupKey(it.title))
            Cached(
                it, tl, it.group.lowercase(Locale.ROOT), tl, radio, family,
                ChannelFamilies.isAdult(it.title, it.group),
            )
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

        // Repescagem temática: um canal que casa as palavras-chave de uma
        // prateleira precisa aparecer nela mesmo vindo de uma fonte que profile
        // nenhum lista. `profiles.json` cura cada prateleira por fonte e o
        // allowlist só cresce à mão — toda fonte descoberta depois caia só em
        // "Todos", e era por isso que Esportes mostrava UM SporTV enquanto a
        // busca global achava 33. Espelha `_thematic_keyword_profiles` do
        // backend: reaproveita as MESMAS palavras-chave, ignorando só o
        // allowlist de fontes.
        val keywordProfiles = profiles.mapNotNull { profile ->
            val cat = CATEGORY_MAP[profile.slug]
            if (cat !in THEMATIC_CATEGORIES || profile.include.isEmpty()) {
                null
            } else {
                cat!! to CompiledProfile(
                    cat = cat,
                    maxEntries = profile.max_entries,
                    sources = emptySet(),
                    include = profile.include.map { it.lowercase(Locale.ROOT) },
                    exclude = profile.exclude.map { it.lowercase(Locale.ROOT) },
                )
            }
        }
        if (keywordProfiles.isNotEmpty()) {
            // Teto herdado da curadoria: vários profiles na mesma prateleira
            // valem o maior teto; 0 em qualquer um significa ilimitado.
            val caps = HashMap<String, Int>()
            for ((cat, profile) in keywordProfiles) {
                val cap = profile.maxEntries
                val current = caps[cat]
                caps[cat] = when {
                    current == null -> cap
                    current > 0 && cap > 0 -> maxOf(current, cap)
                    else -> 0
                }
            }
            // Marcas já na prateleira: o teto não pode partir uma família ao
            // meio. Se o SporTV já está em Esportes, SporTV 4 entra mesmo com a
            // prateleira cheia; só marca nova respeita o orçamento.
            val alreadyThematic = HashSet<String>()
            val brandsPerCat = HashMap<String, MutableSet<String>>()
            val keysPerCat = HashMap<String, MutableSet<String>>()
            for (cat in THEMATIC_CATEGORIES) {
                val brands = HashSet<String>()
                val keys = HashSet<String>()
                for (ch in byCategoryRaw[cat] ?: emptyList()) {
                    alreadyThematic.add(ch.id)
                    brands.add(ChannelGrouping.channelBrand(ch.title))
                    keys.add(cardKeyOf(ch))
                }
                brandsPerCat[cat] = brands
                keysPerCat[cat] = keys
            }

            fun absorb(cat: String, ch: Channel) {
                ensureCat(cat)
                val rawIds = seenRawIds[cat]!!
                if (ch.id !in rawIds) { byCategoryRaw[cat]!!.add(ch); rawIds.add(ch.id) }
                val ids = seenIds[cat]!!
                if (ch.id in ids) return
                val tIndex = titleIndex[cat]!!
                val titleKey = ch.title.lowercase(Locale.ROOT)
                if (titleKey in tIndex) return
                val list = byCategory[cat]!!
                list.add(ch)
                ids.add(ch.id)
                tIndex[titleKey] = list.size - 1
            }

            data class Pending(
                val cat: String,
                val ch: Channel,
                val brand: String,
                val key: String,
            )

            val pending = ArrayList<Pending>()
            for (c in cached) {
                if (c.ch.id in alreadyThematic) continue
                val cat = keywordProfiles.firstOrNull { matches(c, it.second) }?.first
                    ?: continue
                pending += Pending(
                    cat,
                    c.ch,
                    ChannelGrouping.channelBrand(c.ch.title),
                    cardKeyOf(c.ch),
                )
            }

            // 1ª passada: completa marcas que a prateleira já exibe.
            val remaining = ArrayList<Pending>()
            for (p in pending) {
                if (p.brand in (brandsPerCat[p.cat] ?: emptySet<String>())) {
                    keysPerCat.getOrPut(p.cat) { HashSet() }.add(p.key)
                    absorb(p.cat, p.ch)
                } else {
                    remaining += p
                }
            }

            // 2ª passada: marcas novas, até o teto. O teto conta CARDS e não
            // entradas: a prateleira mostra grupos, e medir por entrada faria as
            // variantes de um canal consumirem o orçamento de outros canais.
            // Edição brasileira primeiro: canais FAST estrangeiros esgotavam o
            // teto antes do SporTV.
            remaining.sortBy { ChannelGrouping.editionRank(ChannelGrouping.channelEdition(it.ch)) }
            for (p in remaining) {
                val cap = caps[p.cat] ?: 0
                val knownKeys = keysPerCat.getOrPut(p.cat) { HashSet() }
                if (cap > 0 && p.key !in knownKeys && knownKeys.size >= cap) continue
                knownKeys.add(p.key)
                brandsPerCat.getOrPut(p.cat) { HashSet() }.add(p.brand)
                absorb(p.cat, p.ch)
            }
            // `matchedByProfiles` fica intocado de propósito: no backend a
            // repescagem roda DEPOIS do catch-all, então um canal repescado
            // continua aparecendo em "Todos".
        }

        pinFamilyShelves(cached, byCategory, byCategoryRaw, seenIds, seenRawIds, titleIndex)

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
            // Com o país: a ESPN brasileira em destaque não puxa a americana.
            fun featuredKey(ch: Channel) = ChannelGrouping.channelBaseName(ch.title) to ChannelGrouping.channelEdition(ch)
            val featBase = top.map(::featuredKey).toHashSet()
            val destRaw = ArrayList<Channel>()
            val destSeen = HashSet<String>()
            for (ch in top) {
                if (ch.id !in destSeen) { destRaw.add(ch); destSeen.add(ch.id) }
            }
            for (cat in FEATURED_POOL) {
                for (ch in byCategoryRaw[cat] ?: emptyList()) {
                    if (ch.id !in destSeen &&
                        featuredKey(ch) in featBase
                    ) {
                        destRaw.add(ch); destSeen.add(ch.id)
                    }
                }
            }
            byCategoryRaw["destaque"] = destRaw
        }

        // Grupos por categoria. O apelido do canal 1 sai do catálogo INTEIRO: a
        // evidência da grafia "0N" pode estar numa prateleira e a do "1" noutra.
        val firstChannelAliases = ChannelGrouping.firstChannelAliases(channels)
        val brazilianKeys = ChannelGrouping.brazilianKeys(channels, firstChannelAliases)
        val groupsByCategory = LinkedHashMap<String, List<ChannelGroup>>()
        for (cat in byCategory.keys) {
            groupsByCategory[cat] = ChannelGrouping.buildChannelGroups(
                byCategoryRaw[cat] ?: emptyList(),
                firstChannelAliases,
                brazilianKeys,
            )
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

    /** Card do canal: o teto da prateleira conta cards, e cada país tem o seu. */
    private fun cardKeyOf(ch: Channel) = ChannelGrouping.cardKey(ch.title, ch.group, ch.country.orEmpty())

    /**
     * Põe cada canal de família na prateleira da família, fora do teto, e o
     * tira de outra prateleira temática. Espelha `_pin_family_shelves`.
     */
    private fun pinFamilyShelves(
        cached: List<Cached>,
        byCategory: LinkedHashMap<String, MutableList<Channel>>,
        byCategoryRaw: LinkedHashMap<String, MutableList<Channel>>,
        seenIds: HashMap<String, HashSet<String>>,
        seenRawIds: HashMap<String, HashSet<String>>,
        titleIndex: HashMap<String, HashMap<String, Int>>,
    ) {
        val pinned = LinkedHashMap<String, MutableList<Channel>>()
        val shelfOf = HashMap<String, String>()
        for (c in cached) {
            val shelf = c.family?.shelf.orEmpty()
            if (shelf.isEmpty()) continue
            pinned.getOrPut(shelf) { ArrayList() }.add(c.ch)
            shelfOf[c.ch.id] = shelf
        }
        if (pinned.isEmpty()) return
        fun keep(cat: String, id: String) = (shelfOf[id] ?: cat) == cat
        for (cat in THEMATIC_CATEGORIES) {
            byCategory[cat]?.let { list ->
                list.retainAll { keep(cat, it.id) }
                val index = HashMap<String, Int>()
                list.forEachIndexed { i, ch -> index[ch.title.lowercase(Locale.ROOT)] = i }
                titleIndex[cat] = index
            }
            byCategoryRaw[cat]?.retainAll { keep(cat, it.id) }
            seenIds[cat]?.retainAll { keep(cat, it) }
            seenRawIds[cat]?.retainAll { keep(cat, it) }
        }
        for ((shelf, items) in pinned) {
            val list = byCategory.getOrPut(shelf) { ArrayList() }
            val rawList = byCategoryRaw.getOrPut(shelf) { ArrayList() }
            val ids = seenIds.getOrPut(shelf) { HashSet() }
            val rawIds = seenRawIds.getOrPut(shelf) { HashSet() }
            val tIndex = titleIndex.getOrPut(shelf) { HashMap() }
            for (ch in items) {
                if (rawIds.add(ch.id)) rawList.add(ch)
                val titleKey = ch.title.lowercase(Locale.ROOT)
                if (ch.id in ids || titleKey in tIndex) continue
                list.add(ch)
                ids.add(ch.id)
                tIndex[titleKey] = list.size - 1
            }
        }
    }

    data class CatalogResult(
        val channelCount: Int,
        val categories: List<Category>,
        val groupsByCategory: Map<String, List<ChannelGroup>>,
        val brandsByCategory: Map<String, List<Brand>>,
    )
}
