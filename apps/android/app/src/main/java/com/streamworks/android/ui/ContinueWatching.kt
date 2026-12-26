package com.streamworks.android.ui

import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.CategoryPages
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.LibraryAnswer

/**
 * Uma passada pelos cards do catálogo, na ordem das categorias. É a costura
 * que deixa o teste contar as passadas sem depender de como o snapshot guarda
 * os grupos.
 */
internal fun interface CatalogScan {
    fun forEachCard(visit: (ChannelGroup) -> Unit)
}

internal fun catalogScan(snapshot: CatalogSnapshot): CatalogScan = CatalogScan { visit ->
    for (groups in snapshot.groupsByCategory.values) {
        for (group in groups) visit(group)
    }
}

/** Grupo que o Cinema dá ao que toca (`VodTitle.toPlaybackGroup`) e o dos addons. */
private const val VOD_GROUP = "Cinema"
private const val ADDON_GROUP = "Addons"
internal const val VOD_ID_PREFIX = "vod:"

/** Filme, episódio ou título de addon no histórico: não é canal do catálogo. */
internal fun isVodEntry(entry: Channel): Boolean =
    entry.group == VOD_GROUP || entry.group == ADDON_GROUP || entry.id.startsWith(VOD_ID_PREFIX)

/**
 * Quando a URL do item não está mais no catálogo, ele ainda pode ser o card
 * de mesmo nome (URL com token trocado, fonte aposentada). Só vale se:
 *
 * - o item não é filme, episódio nem título de addon: o filme "Viva" não é o
 *   canal Viva;
 * - a edição do item (a gravada ou a do título) é uma das do card. Sem país
 *   também é edição: "ESPN@ZZ" não vira a ESPN brasileira. Só o item antigo,
 *   que não gravou a edição, aceita o card da chave sem sufixo. Com o
 *   catálogo só do Brasil, "ESPN CO" não vira o ESPN brasileiro.
 *
 * Fora disso o item fica como está, com o título da fonte e a URL guardada.
 */
internal fun keyFallbackAllowed(entry: Channel, card: ChannelGroup): Boolean {
    if (isVodEntry(entry)) return false
    val edition = ChannelGrouping.savedEdition(entry) ?: return true
    return edition in card.countries || card.variants.any { it.country == edition }
}

/**
 * ATV-16: fileira "Continue assistindo", um card por canal, na ordem do
 * histórico (mais recente primeiro), com o nome e o logo do card.
 *
 * O histórico guarda a fonte que tocou (`Channel`, com o título cru dela), e
 * um card junta as edições e as qualidades do canal. Sem resolver uma coisa na
 * outra, a fileira mostrava "ESPN [FHD]", "ESPN (1080p)" e "ESPN CO" como três
 * cards (caixa, 2026-12-13).
 *
 * O histórico tem no máximo 20 itens, então nada do tamanho do catálogo fica
 * guardado: a cada mudança do histórico ou do catálogo, uma passada só pelos
 * cards recolhe o que casa com as URLs e as chaves do histórico. Histórico
 * vazio não faz passada nenhuma.
 *
 * - Pela URL, vale a ocorrência do card que contém a URL. O mesmo card aparece
 *   em várias categorias, às vezes com fontes diferentes, e a ficha tem de
 *   listar as fontes da ocorrência que tem a assistida. Se a URL está em dois
 *   cards diferentes, vence o que tem a chave do título do item; senão, o
 *   primeiro.
 * - Pela chave do título ([keyFallbackAllowed]), vale a ocorrência com mais
 *   fontes tocáveis.
 *
 * Item que não acha card (o canal saiu do catálogo, o escopo passou a ser só
 * Brasil, é um filme) continua como era: aparece com o título da fonte e toca
 * a URL guardada. Sumir com ele tiraria da tela algo que ainda pode tocar.
 * Sem catálogo (`scan` nulo) a fileira é a lista crua.
 */
internal fun continueWatchingCards(history: List<Channel>, scan: CatalogScan?): List<ChannelGroup> =
    libraryCards(history, answer = null, catalog = scan).cards

