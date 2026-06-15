package com.streamworks.android.catalog

/**
 * Porte do parser M3U de `iptv_pipeline.py`.
 *
 * - [parseExtinf] espelha `parse_extinf` (ATTR_RE + título após a primeira vírgula).
 * - [parseM3u] espelha `_parse_m3u_file` (pareia #EXTINF com a URL seguinte, BOM, directives).
 * - [normalize] espelha `normalize_playlist` (schemes permitidos, BLOCK_PATTERNS, dedup por URL).
 */
object M3uParser {

    // ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
    private val ATTR_RE = Regex("""([A-Za-z0-9_-]+)="([^"]*)"""")

    // URL_RE = r"^[a-zA-Z][a-zA-Z0-9+.-]*://"
    private val URL_RE = Regex("""^[a-zA-Z][a-zA-Z0-9+.\-]*://""")

    // Schemes de mídia aceitos por normalize_playlist.
    private val ALLOWED_SCHEMES = listOf(
        "http://", "https://", "rtmp://", "rtmps://", "rtp://", "udp://",
    )

    // BLOCK_PATTERNS (iptv_pipeline.py linhas 135-142).
    private val BLOCK_PATTERNS = listOf(
        Regex("""token=\*\*\*""", RegexOption.IGNORE_CASE),
        Regex("""example\.com""", RegexOption.IGNORE_CASE),
        Regex("""localhost""", RegexOption.IGNORE_CASE),
        Regex("""placeholder""", RegexOption.IGNORE_CASE),
        Regex("""sample\s*stream""", RegexOption.IGNORE_CASE),
        Regex("""test\s*stream""", RegexOption.IGNORE_CASE),
    )

    /** Parseia uma linha #EXTINF → (attrs, title). */
    fun parseExtinf(line: String): Pair<Map<String, String>, String> {
        val body = if (line.startsWith("#EXTINF:")) line.substring(8) else line
        val attrs = LinkedHashMap<String, String>()
        for (m in ATTR_RE.findAll(body)) {
            attrs[m.groupValues[1]] = m.groupValues[2]
        }
        val title = if (body.contains(",")) {
            body.substringAfter(",").trim()
        } else {
            ""
        }
        return attrs to title
    }

    /**
     * Itera as linhas do conteúdo M3U, pareando #EXTINF com a URL seguinte.
     * `source`/`sourceGroup` vêm da SourceSpec de origem.
     */
    fun parseM3u(content: String, source: SourceSpec): List<Entry> {
        val entries = ArrayList<Entry>()
        var pendingExtinf = ""

        for (rawLine in content.lineSequence()) {
            val line = rawLine.removePrefix("\uFEFF").trimEnd('\r', '\n').trim()
            if (line.isEmpty() || line == "#EXTM3U") continue

            when {
                line.startsWith("#EXTINF:") -> pendingExtinf = line
                line.startsWith("#") -> {
                    // #EXTGRP, #EXTVLCOPT, #KODIPROP e afins — ignorados aqui
                    // (normalize só preserva metadados úteis; o app não os usa).
                }
                URL_RE.containsMatchIn(line) -> {
                    val (attrs, extinfTitle) = parseExtinf(pendingExtinf)
                    val title = extinfTitle.ifBlank {
                        line.substringAfterLast('/').substringBefore('?').ifBlank { "Canal" }
                    }
                    entries.add(
                        Entry(
                            source = source.name,
                            sourceGroup = source.group,
                            url = line,
                            title = title,
                            attrs = attrs,
                            rawExtinf = pendingExtinf,
                        ),
                    )
                    pendingExtinf = ""
                }
                else -> pendingExtinf = ""
            }
        }
        return entries
    }

    /**
     * Aplica os filtros de normalize_playlist a uma lista de entries vinda do merge:
     * rejeita schemes não-media, BLOCK_PATTERNS e filtros custom, deduplica por URL.
     */
    fun normalize(entries: List<Entry>, customFilters: List<Regex>): List<Entry> {
        val seen = HashSet<String>()
        val out = ArrayList<Entry>(entries.size)
        for (e in entries) {
            val url = e.url.trim()
            if (ALLOWED_SCHEMES.none { url.startsWith(it, ignoreCase = true) }) continue
            if (url in seen) continue

            val haystack = buildString {
                append(url); append(' ')
                append(e.title); append(' ')
                append(e.rawExtinf); append(' ')
                append(e.source); append(' ')
                append(e.sourceGroup)
            }
            if (BLOCK_PATTERNS.any { it.containsMatchIn(haystack) }) continue
            if (customFilters.any { it.containsMatchIn(haystack) }) continue

            seen.add(url)
            out.add(e)
        }
        return out
    }

    /** Parseia filters.txt (uma regex case-insensitive por linha, ignora # e vazias). */
    fun parseFilters(text: String): List<Regex> =
        text.lineSequence()
            .map { it.trim() }
            .filter { it.isNotEmpty() && !it.startsWith("#") }
            .mapNotNull { runCatching { Regex(it, RegexOption.IGNORE_CASE) }.getOrNull() }
            .toList()
}
