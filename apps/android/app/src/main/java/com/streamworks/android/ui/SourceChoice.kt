package com.streamworks.android.ui

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.ChannelVariant

/**
 * Fontes de um card: quais dá para tocar, como aparecem e qual vem depois.
 *
 * Cada edição do canal (ESPN 2 do Brasil, dos EUA) tem o próprio card, que
 * junta as qualidades. O servidor anterior a 2026-12-22 ainda manda um card
 * com várias edições. No player do celular quem assiste escolhe a edição
 * (quando há mais de uma) e a qualidade, e a fonte exata é do app, que cai
 * para outra da mesma edição e qualidade quando a escolhida falha. Na ficha e
 * nos ajustes do player da TV (ATV-16) cada fonte tocável tem a própria linha
 * ("BR · FHD · Fonte 2"). Tudo aqui parte de [playable]: nunca uma URL vazia,
 * nunca a mesma URL duas vezes.
 */
object SourceChoice {
    private val QUALITY_RANK = mapOf("4K" to 4, "FHD" to 3, "HD" to 2, "SD" to 1)

    private val EDITION_LABELS = mapOf(
        "BR" to "Brasil", "" to "Geral", ChannelGrouping.LATAM to "América Latina",
        "AR" to "Argentina", "US" to "EUA", "MX" to "México", "CL" to "Chile", "CO" to "Colômbia",
        "PT" to "Portugal", "ES" to "Espanha", "GB" to "Reino Unido", "PE" to "Peru", "VE" to "Venezuela",
    )

    /** Filme ou episódio do Cinema: as fontes são cópias dele, na ordem que o servidor escolheu. */
    fun isTitle(group: ChannelGroup): Boolean = group.key.startsWith(VOD_ID_PREFIX)

    fun hasIndividualSources(group: ChannelGroup): Boolean =
        isTitle(group) || group.key.startsWith(com.streamworks.android.data.ADDON_ID_PREFIX)

    /** Países fora da lista curta: o nome vem do sistema, em português. O cartão pede o rótulo a cada desenho. */
    private val systemLabels = java.util.concurrent.ConcurrentHashMap<String, String>()
    private val isoCountries by lazy { java.util.Locale.getISOCountries().toHashSet() }

    fun editionLabel(code: String): String = EDITION_LABELS[code] ?: systemLabels.getOrPut(code) {
        val upper = code.uppercase(java.util.Locale.ROOT)
        if (upper !in isoCountries) upper
        else java.util.Locale.Builder().setRegion(upper).build().getDisplayCountry(java.util.Locale.forLanguageTag("pt-BR")).ifBlank { upper }
    }

    /** Edições do card, na ordem do servidor (Brasil primeiro). */
    fun editions(group: ChannelGroup): List<String> =
        playable(group).map { it.country }.distinct()
            .sortedWith(compareBy<String> { ChannelGrouping.editionRank(it) }.thenBy { it })

    /** Qualidades que a edição tem, da melhor para a pior. */
    fun qualities(group: ChannelGroup, edition: String): List<String> =
        playable(group).filter { it.country == edition }.map { it.quality }.distinct()
            .sortedByDescending { QUALITY_RANK[it] ?: 0 }

    /** Primeira fonte da edição na qualidade; sem ela, a melhor da edição. */
    fun pick(group: ChannelGroup, edition: String, quality: String): ChannelVariant? {
        val sources = playable(group)
        return sources.firstOrNull { it.country == edition && it.quality == quality }
            ?: sources.firstOrNull { it.country == edition }
    }

    /** Acima disto a busca de URL repetida usa um conjunto, não comparação par a par. */
    private const val PAIRWISE_LIMIT = 24

