package com.streamworks.android.addons

import com.streamworks.android.player.StreamHeaders
import java.io.BufferedReader
import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.text.Normalizer
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * ADD-09 no aparelho: lista M3U ou conta Xtream do usuário, sem servidor.
 *
 * Mesma leitura do servidor (`src/addon_lists.py`): canal, filme ou episódio
 * pelo endereço e pelo nome; episódios agrupados pela série. A lista é lida
 * linha a linha e gravada em três arquivos (canais, filmes, episódios) na
 * área privada do app; a memória não cresce com o tamanho da lista, o que
 * importa na caixa de 1 GB. Consultar é ler o arquivo do tipo pedido.
 *
 * Os arquivos levam as URLs dos streams (numa conta Xtream, com usuário e
 * senha), como o banco do servidor: ficam só no armazenamento privado do app.
 */
@Serializable
data class ListInfo(
    val live: Int = 0,
    val movies: Int = 0,
    val series: Int = 0,
    val refreshedAt: Long = 0,
    /** Grupos por tipo, do maior para o menor (adultos fora). */
    val groups: Map<String, List<String>> = emptyMap(),
)

data class ListItem(
    val id: String,
    val kind: String,
    val name: String,
    val group: String,
    val logo: String,
    val url: String,
    val headers: Map<String, String>,
    val seriesId: String = "",
    val series: String = "",
    val season: Int? = null,
    val episode: Int? = null,
) {
    internal val folded: String get() = foldText(name)
}

class LocalListStore(private val root: File, private val clock: () -> Long = System::currentTimeMillis) {
    private val json = Json { ignoreUnknownKeys = true }

    private fun dir(key: String): File {
        require(KEY_RE.matches(key)) { "chave de lista inválida" }
        return File(root, key)
    }

    fun info(key: String): ListInfo? = runCatching {
        json.decodeFromString<ListInfo>(File(dir(key), INFO).readText())
    }.getOrNull()

    /**
     * Lê a lista de [input] e troca o conteúdo de uma vez no fim: falha no
     * meio (ou lista sem nada reconhecível) mantém o conteúdo anterior.
     */
    fun store(key: String, input: InputStream): ListInfo {
        val target = dir(key)
        val staging = File(root, "$key.tmp").apply { deleteRecursively(); mkdirs() }
        val counts = mutableMapOf("tv" to 0, "movie" to 0)
        val series = HashSet<String>()
        val groups = mapOf("tv" to HashMap<String, Int>(), "movie" to HashMap(), "episode" to HashMap())
        var total = 0
        val writers = KINDS.associateWith { File(staging, "$it.tsv").bufferedWriter() }
        try {
            input.bufferedReader(Charsets.UTF_8).limitedLines().let { lines ->
                for (item in parseM3u(lines)) {
                    if (total >= MAX_ITEMS) break
                    total++
                    if (item.kind == "episode") series += item.seriesId else counts.merge(item.kind, 1, Int::plus)
                    if (item.group.isNotEmpty()) groups.getValue(item.kind).merge(item.group, 1, Int::plus)
                    writers.getValue(item.kind).apply { write(encode(item)); write("\n") }
                }
            }
        } finally {
            writers.values.forEach { it.close() }
        }
        if (total == 0) {
            staging.deleteRecursively()
            throw AddonContractException("a lista não tem canais reconhecidos")
        }
        val info = ListInfo(
            live = counts.getValue("tv"),
            movies = counts.getValue("movie"),
            series = series.size,
            refreshedAt = clock(),
            groups = groups.mapValues { (_, found) ->
                found.entries.sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
                    .map { it.key }.filterNot(::looksAdult).take(MAX_GENRES)
            },
        )
        File(staging, INFO).writeText(json.encodeToString(info))
        target.deleteRecursively()
        if (!staging.renameTo(target)) throw AddonContractException("não foi possível gravar a lista")
        return info
    }

    fun forget(key: String) {
        dir(key).deleteRecursively()
    }

    private fun items(key: String, kind: String): Sequence<ListItem> = sequence {
        val file = File(dir(key), "$kind.tsv")
        if (!file.exists()) return@sequence
        file.bufferedReader().use { reader -> reader.lineSequence().mapNotNull(::decode).forEach { yield(it) } }
    }

