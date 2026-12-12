package com.streamworks.android.addons

import com.streamworks.android.player.StreamHeaders
import java.io.BufferedInputStream
import java.io.FilterInputStream
import java.io.InputStream
import java.util.zip.GZIPInputStream
import javax.xml.parsers.SAXParserFactory
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.DecodeSequenceMode
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.decodeToSequence
import org.xml.sax.Attributes
import org.xml.sax.helpers.DefaultHandler

/**
 * ADD-22: os formatos de lista que o servidor lê (`src/addon_list_formats.py`
 * e `src/addon_saimo.py`), no aparelho sem servidor.
 *
 * O formato sai do começo do arquivo, nunca da extensão: gzip, XSPF, PLS,
 * JSON de canais e o `canais.txt` do Saimo. Cada leitor devolve [ListItem],
 * um por vez; nada monta a lista inteira na memória (caixa de 1 GB).
 */
object ListFormats {
    const val M3U = ""
    const val GZIP = "gzip"
    const val XSPF = "xspf"
    const val PLS = "pls"
    const val JSON = "json"
    const val SAIMO = "saimo"
    val LABELS = mapOf(XSPF to "XSPF", PLS to "PLS", JSON to "JSON", SAIMO to "do Saimo")
    private const val SNIFF = 4096
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    fun sniff(head: ByteArray): String {
        if (head.size >= 2 && head[0] == 0x1f.toByte() && head[1] == 0x8b.toByte()) return GZIP
        val text = String(head, Charsets.UTF_8).trimStart('\uFEFF', ' ', '\t', '\r', '\n')
        val lower = text.take(400).lowercase()
        if (lower.startsWith("[playlist]")) return PLS
        if ((lower.startsWith("<?xml") || lower.startsWith("<playlist")) && "<playlist" in lower) return XSPF
        if (lower.startsWith("[") && lower.drop(1).trimStart().let { it.startsWith("{") || it.startsWith("]") }) return JSON
        val first = text.lineSequence().map { it.trim() }.firstOrNull { it.isNotEmpty() && !it.startsWith("#") }
        return if (first != null && first.lowercase().startsWith("canal:")) SAIMO else M3U
    }

    /** O começo de [input] sem consumi-lo. */
    fun peek(input: BufferedInputStream): ByteArray {
        input.mark(SNIFF)
        val head = ByteArray(SNIFF)
        var read = 0
        while (read < SNIFF) {
            val more = input.read(head, read, SNIFF - read)
            if (more < 0) break
            read += more
        }
        input.reset()
        return head.copyOf(read)
    }

    /** Gzip aberto em streaming; conteúdo aberto acima de [limit] é recusado (bomba). */
    fun gunzip(input: InputStream, limit: Long): InputStream {
        val opened = try { GZIPInputStream(input) } catch (_: java.io.IOException) {
            throw AddonContractException("a lista compactada está corrompida")
        }
        return object : FilterInputStream(opened) {
            private var total = 0L
            private fun count(read: Int): Int {
                if (read > 0) {
                    total += read
                    if (total > limit) throw AddonContractException("a lista compactada passa do limite de tamanho ao abrir")
                }
                return read
            }
            override fun read(): Int = wrap { super.read() }.also { if (it >= 0) count(1) }
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int = count(wrap { super.read(buffer, offset, length) })
            private inline fun wrap(block: () -> Int): Int = try { block() } catch (error: AddonContractException) { throw error }
            catch (_: java.io.IOException) { throw AddonContractException("a lista compactada está corrompida") }
        }
    }

    private fun entry(
        name: String, url: String, group: String = "", logo: String = "", headers: Map<String, String> = emptyMap(),
    ): ListItem? {
        val address = url.trim()
        if (!(address.startsWith("http://") || address.startsWith("https://")) || address.any { it <= ' ' }) return null
        return LocalListStore.buildItem(name = name.trim(), url = address, group = group, logo = logo, headers = headers)
    }

