package com.streamworks.android.catalog

import java.security.MessageDigest
import java.text.Normalizer
import java.util.Locale

/**
 * Porte fiel da limpeza de títulos e do agrupamento de canais de
 * `control_room_server.py`. Regexes e constantes replicados verbatim para que
 * o catálogo local agrupe igual ao backend desktop.
 */
object ChannelGrouping {

    // ---- Limpeza de título -------------------------------------------------

    private val TITLE_BULLET_RE = Regex("""\s+[•·]\s+.+$""")
    private val TITLE_PIPE_CC_RE = Regex("""\s+\|\s+[A-Z]{2,3}\s*$""")
    private val CODEC_SUFFIX_RE = Regex(
        """\s*\(H\.?26[45]\)\s*$|\s*\(HEVC\)\s*$|\s*HEVC\s*$""",
        RegexOption.IGNORE_CASE,
    )
    private val MULTISPACE_RE = Regex("""\s{2,}""")

    private val GARBAGE_MARKERS = listOf(
        "chrome/", "mozilla/", "gecko)", "tvg-id=", "iptv-group=", "tvg-logo=", "tvg-name=",
    )

    // ---- Agrupamento -------------------------------------------------------

    private val QUALITY_RANK = mapOf("4K" to 4, "FHD" to 3, "HD" to 2, "SD" to 1)

    private val QUALITY_TOKEN_RE = Regex(
        """\b(?:4K|UHD|2160P?|FHD|FULL\s*HD|1080P?|HD|720P?|SD|480P?|HQ|HEVC|H\.?26[45])\b""",
        RegexOption.IGNORE_CASE,
    )
    private val VARIANT_TAG_RE = Regex("""\s*[\[(][^\[\]()]*[\])]""")
    private val SUPERSCRIPT_RE = Regex("""[¹²³⁰-⁹]+""")
    private val EDGE_NOISE_RE = Regex("""^[\s\-|•·:]+|[\s\-|•·:]+$""")
    private val GLUED_NUM_RE = Regex("""([A-Za-z])(\d{1,2})$""")
    private val TRAILING_NUM_RE = Regex("""\s+\d{1,3}$""")

    fun channelId(url: String): String {
        val digest = MessageDigest.getInstance("MD5").digest(url.toByteArray())
        return digest.joinToString("") { "%02x".format(it) }.substring(0, 12)
    }

    fun isGarbageTitle(title: String): Boolean {
        if (title.length > 250) return true
        val tl = title.lowercase(Locale.ROOT)
        return GARBAGE_MARKERS.any { it in tl }
    }

    /** Reinterpreta mojibake (UTF-8 lido como cp1252/latin-1). */
    private fun fixMojibake(s: String): String {
        for (charset in listOf("windows-1252", "ISO-8859-1")) {
            runCatching {
                val cs = charset(charset)
                val bytes = s.toByteArray(cs)
                val fixed = String(bytes, Charsets.UTF_8)
                if (fixed != s && !fixed.contains('�')) return fixed
            }
        }
        return s
    }

    fun cleanTitle(title: String): String {
        var t = TITLE_BULLET_RE.replace(title, "").trim()
        t = TITLE_PIPE_CC_RE.replace(t, "").trim()
        t = CODEC_SUFFIX_RE.replace(t, "").trim()
        t = MULTISPACE_RE.replace(t, " ").trim()
        val fixed = fixMojibake(t)
        if (fixed != t && !fixed.contains('�')) t = fixed
        return t.ifBlank { title.trim() }
    }

    fun detectQuality(title: String): String {
        val t = title.lowercase(Locale.ROOT)
        if (listOf("4k", "uhd", "2160").any { it in t }) return "4K"
        if (listOf("fhd", "1080").any { it in t }) return "FHD"
        if (listOf("hd", "720").any { it in t }) return "HD"
        return "SD"
    }

    private fun stripAccents(text: String): String =
        Normalizer.normalize(text, Normalizer.Form.NFKD)
            .filter { !it.isMark() }

    private fun Char.isMark(): Boolean {
        val type = Character.getType(this)
        return type == Character.NON_SPACING_MARK.toInt() ||
            type == Character.COMBINING_SPACING_MARK.toInt() ||
            type == Character.ENCLOSING_MARK.toInt()
    }

    // channelBaseName roda 8 regexes pesados; memoizar por cleanTitle corta o
    // custo dominante do sync (28k canais, chamado 3×/canal entre key/brand/display).
    private val baseNameCache = java.util.concurrent.ConcurrentHashMap<String, String>()