    /**
     * Número do selo "N fontes": quantas URLs distintas e não vazias o card
     * tem (no mínimo 1, a principal). É a conta única do selo do cartão, do
     * herói, da busca, da ficha e do player (ATV-16): antes o selo dizia
     * "4 fontes" e a ficha mostrava só "SD".
     *
     * Roda para cada cartão da tela inicial, então não aloca no caso comum:
     * as fontes de um card são poucas e cada URL é comparada com as
     * anteriores. Só card com muitas fontes usa um conjunto.
     */
    fun playableCount(group: ChannelGroup): Int {
        val variants = group.variants
        val size = variants.size
        var count = 0
        if (size <= PAIRWISE_LIMIT) {
            for (i in 0 until size) {
                val url = variants[i].url
                if (url.isBlank()) continue
                var repeated = false
                for (j in 0 until i) {
                    if (variants[j].url == url) {
                        repeated = true
                        break
                    }
                }
                if (!repeated) count++
            }
        } else {
            val seen = HashSet<String>(size * 2)
            for (i in 0 until size) {
                val url = variants[i].url
                if (url.isNotBlank() && seen.add(url)) count++
            }
        }
        return if (count == 0) 1 else count
    }

    /**
     * Fontes que o card pode tocar, na ordem do card: uma por URL, sem as de
     * URL vazia. Sem nada a tirar, é a própria lista do card (nenhuma cópia).
     * Card sem nenhuma URL devolve só a principal, para a conta não dar zero.
     */
    fun playable(group: ChannelGroup): List<ChannelVariant> {
        val variants = group.variants
        if (variants.isNotEmpty() && playableCount(group) == variants.size && variants[0].url.isNotBlank()) return variants
        val sources = variants.filter { it.url.isNotBlank() }.distinctBy { it.url }
        return sources.ifEmpty { listOf(group.primary) }
    }

    /** Fontes listadas na ficha: nenhuma quando o card só tem uma. */
    fun sourceRows(group: ChannelGroup): List<ChannelVariant> = playable(group).let { if (it.size > 1) it else emptyList() }

    /**
     * Edição como aparece na linha: 2 a 5 letras ASCII maiúsculas ("BR",
     * "LATAM"). Qualquer outra coisa que a fonte mande no campo (bandeira,
     * símbolo, texto longo) é omitida: emoji não tem glifo na caixa.
     */
    fun editionCode(country: String): String? {
        val code = country.trim().uppercase(java.util.Locale.ROOT)
        if (code.length !in 2..5) return null
        return if (code.all { it in 'A'..'Z' }) code else null
    }

    /**
     * Partes da linha de uma fonte: edição pelo código do país (quando há),
     * qualidade e "Fonte N" (a posição em `sources`, o nome que o player usa).
     */
    fun rowParts(sources: List<ChannelVariant>, variant: ChannelVariant): List<String> =
        if (variant.addonLabel != null) listOf(variantName(sources, variant))
        else listOfNotNull(
            editionCode(variant.country),
            variant.label.takeIf { it.isNotEmpty() && variant.id.startsWith(VOD_ID_PREFIX) },
            variant.quality.trim().ifEmpty { null },
            healthLabel(variant.indexHealth),
            variantName(sources, variant),
        )

    fun healthLabel(value: String): String? = when (value) {
        "ok" -> "Estável"
        "instavel" -> "Instável"
        "descansando" -> "Em pausa"
        "nao_testado" -> "Sem teste"
        "falhou" -> "Falhou"
        else -> null
    }

    /** Linha da fonte como texto corrido: "BR · FHD · Fonte 1". */
    fun rowLabel(sources: List<ChannelVariant>, variant: ChannelVariant): String =
        rowParts(sources, variant).joinToString(" · ")

    /** Nome da edição da fonte; nulo quando o card só tem fontes sem país. */
    fun editionName(group: ChannelGroup, variant: ChannelVariant): String? =
        if (variant.country.isNotBlank() || editions(group).size > 1) editionLabel(variant.country) else null

    /** Rótulo para quem assiste: "Brasil · FHD" (só a qualidade se não há país). */
    fun label(group: ChannelGroup, variant: ChannelVariant): String =
        if (variant.addonLabel != null) variantName(playable(group), variant)
        else listOfNotNull(editionName(group, variant), variant.quality).joinToString(" · ")