    /**
     * Uma página da fileira: canais e filmes como estão; episódios viram uma
     * entrada por série. Grupo adulto não aparece sem que o pedido o nomeie.
     */
    fun page(key: String, kind: String, genre: String = "", search: String = "", skip: Int = 0, size: Int = PAGE_SIZE): List<ListItem> {
        val wanted = foldText(search)
        if (genre.isNotEmpty() && looksAdult(genre)) return emptyList()
        val matches = items(key, kind).filter { item ->
            (if (genre.isNotEmpty()) item.group == genre else !looksAdult(item.group)) &&
                (wanted.isEmpty() || wanted in item.folded)
        }
        val rows = if (kind == "episode") {
            val seen = HashSet<String>()
            matches.filter { seen.add(it.seriesId) }
        } else matches
        return rows.drop(skip.coerceAtLeast(0)).take(size).toList()
    }

    fun item(key: String, kind: String, id: String): ListItem? = items(key, kind).firstOrNull { it.id == id }

    /** Episódios de uma série, um por número (cópias viram fontes do mesmo). */
    fun episodes(key: String, seriesId: String): List<ListItem> =
        items(key, "episode").filter { it.seriesId == seriesId }.take(MAX_EPISODES).toList()
            .sortedWith(compareBy({ it.season ?: 0 }, { it.episode ?: 0 }))

    /** Todas as cópias do mesmo episódio (fontes alternativas). */
    fun copies(key: String, episodeId: String): List<ListItem> {
        val picked = item(key, "episode", episodeId) ?: return emptyList()
        return items(key, "episode").filter {
            it.seriesId == picked.seriesId && it.season == picked.season && it.episode == picked.episode
        }.toList()
    }

