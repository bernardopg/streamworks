package com.streamworks.android.addons

import com.streamworks.android.data.AddonSection
import java.text.Normalizer

/**
 * ADD-23: seções do Cinema (Animes, Doramas, Novelas, Novelinhas e Desenhos)
 * sem servidor. Mesma regra de `src/cinema_sections.py`, com os mesmos vetores
 * (`tests/fixtures/addons/section_vectors.json`). Só o nome da estante é lido,
 * nunca o título da obra.
 */
object CinemaSections {
    /** Seções na ordem em que aparecem; o id vale também como tipo de catálogo. */
    val LABELS = linkedMapOf(
        "anime" to "Animes",
        "dorama" to "Doramas",
        "novela" to "Novelas",
        "novelinha" to "Novelinhas",
        "desenho" to "Desenhos",
    )
    private val BASE = mapOf("movie" to "movie", "series" to "series", "tv" to "live", "channel" to "live")
    private val MARKS = Regex("\\p{M}+")
    private val NOT_WORD = Regex("[^a-z0-9]+")

    // A ordem decide o empate, como no servidor: "Novelinha" contém "novela".
    private val RULES = listOf(
        "novelinha" to "\\bnovelinhas?\\b|\\bmini ?novelas?\\b|\\bdramas? curtos?\\b|\\bshort dramas?\\b" +
            "|\\bmicro ?dramas?\\b|\\breels? ?shorts?\\b|\\bdramas? verticais\\b|\\bdrama vertical\\b",
        "anime" to "\\banimes?\\b|\\bdonghuas?\\b|\\bcruncho?y?roll\\b|\\bfunimation\\b",
        "dorama" to "\\bdoramas?\\b|\\b[kcj] ?dramas?\\b|\\bdramas? (?:coreanos?|asiaticos?|japoneses?|chineses?)\\b" +
            "|\\b(?:korean|asian) dramas?\\b",
        "novela" to "\\b(?:tele)?novelas?\\b|\\bsoap(?: operas?)?\\b|\\bturcas?\\b",
        "desenho" to "\\bdesenhos?\\b|\\bkids?\\b|\\binfanti(?:l|s)\\b|\\bcartoons?\\b|\\bcriancas?\\b" +
            "|\\banimac(?:ao|oes)\\b|\\banimations?\\b",
    ).map { (section, pattern) -> section to Regex(pattern) }

    private fun fold(value: String) =
        NOT_WORD.replace(Normalizer.normalize(value, Normalizer.Form.NFKD).replace(MARKS, "").lowercase(), " ").trim()

    /** Seção do nome de uma estante (catálogo ou grupo); vazio se nenhuma. */
    fun classify(vararg names: String): String {
        val text = names.map(::fold).filter { it.isNotEmpty() }.joinToString(" ")
        if (text.isEmpty()) return ""
        return RULES.firstOrNull { (_, rule) -> rule.containsMatchIn(text) }?.first.orEmpty()
    }

    /** Estante de um catálogo: o tipo de seção vence o nome, e canal é sempre `live`. */
    fun forCatalog(type: String, vararg names: String): String {
        if (type in LABELS) return type
        val base = BASE[type].orEmpty()
        return if (base.isEmpty() || base == "live") base else classify(*names).ifEmpty { base }
    }

    /** As seções presentes em [shelves] (uma estante por fileira), na ordem da barra. */
    fun present(shelves: List<String>): List<AddonSection> = LABELS.mapNotNull { (id, label) ->
        shelves.count { it == id }.takeIf { it > 0 }?.let { AddonSection(id, label, it) }
    }
}
