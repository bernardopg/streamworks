package com.streamworks.android.catalog

import java.io.BufferedReader

/**
 * Porte do parser M3U de `iptv_pipeline.py`.
 *
 * - [parseExtinf] espelha `parse_extinf` (aspas escapadas + vírgula fora de atributos).
 * - [parseM3u] espelha `_parse_m3u_file` (pareia #EXTINF com a URL seguinte, BOM, directives).
 * - [normalize] espelha `normalize_playlist` (schemes permitidos, BLOCK_PATTERNS, dedup por URL).
 */
object M3uParser {

    // ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="((?:\\.|[^"\\])*)"')
    private val ATTR_RE = Regex("""([A-Za-z0-9_-]+)="((?:\\.|[^"\\])*)"""")

    // URL_RE = r"^[a-zA-Z][a-zA-Z0-9+.-]*://"
    private val URL_RE = Regex("""^[a-zA-Z][a-zA-Z0-9+.\-]*://""")

    // O player embarcado só suporta fontes HTTP(S). Aceitar outros esquemas no
    // catálogo faria o usuário selecionar canais que inevitavelmente falham.
    private val ALLOWED_SCHEMES = listOf(
        "http://", "https://",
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

    // Títulos e nomes de fonte aparecem na tela. Não carregue autenticação nem consulta.
    internal fun publicNameUrl(url: String): String {
        val base = url.substringBefore('?').substringBefore('#')
        val authority = base.substringAfter("://").substringBefore('/')
        return if ('@' in authority) base.replaceFirst(authority, authority.substringAfterLast('@')) else base
    }

    private fun splitExtinfBody(body: String): Pair<String, String> {
        var quoted = false
        var backslashes = 0
        body.forEachIndexed { index, char ->
            if (char == '\\') {
                backslashes += 1
                return@forEachIndexed
            }
            val escaped = backslashes % 2 == 1
            backslashes = 0
            if (char == '"' && !escaped) {
                quoted = !quoted
            } else if (char == ',' && !quoted) {
                return body.substring(0, index) to body.substring(index + 1)
            }
        }
        return body to ""
    }

    /** Parseia uma linha #EXTINF → (attrs, title). */
    fun parseExtinf(line: String): Pair<Map<String, String>, String> {
        val body = if (line.startsWith("#EXTINF:")) line.substring(8) else line
        val (metadata, rawTitle) = splitExtinfBody(body)
        val attrs = LinkedHashMap<String, String>()
        for (m in ATTR_RE.findAll(metadata)) {
            attrs[m.groupValues[1]] = m.groupValues[2]
                .replace(Regex("""\\(["\\])"""), "$1")
        }
        return attrs to rawTitle.trim()
    }

    /**
     * Itera as linhas do conteúdo M3U, pareando #EXTINF com a URL seguinte.
     * `source`/`sourceGroup` vêm da SourceSpec de origem.
     */
    fun parseM3u(content: String, source: SourceSpec): List<Entry> =
        parseM3uLines(content.lineSequence(), source)

    /** Streaming variant used for network sources to avoid retaining full M3U bodies in RAM. */
    fun parseM3u(reader: BufferedReader, source: SourceSpec): List<Entry> =
        parseM3uLines(reader.lineSequence(), source)

    private fun parseM3uLines(lines: Sequence<String>, source: SourceSpec): List<Entry> {
        val entries = ArrayList<Entry>()
        var pendingExtinf = ""
        val pendingHeaders = linkedMapOf<String, String>()

        for (rawLine in lines) {
            val line = rawLine.removePrefix("\uFEFF").trimEnd('\r', '\n').trim()
            if (line.isEmpty() || line == "#EXTM3U") continue

            when {
                line.startsWith("#EXTINF:") -> { pendingExtinf = line; pendingHeaders.clear() }
                line.startsWith("#EXTVLCOPT:") || line.startsWith("#KODIPROP:") -> {
                    val pair = line.substringAfter(':')
                    val key = pair.substringBefore('=')
                    val value = pair.substringAfter('=', "")
                    if (key.endsWith("stream_headers") || key.endsWith("manifest_headers")) {
                        pendingHeaders.putAll(com.streamworks.android.player.StreamHeaders.parse(value))
                    } else pendingHeaders.putAll(com.streamworks.android.player.StreamHeaders.sanitize(mapOf(key to value)))
                }
                line.startsWith("#") -> Unit
                URL_RE.containsMatchIn(line) -> {
                    val (url, inlineHeaders) = com.streamworks.android.player.StreamHeaders.splitUrl(line)
                    val (attrs, extinfTitle) = parseExtinf(pendingExtinf)
                    val title = extinfTitle.ifBlank {
                        val publicUrl = publicNameUrl(url)
                        val path = publicUrl.substringAfter("://").substringAfter('/', "")
                        path.substringAfterLast('/').ifBlank { publicUrl }
                    }
                    entries.add(
                        Entry(
                            source = attrs["iptv-source"].orEmpty().ifEmpty { source.name },
                            sourceGroup = attrs["iptv-group"].orEmpty()
                                .ifEmpty { attrs["group-title"].orEmpty() }.ifEmpty { source.group },
                            url = url,
                            title = title,
                            attrs = attrs,
                            rawExtinf = pendingExtinf,
                            headers = pendingHeaders + inlineHeaders,
                        ),
                    )
                    pendingExtinf = ""
                    pendingHeaders.clear()
                }
                else -> { pendingExtinf = ""; pendingHeaders.clear() }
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
                append(url); append('\n')
                append(e.title); append('\n')
                append(e.rawExtinf); append('\n')
                append(e.source); append('\n')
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
            .map { pattern ->
                try {
                    Regex(pattern, RegexOption.IGNORE_CASE)
                } catch (_: java.util.regex.PatternSyntaxException) {
                    // Como load_filters: uma regra malformada ainda bloqueia o texto literal.
                    Regex(Regex.escape(pattern), RegexOption.IGNORE_CASE)
                }
            }
            .toList()
}