/**
 * Cards de uma lista da pessoa (histórico ou favoritos) e os itens que cada
 * um representa. Igualdade por conteúdo: a fileira não é refeita quando os
 * cards são os mesmos.
 */
class LibraryCards private constructor(private val rows: List<Row>) {
    internal data class Row(
        val card: ChannelGroup,
        /** Itens da lista que o card junta, na ordem da lista. */
        val entries: List<Channel>,
        /** Card do catálogo ou do índice; falso para a cópia guardada do item. */
        val resolved: Boolean,
    )

    val cards: List<ChannelGroup> = rows.map { it.card }

    /** Mantém a identidade de cada linha, inclusive os ids de retomada. */
    internal fun recentTitles(cinema: Boolean) = of(rows.filter { isVodEntry(it.entries.first()) == cinema })

    private val byCard by lazy {
        java.util.IdentityHashMap<ChannelGroup, Row>(rows.size * 2).apply { rows.forEach { put(it.card, it) } }
    }

    /**
     * Linha do card. O cartão da própria fileira é achado pelo objeto; card
     * vindo de outro lugar (outra fileira, a ficha aberta antes de a fileira
     * ser refeita), pela chave do canal. A cópia guardada de um item só casa
     * com a cópia do mesmo item, nos dois sentidos: a chave dela é o id da
     * fonte, e uma fonte com id igual à chave de um canal não é esse canal.
     */
    private fun rowOf(card: ChannelGroup): Row? =
        byCard[card]
            ?: rows.firstOrNull { it.resolved && it.card.key == card.key && !isSavedCopy(card) }
            ?: rows.firstOrNull { !it.resolved && it.card.key == card.key && it.entries.first().id == card.primary.id }

    /** Itens que este card junta: mais de um quando várias fontes do canal estão na lista. */
    fun entriesOf(card: ChannelGroup): List<Channel> = rowOf(card)?.entries.orEmpty()

    /**
     * Chave do item na fileira: o id do primeiro item da lista que o card
     * representa. É a mesma antes e depois de o card do catálogo (ou do
     * índice) substituir a cópia guardada, então o foco do controle remoto
     * continua no mesmo lugar quando a resposta chega. Os ids da lista não
     * se repetem ([libraryCards]), então as chaves também não.
     */
    fun itemKey(card: ChannelGroup): String = byCard[card]?.entries?.first()?.id ?: card.key

    override fun equals(other: Any?): Boolean = other is LibraryCards && rows == other.rows

    override fun hashCode(): Int = rows.hashCode()

    companion object {
        val EMPTY = LibraryCards(emptyList())

        internal fun of(rows: List<Row>): LibraryCards = if (rows.isEmpty()) EMPTY else LibraryCards(rows)
    }
}

/** Os cards que o índice devolveu, um por canal, no lugar da passada pelo catálogo. */
internal fun lookupScan(answer: LibraryAnswer): CatalogScan = CatalogScan { visit ->
    val seen = HashSet<String>(answer.cards.size * 2)
    for (card in answer.cards.values) if (seen.add(card.key)) visit(card)
}

/**
 * Chaves a pedir ao índice para estes itens: o id da fonte guardada (acha o
 * card que tem a fonte) e a chave do título (acha o canal quando a URL
 * mudou). Filme, episódio e título de addon não são canais e ficam de fora.
 */
internal fun libraryLookupKeys(entries: List<Channel>): Set<String> {
    val keys = LinkedHashSet<String>(entries.size * 2)
    for (entry in entries) {
        if (isVodEntry(entry)) continue
        if (entry.id.isNotBlank()) keys.add(entry.id)
        ChannelGrouping.savedCardKeys(entry).filterTo(keys) { it.isNotBlank() }
    }
    return keys
}

/** O índice já respondeu sobre este item (achando ou não)? */
private fun answered(answer: LibraryAnswer?, entry: Channel): Boolean =
    answer != null && !isVodEntry(entry) && entry.id in answer.asked