    /** Chave de agrupamento estável (preserva número, remove qualidade/tags/acentos). */
    fun channelBaseName(cleanTitle: String): String =
        baseNameCache.getOrPut(cleanTitle) { computeBaseName(cleanTitle) }

    private fun computeBaseName(cleanTitle: String): String {
        var t = SUPERSCRIPT_RE.replace(cleanTitle, "")
        t = VARIANT_TAG_RE.replace(t, "")
        t = QUALITY_TOKEN_RE.replace(t, " ")
        t = EDGE_NOISE_RE.replace(t, "")
        t = MULTISPACE_RE.replace(t, " ").trim()
        t = stripAccents(t).uppercase(Locale.ROOT)
        t = GLUED_NUM_RE.replace(t) { "${it.groupValues[1]} ${it.groupValues[2]}" }
        t = MULTISPACE_RE.replace(t, " ").trim()
        return t.ifBlank { stripAccents(cleanTitle).uppercase(Locale.ROOT).trim() }
    }

    /** Marca/emissora: nome-base sem o número final. */
    fun channelBrand(cleanTitle: String): String {
        val base = channelBaseName(cleanTitle)
        val brand = TRAILING_NUM_RE.replace(base, "").trim()
        return brand.ifBlank { base }
    }

    /** Nome humano: remove qualidade/tags mas preserva acentos e capitalização. */
    fun channelDisplayName(cleanTitle: String): String {
        var t = SUPERSCRIPT_RE.replace(cleanTitle, "")
        t = VARIANT_TAG_RE.replace(t, "")
        t = QUALITY_TOKEN_RE.replace(t, " ")
        t = EDGE_NOISE_RE.replace(t, "")
        t = MULTISPACE_RE.replace(t, " ").trim()
        t = GLUED_NUM_RE.replace(t) { "${it.groupValues[1]} ${it.groupValues[2]}" }
        t = MULTISPACE_RE.replace(t, " ").trim()
        return t.ifBlank { cleanTitle.trim() }
    }

    /** Rótulo curto da variante: "FHD · br-main [ALTER]". */
    fun variantLabel(ch: Channel): String {
        val quality = ch.quality
        val source = ch.source.ifBlank { "fonte" }
        val tag = VARIANT_TAG_RE.find(ch.title)?.value?.trim().orEmpty()
        val sup = SUPERSCRIPT_RE.find(ch.title)?.value.orEmpty()
        val extra = when {
            tag.isNotEmpty() -> " $tag"
            sup.isNotEmpty() -> " alt$sup"
            else -> ""
        }
        return "$quality · $source$extra"
    }

    /** Agrupa canais por nome-base, preservando variantes (fonte/qualidade). */
    fun buildChannelGroups(channels: List<Channel>): List<ChannelGroup> {
        data class Acc(
            val key: String,
            val displayName: String,
            val brand: String,
            var logo: String,
            val group: String,
            val seenUrls: MutableSet<String> = HashSet(),
            val variants: MutableList<ChannelVariant> = ArrayList(),
        )

        val groups = LinkedHashMap<String, Acc>()
        for (ch in channels) {
            val key = channelBaseName(ch.title)
            val acc = groups.getOrPut(key) {
                Acc(
                    key = key,
                    displayName = channelDisplayName(ch.title),
                    brand = channelBrand(ch.title),
                    logo = ch.logo,
                    group = ch.group,
                )
            }
            if (ch.url in acc.seenUrls) continue
            acc.seenUrls.add(ch.url)
            if (acc.logo.isBlank() && ch.logo.isNotBlank()) acc.logo = ch.logo
            acc.variants.add(
                ChannelVariant(
                    id = ch.id,
                    title = ch.title,
                    url = ch.url,
                    logo = ch.logo,
                    group = ch.group,
                    source = ch.source,
                    quality = ch.quality,
                    tvg_id = ch.tvg_id,
                    label = variantLabel(ch),
                ),
            )
        }

        return groups.values.map { acc ->
            val variants = acc.variants.sortedWith(
                compareByDescending<ChannelVariant> { QUALITY_RANK[it.quality] ?: 0 }
                    .thenBy { it.source }
                    .thenBy { it.title },
            )
            val qualities = variants.map { it.quality }.distinct()
                .sortedByDescending { QUALITY_RANK[it] ?: 0 }
            ChannelGroup(
                key = acc.key,
                display_name = acc.displayName,
                brand = acc.brand,
                logo = acc.logo,
                group = acc.group,
                quality = qualities.firstOrNull() ?: "SD",
                qualities = qualities,
                variant_count = variants.size,
                primary = variants.first(),
                variants = variants,
            )
        }
    }
}