    companion object {
        const val MAX_ITEMS = 300_000
        const val MAX_GENRES = 60
        const val MAX_EPISODES = 2000
        const val PAGE_SIZE = 100
        const val MAX_LINE = 64 * 1024
        private const val INFO = "info.json"
        private val KINDS = listOf("tv", "movie", "episode")
        private val KEY_RE = Regex("^[a-f0-9]{10}$")
        private val ATTR_RE = Regex("([A-Za-z][\\w-]*)=\"([^\"]*)\"")
        private val EPISODE_RE = Regex("^(.+?)[\\s._-]+S(\\d{1,2})[\\s._-]*E(\\d{1,3})\\b", RegexOption.IGNORE_CASE)
        private val VIDEO_SUFFIXES = listOf(".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm")
        private val ADULT = Regex(
            "\\bxxx\\b|\\bporn|\\bhentai\\b|onlyfans|brazzers|bangbros|naughty ?america|reality ?kings|\\bblacked\\b" +
                "|\\btushy\\b|xvideos|xhamster|\\berotic|\\ber[oó]tic|sexo expl[ií]cito|\\bnsfw\\b|\\b18\\+",
            RegexOption.IGNORE_CASE,
        )

        fun looksAdult(text: String) = ADULT.containsMatchIn(text)

        /** Itens de uma lista M3U, um por vez (mesmas regras do servidor). */
        fun parseM3u(lines: Sequence<String>): Sequence<ListItem> = sequence {
            var pending: Pair<Map<String, String>, String>? = null
            val extra = mutableListOf<String>()
            for (raw in lines) {
                val line = raw.trim()
                if (line.isEmpty() || line.startsWith("#EXTM3U")) continue
                if (line.startsWith("#EXTINF")) {
                    pending = extinf(line)
                    extra.clear()
                    continue
                }
                if (line.startsWith("#")) {
                    if (pending != null && extra.size < 8) extra += line
                    continue
                }
                val current = pending
                pending = null
                if (current == null || !(line.startsWith("http://") || line.startsWith("https://")) || line.length > 2000) continue
                val (url, annotated) = StreamHeaders.splitUrl(line)
                val (attrs, title) = current
                val name = AddonContract.cleanText(kotlinx.serialization.json.JsonPrimitive(title), 200)
                    .ifEmpty { AddonContract.cleanText(kotlinx.serialization.json.JsonPrimitive(attrs["tvg-name"].orEmpty()), 200) }
                if (name.isEmpty()) continue
                val path = url.substringBefore('?').substringBefore('#').lowercase()
                val episode = if ("/series/" in path || "/movie/" in path || VIDEO_SUFFIXES.any(path::endsWith)) EPISODE_RE.find(name) else null
                val kind = when {
                    episode != null -> "episode"
                    "/series/" in path || "/movie/" in path || VIDEO_SUFFIXES.any(path::endsWith) -> "movie"
                    else -> "tv"
                }
                val headers = annotated + extra.mapNotNull { option ->
                    option.removePrefix("#EXTVLCOPT:").takeIf { it != option && '=' in it }?.let { it.substringBefore('=') to it.substringAfter('=') }
                }
                val logo = attrs["tvg-logo"].orEmpty()
                val seriesName = episode?.groupValues?.get(1)?.let { AddonContract.cleanText(kotlinx.serialization.json.JsonPrimitive(it), 200) }.orEmpty()
                yield(
                    ListItem(
                        id = digest(url),
                        kind = kind,
                        name = name,
                        group = AddonContract.cleanText(kotlinx.serialization.json.JsonPrimitive(attrs["group-title"].orEmpty()), 80),
                        logo = if (logo.startsWith("https://") && logo.length < 1000) logo else "",
                        url = url,
                        headers = StreamHeaders.sanitize(headers.toMap()),
                        seriesId = if (episode != null) digest(foldText(seriesName)) else "",
                        series = seriesName,
                        season = episode?.groupValues?.get(2)?.toInt(),
                        episode = episode?.groupValues?.get(3)?.toInt(),
                    ),
                )
            }
        }

        private fun extinf(line: String): Pair<Map<String, String>, String> {
            val attrs = mutableMapOf<String, String>()
            var end = 0
            ATTR_RE.findAll(line).forEach { match ->
                attrs[match.groupValues[1].lowercase()] = match.groupValues[2]
                end = match.range.last + 1
            }
            val comma = line.indexOf(',', end)
            return attrs to if (comma >= 0) line.substring(comma + 1) else ""
        }

        fun digest(value: String): String =
            MessageDigest.getInstance("SHA-256").digest(value.toByteArray()).joinToString("") { "%02x".format(it) }.take(16)

        private fun encode(item: ListItem): String = listOf(
            item.id, item.kind, item.name, item.group, item.logo, item.url,
            Json.encodeToString(item.headers), item.seriesId, item.series,
            item.season?.toString().orEmpty(), item.episode?.toString().orEmpty(),
        ).joinToString("\t") { it.replace('\t', ' ').replace('\n', ' ') }

        private fun decode(line: String): ListItem? {
            val parts = line.split('\t')
            if (parts.size != 11) return null
            return ListItem(
                id = parts[0], kind = parts[1], name = parts[2], group = parts[3], logo = parts[4], url = parts[5],
                headers = runCatching { Json.decodeFromString<Map<String, String>>(parts[6]) }.getOrDefault(emptyMap()),
                seriesId = parts[7], series = parts[8], season = parts[9].toIntOrNull(), episode = parts[10].toIntOrNull(),
            )
        }
    }
}

/** Texto para busca: sem acento, minúsculo, espaços colapsados. */
internal fun foldText(value: String): String =
    Normalizer.normalize(value, Normalizer.Form.NFKD).replace(Regex("\\p{M}+"), "").lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

/** Linhas com teto de tamanho: arquivo sem quebra de linha não vira uma linha de 256 MB. */
private fun BufferedReader.limitedLines(): Sequence<String> = sequence {
    val buffer = StringBuilder()
    use { reader ->
        while (true) {
            val char = reader.read()
            if (char < 0) break
            if (char == '\n'.code) {
                yield(buffer.toString())
                buffer.setLength(0)
            } else if (buffer.length < LocalListStore.MAX_LINE) buffer.append(char.toChar())
        }
        if (buffer.isNotEmpty()) yield(buffer.toString())
    }
}