/** Card achado para um item; [byTitleOnly] quando só o nome casou (a fonte do item não está nele). */
private class Match(val card: ChannelGroup, val byTitleOnly: Boolean)

/**
 * Card de cada item, com as regras do comentário de [continueWatchingCards]:
 * uma passada pelos cards recolhe o que casa com as URLs e as chaves.
 */
private class CardMatcher(entries: List<Channel>, scan: CatalogScan, private val byId: Map<String, ChannelGroup>) {
    private val byUrl = HashMap<String, ChannelGroup>(entries.size * 2)
    private val byKey = HashMap<String, ChannelGroup>(entries.size * 2)

    init {
        // O que procurar: no máximo um punhado de URLs e de chaves.
        val keysOfUrl = HashMap<String, List<String>>(entries.size * 2)
        val wantedKeys = HashSet<String>(entries.size * 2)
        for (entry in entries) {
            val keys = ChannelGrouping.savedCardKeys(entry)
            if (entry.url.isNotEmpty()) keysOfUrl[entry.url] = keys
            if (!isVodEntry(entry)) wantedKeys.addAll(keys)
        }
        val byKeySources = HashMap<String, Int>(entries.size * 2)
        scan.forEachCard { card ->
            if (card.key in wantedKeys) {
                val sources = SourceChoice.playableCount(card)
                if (sources > (byKeySources[card.key] ?: 0)) {
                    byKey[card.key] = card
                    byKeySources[card.key] = sources
                }
            }
            val variants = card.variants
            for (i in variants.indices) {
                val url = variants[i].url
                val titleKeys = keysOfUrl[url] ?: continue
                val found = byUrl[url]
                if (found == null || (found.key !in titleKeys && card.key in titleKeys)) byUrl[url] = card
            }
        }
    }

    fun match(entry: Channel): Match? {
        byUrl[entry.url]?.let { return Match(it, byTitleOnly = false) }
        // O índice achou o card pelo id da fonte (o mesmo cálculo sobre a
        // URL), mas só devolve as fontes funcionando: a guardada pode não
        // estar mais entre elas. Id igual à chave de um canal não conta: aí
        // o servidor achou o canal pelo nome, não a fonte.
        byId[entry.id]?.let { card ->
            if (card.key != entry.id || card.variants.any { it.id == entry.id }) return Match(card, byTitleOnly = false)
        }
        val named = ChannelGrouping.savedCardKeys(entry).firstNotNullOfOrNull { key ->
            byKey[key]?.takeIf { keyFallbackAllowed(entry, it) }
        }
        return named?.let { Match(it, byTitleOnly = true) }
    }
}

/**
 * Cards de uma lista da pessoa, um por canal, na ordem da lista.
 *
 * Item sobre o qual o índice já respondeu ([answer]) usa os cards dele. Os
 * outros (ainda não pedidos, sem índice, filmes) usam a passada pelo
 * [catalog], como antes do índice; sem catálogo, ficam com a cópia guardada.
 * Com tudo respondido pelo índice, o catálogo nem é percorrido.
 *
 * Item de id repetido na lista é ignorado (vale o primeiro): o id vira a
 * chave do cartão na fileira, e chave repetida derruba a lista.
 *
 * [keepSavedSource] é dos favoritos: quando o índice só achou o canal pelo
 * nome (não conhece a fonte guardada), a fonte que a pessoa favoritou, se é
 * de uma edição do card, entra
 * no fim das fontes do card, para continuar visível e tocável. Ela não vai
 * na frente: fonte que o índice não conhece é quase sempre aposentada ou de
 * URL com token trocado, e abrir nela custaria uma falha a cada "Assistir".
 */
