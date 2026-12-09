package com.streamworks.android.ui

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.ChannelVariant

/**
 * Escolha da fonte por edição (país) e qualidade, no lugar de "Fonte 1…40".
 *
 * Desde 2026-12-08 um card junta as edições do canal (ESPN 2 do Brasil, da
 * Argentina, da América Latina) e as qualidades. Quem assiste escolhe a edição
 * e a qualidade; a fonte exata é do app, que cai para outra da mesma edição e
 * qualidade quando a escolhida falha.
 */
object SourceChoice {
    private val QUALITY_RANK = mapOf("4K" to 4, "FHD" to 3, "HD" to 2, "SD" to 1)

    private val EDITION_LABELS = mapOf(
        "BR" to "Brasil", "" to "Geral", ChannelGrouping.LATAM to "América Latina",
        "AR" to "Argentina", "US" to "EUA", "MX" to "México", "CL" to "Chile", "CO" to "Colômbia",
        "PT" to "Portugal", "ES" to "Espanha", "GB" to "Reino Unido", "PE" to "Peru", "VE" to "Venezuela",
    )

    fun editionLabel(code: String): String = EDITION_LABELS[code] ?: code.uppercase()

    /** Edições do card, na ordem do servidor (Brasil primeiro). */
    fun editions(group: ChannelGroup): List<String> =
        group.variants.map { it.country }.distinct()
            .sortedWith(compareBy<String> { ChannelGrouping.editionRank(it) }.thenBy { it })

    /** Qualidades que a edição tem, da melhor para a pior. */
    fun qualities(group: ChannelGroup, edition: String): List<String> =
        group.variants.filter { it.country == edition }.map { it.quality }.distinct()
            .sortedByDescending { QUALITY_RANK[it] ?: 0 }

    /** Primeira fonte da edição na qualidade; sem ela, a melhor da edição. */
    fun pick(group: ChannelGroup, edition: String, quality: String): ChannelVariant? =
        group.variants.firstOrNull { it.country == edition && it.quality == quality }
            ?: group.variants.firstOrNull { it.country == edition }

    /** Rótulo para quem assiste: "Brasil · FHD" (só a qualidade se há uma edição). */
    fun label(group: ChannelGroup, variant: ChannelVariant): String =
        if (editions(group).size > 1) "${editionLabel(variant.country)} · ${variant.quality}" else variant.quality

    /**
     * Próxima fonte quando a atual falha: a seguinte da mesma edição e
     * qualidade, senão a seguinte da mesma edição, senão a seguinte da lista.
     * Sempre adiante na lista, para a queda automática nunca andar em círculo.
     */
    fun next(group: ChannelGroup, currentUrl: String): ChannelVariant? {
        val index = group.variants.indexOfFirst { it.url == currentUrl }
        if (index < 0) return null
        val current = group.variants[index]
        val after = group.variants.drop(index + 1)
        return after.firstOrNull { it.country == current.country && it.quality == current.quality }
            ?: after.firstOrNull { it.country == current.country }
            ?: after.firstOrNull()
    }
}