    /**
     * Próxima fonte quando a atual falha: a seguinte da mesma edição e
     * qualidade, senão a seguinte da mesma edição, senão a seguinte da lista.
     * Sempre adiante na lista de [playable], para a queda automática nunca
     * andar em círculo nem parar numa URL vazia ou repetida.
     *
     * Num filme, vale a ordem do servidor: ela já põe o dublado antes do
     * legendado e alterna os servidores, e a qualidade não pode passar na
     * frente do idioma. Num título de addon também, mas o 4K que não abriu
     * leva à primeira fonte de outra qualidade: na caixa de TV, insistir na
     * mesma qualidade gastava as trocas com arquivos do mesmo tamanho.
     */
    fun next(group: ChannelGroup, currentUrl: String): ChannelVariant? {
        val sources = playable(group)
        val index = sources.indexOfFirst { it.url == currentUrl }
        if (index < 0) return null
        val current = sources[index]
        val after = sources.drop(index + 1).filterNot { it.addonSource?.ace == true }
        if (isTitle(group)) return after.firstOrNull()
        if (group.key.startsWith(com.streamworks.android.data.ADDON_ID_PREFIX)) {
            return after.firstOrNull { current.quality != "4K" || it.quality != "4K" } ?: after.firstOrNull()
        }
        return after.firstOrNull { it.country == current.country && it.quality == current.quality }
            ?: after.firstOrNull { it.country == current.country }
            ?: after.firstOrNull()
    }

    /**
     * Próxima fonte de um canal que estava no ar e caiu. Dá a volta na lista:
     * a primeira pode já ter voltado, e na mesma edição e qualidade ela vale
     * mais que a seguinte pior. [resting] são as que caíram há pouco.
     */
    fun nextLive(group: ChannelGroup, currentUrl: String, resting: Set<String>): ChannelVariant? {
        val sources = playable(group)
        val index = sources.indexOfFirst { it.url == currentUrl }
        if (index < 0) return sources.firstOrNull { it.url !in resting }
        val current = sources[index]
        val others = (sources.drop(index + 1) + sources.take(index)).filter { it.url !in resting }
        return others.firstOrNull { it.country == current.country && it.quality == current.quality }
            ?: others.filter { it.country == current.country }.maxByOrNull { QUALITY_RANK[it.quality] ?: 0 }
            ?: others.firstOrNull()
    }
}

/** Fonte que caiu descansa um minuto antes de ser tentada de novo. */
internal const val LIVE_SOURCE_REST_MS = 60_000L

/** Com todas as fontes caídas, a espera entre uma tentativa e outra. */
internal const val LIVE_ROUND_DELAY_MS = 5_000L

/** Sem nenhuma fonte de volta neste prazo, a tela mostra o erro. */
internal const val LIVE_RECOVERY_LIMIT_MS = 10 * 60_000L

internal data class LiveFallback(val url: String, val delayMs: Long)

/**
 * Para onde vai um canal que estava no ar: a próxima fonte que não caiu há
 * pouco, já; com todas caídas, a que caiu há mais tempo, depois de uma pausa.
 * [failedAt] guarda quando cada URL caiu, inclusive a atual.
 */
internal fun liveFallback(group: ChannelGroup, currentUrl: String, failedAt: Map<String, Long>, now: Long): LiveFallback? {
    val resting = failedAt.filterValues { now - it < LIVE_SOURCE_REST_MS }.keys
    SourceChoice.nextLive(group, currentUrl, resting)?.takeIf { it.url.isNotBlank() }?.let { return LiveFallback(it.url, 0) }
    return SourceChoice.playable(group).filter { it.url.isNotBlank() }
        .minByOrNull { failedAt[it.url] ?: 0 }?.let { LiveFallback(it.url, LIVE_ROUND_DELAY_MS) }
}

/** Fonte que "Assistir" abre: a primeira tocável não denunciada; com todas denunciadas, a primeira. */
internal fun firstSourceToPlay(group: ChannelGroup, reported: Set<String>): ChannelVariant {
    val all = SourceChoice.playable(group)
    val sources = all.filterNot { it.addonSource?.ace == true }.ifEmpty { all }
    return sources.firstOrNull { it.url !in reported } ?: sources.first()
}