    /** XSPF: `<track>` com `location`, `title` (ou `creator`), `album` e `image`. */
    fun parseXspf(input: InputStream): Sequence<ListItem> {
        // O SAX é empurrado: as faixas são lidas de uma vez. XSPF é lista
        // pequena (o teto de itens corta o resto); DOCTYPE e entidade são
        // recusados antes de o leitor expandir qualquer coisa.
        val items = ArrayList<ListItem>()
        val guarded = object : FilterInputStream(input) {
            private var tail = ""
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                val read = super.read(buffer, offset, length)
                if (read > 0) {
                    val window = (tail + String(buffer, offset, read, Charsets.ISO_8859_1)).uppercase()
                    if ("<!DOCTYPE" in window || "<!ENTITY" in window) {
                        throw AddonContractException("lista XSPF com DOCTYPE ou entidade: recusada")
                    }
                    tail = window.takeLast(16)
                }
                return read
            }
            override fun read(): Int {
                val one = ByteArray(1)
                return if (read(one, 0, 1) < 0) -1 else one[0].toInt() and 0xff
            }
        }
        val handler = object : DefaultHandler() {
            private val fields = HashMap<String, StringBuilder>()
            private var current: StringBuilder? = null
            private var inTrack = false
            override fun startElement(uri: String?, local: String?, qName: String?, attributes: Attributes?) {
                val tag = (qName ?: local).orEmpty().substringAfter(':').lowercase()
                if (tag == "track") { inTrack = true; fields.clear() }
                current = if (inTrack && tag != "track") fields.getOrPut(tag) { StringBuilder() } else null
            }
            override fun characters(chars: CharArray, start: Int, length: Int) {
                current?.takeIf { it.length < 4096 }?.append(chars, start, length)
            }
            override fun endElement(uri: String?, local: String?, qName: String?) {
                current = null
                if ((qName ?: local).orEmpty().substringAfter(':').lowercase() != "track") return
                inTrack = false
                fun field(name: String) = fields[name]?.toString().orEmpty()
                if (items.size < LocalListStore.MAX_ITEMS) {
                    entry(field("title").ifBlank { field("creator") }, field("location"), field("album"), field("image"))?.let(items::add)
                }
            }
        }
        try {
            SAXParserFactory.newInstance().newSAXParser().parse(guarded, handler)
        } catch (error: AddonContractException) { throw error } catch (_: Exception) {
            throw AddonContractException("lista XSPF com XML inválido")
        }
        return items.asSequence()
    }

    private val PLS_RE = Regex("^(file|title)(\\d{1,6})\\s*=\\s*(.*)$", RegexOption.IGNORE_CASE)

    /** PLS: `FileN`/`TitleN`; o título pode vir antes ou depois do arquivo. */
    fun parsePls(lines: Sequence<String>): Sequence<ListItem> {
        val files = sortedMapOf<Int, String>()
        val titles = HashMap<Int, String>()
        for (raw in lines) {
            val match = PLS_RE.find(raw.trim().trimStart('\uFEFF')) ?: continue
            val number = match.groupValues[2].toInt()
            val bucket: MutableMap<Int, String> = if (match.groupValues[1].lowercase() == "file") files else titles
            if (number in bucket || bucket.size < 100_000) bucket[number] = match.groupValues[3].trim()
        }
        return files.asSequence().mapNotNull { (number, url) -> entry(titles[number].orEmpty().ifBlank { "Entrada $number" }, url) }
    }

    private val NAME_KEYS = listOf("name", "title", "channel", "tvg_name")
    private val URL_KEYS = listOf("url", "stream", "stream_url", "link")
    private val LOGO_KEYS = listOf("logo", "icon", "tvg_logo", "image")
    private val GROUP_KEYS = listOf("group", "category", "group_title", "genre")
    private val HEADER_KEYS = mapOf(
        "referrer" to "Referer", "referer" to "Referer", "http_referrer" to "Referer",
        "user_agent" to "User-Agent", "http_user_agent" to "User-Agent",
    )

    /** JSON: lista de objetos com nome e URL, decodificada objeto a objeto. */
    @OptIn(ExperimentalSerializationApi::class)
    fun parseJson(input: InputStream): Sequence<ListItem> = sequence {
        val rows = try {
            json.decodeToSequence<JsonElement>(input, DecodeSequenceMode.ARRAY_WRAPPED).iterator()
        } catch (_: Exception) {
            throw AddonContractException("lista JSON precisa ser uma lista de objetos")
        }
        while (true) {
            val row = try {
                if (!rows.hasNext()) break
                rows.next()
            } catch (_: Exception) {
                throw AddonContractException("lista JSON inválida")
            }
            val fields = (row as? JsonObject)?.mapKeys { it.key.lowercase().replace('-', '_') } ?: continue
            fun first(keys: List<String>): String = keys.firstNotNullOfOrNull { key ->
                (fields[key] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotBlank() }
            }.orEmpty()
            val headers = HEADER_KEYS.mapNotNull { (key, header) ->
                (fields[key] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotBlank() }?.let { header to it }
            }.toMap()
            entry(first(NAME_KEYS), first(URL_KEYS), first(GROUP_KEYS), first(LOGO_KEYS), StreamHeaders.sanitize(headers))?.let { yield(it) }
        }
    }

    private val QUALITY = mapOf("4k" to "4K", "uhd" to "4K", "fhd" to "Full HD", "hd" to "HD", "sd" to "SD")
    const val MAX_SOURCES = 8
    const val RADIO_GROUP = "Rádios"

    private fun playable(url: String): String {
        val candidate = url.trim()
        if (!(candidate.startsWith("http://") || candidate.startsWith("https://"))) return ""
        if (candidate.length > 2000 || candidate.any { it <= ' ' }) return ""
        val host = candidate.substringAfter("://").substringBefore('/').substringBefore('?').substringAfterLast('@').substringBefore(':').lowercase()
        // `desativado.invalid` é como o Saimo desliga uma base sem renumerar.
        return if (host.isEmpty() || host == "invalid" || host.endsWith(".invalid")) "" else candidate
    }

    /** `canais.txt` do Saimo: um item por canal, com as outras fontes em [ListItem.alts]. */
    fun parseSaimoChannels(lines: Sequence<String>): Sequence<ListItem> = sequence {
        var name = ""
        var group = ""
        var logo = ""
        val sources = ArrayList<ListSource>()
        var url: String? = null
        var dropped = false
        var quality = ""
        var label = ""
        var headers = HashMap<String, String>()
        var keys: Map<String, String> = emptyMap()

        fun closeSource() {
            val address = url
            if (address != null && address.isNotEmpty() && !dropped && sources.none { it.url == address }) {
                sources += ListSource(address, AddonContract.cleanText(JsonPrimitive(label.ifEmpty { quality }), 60), StreamHeaders.sanitize(headers), keys)
            }
            url = null; dropped = false; quality = ""; label = ""; headers = HashMap(); keys = emptyMap()
        }
        fun closeChannel(): ListItem? {
            closeSource()
            val first = sources.firstOrNull()
            val item = if (first == null || name.isEmpty()) null else LocalListStore.buildItem(
                name = name, url = first.url, group = group, logo = logo, headers = first.headers, forceKind = "tv",
            )?.copy(label = first.label, clearKeys = first.clearKeys, alts = sources.drop(1).take(MAX_SOURCES - 1))
            sources.clear()
            return item
        }
        for (raw in lines) {
            val line = raw.trim().trimStart('\uFEFF')
            if (line.isEmpty() || line.startsWith("#")) continue
            val cut = line.indexOf(':')
            if (cut < 0) continue
            val key = line.substring(0, cut).trim().lowercase()
            val value = line.substring(cut + 1).trim()
            when {
                key == "canal" -> {
                    closeChannel()?.let { yield(it) }
                    name = AddonContract.cleanText(JsonPrimitive(value), 200); group = ""; logo = ""
                }
                key == "categoria" -> group = value
                key == "logo" -> logo = value
                key == "fonte" -> { closeSource(); url = playable(value); dropped = url.isNullOrEmpty() }
                url == null -> Unit
                key == "qualidade" -> quality = QUALITY[value.lowercase()] ?: value
                key == "nome" -> label = value
                key == "referer" -> headers["Referer"] = value
                key == "agente" -> headers["User-Agent"] = value
                key == "chave" -> {
                    // DASH com ClearKey: chave malformada tira a fonte.
                    keys = AddonContract.parseClearKey(value)
                    if (keys.isEmpty()) dropped = true
                }
            }
        }
        closeChannel()?.let { yield(it) }
    }

    /** `radios.txt` do Saimo (`nome|endereço|logo`), no grupo "Rádios". */
    fun parseSaimoRadios(lines: Sequence<String>): Sequence<ListItem> = lines.mapNotNull { raw ->
        val line = raw.trim().trimStart('\uFEFF')
        if (line.isEmpty() || line.startsWith("#")) return@mapNotNull null
        val fields = line.split('|').map { it.trim() }
        if (fields.size < 2) return@mapNotNull null
        val url = playable(fields[1])
        if (url.isEmpty()) return@mapNotNull null
        LocalListStore.buildItem(
            name = AddonContract.cleanText(JsonPrimitive(fields[0]), 200), url = url, group = RADIO_GROUP,
            logo = fields.getOrElse(2) { "" }, forceKind = "tv",
        )
    }
}