internal fun libraryCards(
    entries: List<Channel>,
    answer: LibraryAnswer?,
    catalog: CatalogScan?,
    keepSavedSource: Boolean = false,
): LibraryCards {
    if (entries.isEmpty()) return LibraryCards.EMPTY
    val seenIds = HashSet<String>(entries.size * 2)
    val unique = entries.filter { seenIds.add(it.id) }
    val fromIndex = unique.filter { answered(answer, it) }
    val rest = if (fromIndex.isEmpty()) unique else unique.filterNot { answered(answer, it) }
    val indexMatcher = if (answer == null || fromIndex.isEmpty()) null else CardMatcher(fromIndex, lookupScan(answer), answer.cards)
    val catalogMatcher = if (catalog == null || rest.isEmpty()) null else CardMatcher(rest, catalog, emptyMap())

    class Building(val card: ChannelGroup?, val head: Channel) {
        // Não chamar o campo de `first`: dentro de um `apply` da lista ele
        // viraria o `getFirst()` dela (JDK 21+), numa lista ainda vazia.
        val entries = arrayListOf(head)
        val saved = ArrayList<Channel>(0)
    }
    val order = ArrayList<Building>(unique.size)
    val byCardKey = HashMap<String, Building>(unique.size * 2)
    for (entry in unique) {
        val fromServer = answered(answer, entry)
        val match = (if (fromServer) indexMatcher else catalogMatcher)?.match(entry)
        val building = if (match == null) {
            Building(null, entry).also { order.add(it) }
        } else {
            byCardKey[match.card.key]?.also { it.entries.add(entry) }
                ?: Building(match.card, entry).also { byCardKey[match.card.key] = it; order.add(it) }
        }
        if (keepSavedSource && fromServer && match?.byTitleOnly == true) building.saved.add(entry)
    }
    return LibraryCards.of(
        order.map { building ->
            val card = building.card
                ?: return@map LibraryCards.Row(building.head.asGroup(), building.entries, resolved = false)
            LibraryCards.Row(
                withSavedSources(withSourceFirst(card, building.head.url), building.saved),
                building.entries,
                resolved = true,
            )
        },
    )
}

/** O card com as fontes guardadas que ele não tem, depois das dele; sem nada a acrescentar, o próprio card. */
private fun withSavedSources(card: ChannelGroup, saved: List<Channel>): ChannelGroup {
    if (saved.isEmpty()) return card
    val urls = card.variants.mapTo(HashSet()) { it.url }
    // Só fonte de edição conhecida e que o card tem: as fontes do card são a
    // fila de queda do player, e a de item antigo pode ser de outro país.
    val extra = saved.mapNotNull { entry ->
        val edition = ChannelGrouping.savedEdition(entry)?.takeIf { it in SourceChoice.editions(card) } ?: return@mapNotNull null
        if (entry.url.isBlank() || !urls.add(entry.url)) null else entry.asGroup().primary.copy(country = edition)
    }
    if (extra.isEmpty()) return card
    val variants = card.variants + extra
    val qualities = (card.qualities + extra.map { it.quality }).distinct()
    return card.copy(variants = variants, variant_count = variants.size, qualities = qualities)
}

/** Card feito de um item guardado ([asGroup]): a chave dele é o id da própria fonte. */
private fun isSavedCopy(card: ChannelGroup): Boolean = card.key == card.primary.id

/**
 * Favoritos que um card representa: os de id igual ao de uma fonte do card,
 * mais os que a fileira de favoritos resolveu para o mesmo canal
 * ([favoriteCards]). O índice só devolve as fontes funcionando, então o
 * favorito guardado por uma fonte que parou, ou achado só pelo nome, não está
 * nas fontes do card; sem a segunda parte o coração aparecia vazio e o toque
 * gravava um favorito novo em vez de tirar o que existia.
 */
internal fun cardFavorites(
    card: ChannelGroup,
    favorites: List<Channel>,
    favoriteCards: LibraryCards,
    /**
     * Ids que a ficha guardou ao abrir. A fileira de favoritos pode perder os
     * cards do índice com a ficha aberta (índice perdido, rota recusada), e
     * sem eles o coração esvaziaria e o toque gravaria a principal.
     */
    known: Set<String> = emptySet(),
): List<Channel> {
    if (favorites.isEmpty()) return emptyList()
    val ids = card.variants.mapTo(HashSet()) { it.id }
    favoriteCards.entriesOf(card).mapTo(ids) { it.id }
    ids.addAll(known)
    return favorites.filter { it.id in ids }
}

