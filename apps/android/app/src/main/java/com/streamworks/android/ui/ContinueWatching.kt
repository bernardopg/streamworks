package com.streamworks.android.ui

import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.ChannelVariant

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
private const val VOD_ID_PREFIX = "vod:"

/** Filme, episódio ou título de addon no histórico: não é canal do catálogo. */
internal fun isVodEntry(entry: Channel): Boolean =
    entry.group == VOD_GROUP || entry.group == ADDON_GROUP || entry.id.startsWith(VOD_ID_PREFIX)

/**
 * Quando a URL do item não está mais no catálogo, ele ainda pode ser o card
 * de mesmo nome (URL com token trocado, fonte aposentada). Só vale se:
 *
 * - o item não é filme, episódio nem título de addon: o filme "Viva" não é o
 *   canal Viva;
 * - a edição que o título declara é nenhuma ou é uma das do card: com o
 *   catálogo só do Brasil, "ESPN CO" não vira o ESPN brasileiro.
 *
 * Fora disso o item fica como está, com o título da fonte e a URL guardada.
 */
internal fun keyFallbackAllowed(entry: Channel, card: ChannelGroup): Boolean {
    if (isVodEntry(entry)) return false
    val edition = ChannelGrouping.channelEdition(entry.title)
    if (edition.isEmpty()) return true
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
internal fun continueWatchingCards(history: List<Channel>, scan: CatalogScan?): List<ChannelGroup> {
    if (history.isEmpty()) return emptyList()
    if (scan == null) return history.distinctBy { it.id }.map { it.asGroup() }

    // O que procurar: no máximo um punhado de URLs e de chaves.
    val keyOfUrl = HashMap<String, String>(history.size * 2)
    val wantedKeys = HashSet<String>(history.size * 2)
    for (entry in history) {
        val key = ChannelGrouping.cardKey(entry.title, entry.group)
        if (entry.url.isNotEmpty()) keyOfUrl[entry.url] = key
        if (!isVodEntry(entry)) wantedKeys.add(key)
    }
    val byUrl = HashMap<String, ChannelGroup>(history.size * 2)
    val byKey = HashMap<String, ChannelGroup>(history.size * 2)
    val byKeySources = HashMap<String, Int>(history.size * 2)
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
            val titleKey = keyOfUrl[url] ?: continue
            val found = byUrl[url]
            if (found == null || (found.key != titleKey && card.key == titleKey)) byUrl[url] = card
        }
    }

    val cards = ArrayList<ChannelGroup>(history.size)
    // As chaves viram chave de item da fileira: nenhuma pode repetir.
    val seen = HashSet<String>()
    for (entry in history) {
        val card = byUrl[entry.url]
            ?: byKey[ChannelGrouping.cardKey(entry.title, entry.group)]?.takeIf { keyFallbackAllowed(entry, it) }
        if (card == null) {
            if (seen.add(entry.id)) cards.add(entry.asGroup())
        } else if (seen.add(card.key)) {
            cards.add(withSourceFirst(card, entry.url))
        }
    }
    return cards
}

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
