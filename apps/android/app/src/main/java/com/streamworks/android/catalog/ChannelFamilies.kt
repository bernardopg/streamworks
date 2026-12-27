package com.streamworks.android.catalog

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * Porte de `src/channel_families.py`: registro canônico de famílias de canais.
 *
 * Lê `channel_families.json` dos recursos Java (cópia idêntica de
 * `src/channel_families.json`; `tests/test_channel_families.py` reprova a
 * divergência). Recurso Java e não asset porque [ChannelGrouping] e
 * [Categorizer] são objetos puros, sem `Context`, e os testes de JVM leem o
 * mesmo arquivo.
 *
 * Decide marca, prateleira e palavras-chave próprias de uma família; a chave do
 * card continua vindo de [ChannelGrouping.channelGroupKey].
 */
object ChannelFamilies {

    @Serializable
    private data class RawFamily(
        val id: String,
        val brand: String,
        val country: String = "",
        val shelf: String = "",
        val sports: List<String> = emptyList(),
        val keys: List<String> = emptyList(),
        val keywords: List<String> = emptyList(),
    )

    @Serializable
    private data class RawRadio(
        val groups: List<String> = emptyList(),
        val titles: List<String> = emptyList(),
        val blocked_shelves: List<String> = emptyList(),
    )

    @Serializable
    private data class RawAdult(
        val groups: List<String> = emptyList(),
        val titles: List<String> = emptyList(),
    )

    @Serializable
    private data class RawRegistry(
        val families: List<RawFamily> = emptyList(),
        val radio: RawRadio = RawRadio(),
        val adult: RawAdult = RawAdult(),
    )

    class Family(
        val id: String,
        val brand: String,
        val country: String,
        val shelf: String,
        val sports: List<String>,
        val keys: Regex,
        val keywords: Set<String>,
        val order: Int,
    )

    class Registry(
        val families: List<Family>,
        val radioGroups: List<Regex>,
        val radioTitles: List<Regex>,
        val radioBlockedShelves: Set<String>,
        val adultGroups: List<Regex>,
        val adultTitles: List<Regex>,
        /** palavra-chave → id da família dona. */
        val keywordOwner: Map<String, String>,
    )

    private val json = Json { ignoreUnknownKeys = true }

    fun parse(text: String): Registry {
        val raw = json.decodeFromString(RawRegistry.serializer(), text)
        val owner = HashMap<String, String>()
        val families = raw.families.mapIndexed { order, f ->
            val keywords = f.keywords.map { it.lowercase() }.toSet()
            for (word in keywords) {
                require(word !in owner) { "palavra-chave '$word' com duas famílias donas" }
                owner[word] = f.id
            }
            Family(
                id = f.id,
                brand = f.brand,
                country = f.country.uppercase(),
                shelf = f.shelf,
                sports = f.sports,
                keys = Regex(f.keys.joinToString("|") { "(?:$it)" }),
                keywords = keywords,
                order = order,
            )
        }
        return Registry(
            families = families,
            // (?iu): o re.I do Python ignora caixa também fora do ASCII ("RÁDIO").
            radioGroups = raw.radio.groups.map { Regex("(?iu)$it") },
            radioTitles = raw.radio.titles.map { Regex("(?iu)$it") },
            radioBlockedShelves = raw.radio.blocked_shelves.toSet(),
            adultGroups = raw.adult.groups.map { Regex("(?iu)$it") },
            adultTitles = raw.adult.titles.map { Regex("(?iu)$it") },
            keywordOwner = owner,
        )
    }

    val registry: Registry by lazy {
        val stream = checkNotNull(ChannelFamilies::class.java.getResourceAsStream("/channel_families.json")) {
            "channel_families.json ausente dos recursos"
        }
        parse(stream.bufferedReader(Charsets.UTF_8).use { it.readText() })
    }

    private val familyCache = java.util.concurrent.ConcurrentHashMap<String, Any>()
    private val NONE = Any()

    /** Família dona da chave de card, ou `null`. */
    fun familyForKey(key: String): Family? {
        val hit = familyCache.getOrPut(key) {
            registry.families.firstOrNull { it.keys.matches(key) } ?: NONE
        }
        return hit as? Family
    }

    /** Estação de rádio: grupo de rádio, frequência AM/FM ou "Rádio ..." no título. */
    fun isRadio(title: String, group: String = ""): Boolean {
        val reg = registry
        if (group.isNotEmpty() && reg.radioGroups.any { it.containsMatchIn(group) }) return true
        return reg.radioTitles.any { it.containsMatchIn(title) }
    }

    fun radioBlocked(shelf: String): Boolean = shelf in registry.radioBlockedShelves

    /** Conteúdo adulto pelos marcadores locais do registro (grupo ou título). */
    fun isAdult(title: String, group: String = ""): Boolean {
        val reg = registry
        if (group.isNotEmpty() && reg.adultGroups.any { it.containsMatchIn(group) }) return true
        return reg.adultTitles.any { it.containsMatchIn(title) }
    }

    /**
     * `keyword` (minúsculo) aparece em `text` (minúsculo) como início de
     * palavra; palavra de família ("premiere", "espn") só vale para a própria
     * família.
     *
     * Sem regex de propósito: o catálogo montado no aparelho faz milhões
     * destas consultas, e na caixa de TV elas tomavam minutos.
     */
    fun keywordMatches(keyword: String, text: String, familyId: String = ""): Boolean {
        if (!startsAWord(keyword, text)) return false
        val owner = registry.keywordOwner[keyword]
        return owner == null || owner == familyId
    }

    private fun startsAWord(word: String, text: String): Boolean {
        if (word.isEmpty()) return false
        var at = text.indexOf(word)
        while (at >= 0) {
            val before = if (at == 0) ' ' else text[at - 1]
            // Até 2 letras (rt, dw) exige fim de palavra; as demais aceitam sufixo.
            val after = if (word.length > 2) ' ' else text.getOrElse(at + word.length) { ' ' }
            if (before !in 'a'..'z' && before !in '0'..'9' && after !in 'a'..'z') return true
            at = text.indexOf(word, at + 1)
        }
        return false
    }
}