/** O coração do card está cheio? Ver [cardFavorites]. */
internal fun isCardFavorite(
    card: ChannelGroup,
    favorites: List<Channel>,
    favoriteCards: LibraryCards = LibraryCards.EMPTY,
    known: Set<String> = emptySet(),
): Boolean = cardFavorites(card, favorites, favoriteCards, known).isNotEmpty()

/**
 * O que o toque no coração do card muda: com algum favorito do card
 * ([cardFavorites]), saem todos; sem nenhum, entra a fonte principal. Cada
 * item é passado ao `toggleFavorite` de sempre, então o formato gravado (uma
 * fonte por favorito) não muda.
 */
internal fun cardFavoriteToggles(
    card: ChannelGroup,
    favorites: List<Channel>,
    favoriteCards: LibraryCards = LibraryCards.EMPTY,
    known: Set<String> = emptySet(),
): List<Channel> = cardFavorites(card, favorites, favoriteCards, known).ifEmpty { listOf(card.primary.toChannel()) }

/**
 * O mesmo card com a fonte de `url` à frente das outras, que seguem na ordem
 * do card para a troca automática. O selo de qualidade passa a ser o da fonte
 * que toca primeiro, para o cartão e a ficha dizerem o que "Assistir agora"
 * abre. O `primary` não muda. Sem a fonte no card, ou com ela já na frente e
 * com a mesma qualidade do selo, devolve o próprio card (nenhuma cópia).
 */
internal fun withSourceFirst(card: ChannelGroup, url: String): ChannelGroup {
    val at = card.variants.indexOfFirst { it.url == url }
    if (at < 0) return card
    val first = card.variants[at]
    if (at == 0) return if (card.quality == first.quality) card else card.copy(quality = first.quality)
    val reordered = ArrayList<ChannelVariant>(card.variants.size)
    reordered.add(first)
    card.variants.forEachIndexed { i, variant -> if (i != at) reordered.add(variant) }
    return card.copy(variants = reordered, quality = first.quality)
}

/**
 * O que a tela de categoria mostra (CAT-02).
 *
 * Sem paginação ([pages] nulo ou de outra categoria) é a categoria do
 * catálogo do aparelho, com as seções de sempre. Com paginação é uma grade
 * só, na ordem do servidor: até a primeira página chegar, os cards do
 * catálogo do aparelho; depois, os das páginas. A chave de cada cartão é a
 * chave do card nas duas listas.
 */
internal data class CategoryView(
    val cards: List<ChannelGroup>,
    /** Grade única alimentada por páginas; as seções ficam para os filtros do servidor. */
    val paged: Boolean,
    /** Mostrar os marcadores de "carregando mais" no fim. */
    val loadingMore: Boolean = false,
    /** Linha de aviso no fim da lista, ou nulo. */
    val notice: String? = null,
)

internal const val CATEGORY_LOAD_FAILED = "Não foi possível carregar mais canais. O app tenta de novo ao rolar a lista."

internal fun categoryCappedNotice(shown: Int, total: Int): String =
    "Mostrando $shown de $total canais. Use a busca para achar os outros."

internal fun categoryView(slug: String, deviceCards: List<ChannelGroup>, pages: CategoryPages?): CategoryView {
    if (pages == null || pages.slug != slug) return CategoryView(deviceCards, paged = false)
    if (!pages.loaded) return CategoryView(if (pages.custom) emptyList() else deviceCards, paged = true)
    return CategoryView(
        cards = pages.cards,
        paged = true,
        loadingMore = pages.loading && pages.nextOffset != null,
        notice = when {
            pages.failed -> CATEGORY_LOAD_FAILED
            pages.capped -> categoryCappedNotice(pages.cards.size, pages.total)
            else -> null
        },
    )
}
