package com.streamworks.android.addons

import com.streamworks.android.player.StreamHeaders
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.longOrNull

/**
 * ADD-01: contrato de addon (protocolo do Stremio) no aparelho.
 *
 * Mesmas regras de `src/addon_contract.py`, conferidas pelos mesmos vetores
 * (`tests/fixtures/addons/`): o servidor e o modo standalone aceitam e recusam
 * exatamente os mesmos manifestos e streams. Campo desconhecido é ignorado;
 * item inválido é descartado sem derrubar a resposta; texto de addon é dado,
 * sem caractere de controle e com limite.
 */
class AddonContractException(message: String) : IllegalArgumentException(message)

data class AddonResource(val name: String, val types: List<String>, val idPrefixes: List<String>?)

data class AddonCatalog(
    val type: String,
    val id: String,
    val name: String,
    val extra: List<String>,
    val required: List<String>,
    val genres: List<String>,
)

data class AddonManifest(
    val id: String,
    val version: String,
    val name: String,
    val description: String,
    val logo: String,
    val types: List<String>,
    val resources: List<AddonResource>,
    val catalogs: List<AddonCatalog>,
    val idPrefixes: List<String>?,
    val adult: Boolean,
    val p2p: Boolean,
    val configurable: Boolean,
    val configurationRequired: Boolean,
)

data class AddonSubtitle(val id: String, val url: String, val lang: String)

data class AddonStream(
    val kind: String,
    val name: String,
    val title: String,
    val headers: Map<String, String>,
    val notWebReady: Boolean,
    val bingeGroup: String,
    val filename: String,
    val size: Long?,
    val subtitles: List<AddonSubtitle>,
    /** Só em `url`, `externalUrl`, `infoHash` e `ytId`, conforme o tipo. */
    val url: String = "",
    val infoHash: String = "",
    val fileIdx: Long? = null,
    val ytId: String = "",
)

object AddonContract {
    const val MANIFEST_MAX_BYTES = 256 * 1024
    const val MAX_URL_LENGTH = 4096
    const val MAX_CATALOGS = 100
    const val MAX_SUBTITLES = 200
    val RESOURCES = listOf("catalog", "meta", "stream", "subtitles")
    val TYPES = listOf("movie", "series", "channel", "tv")
    val CATALOG_EXTRAS = listOf("search", "genre", "skip")

    private val idRe = Regex("^[A-Za-z0-9._-]{3,128}$")
    private val semverRe = Regex("^\\d+\\.\\d+\\.\\d+(?:[-+][0-9A-Za-z.+-]{1,64})?$")
    private val infoHashRe = Regex("^(?:[0-9a-fA-F]{40}|[A-Za-z2-7]{32})$")
    private val youtubeIdRe = Regex("^[A-Za-z0-9_-]{11}$")
    private val langRe = Regex("^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")
    private val controlRe = Regex("[\\x00-\\x1f\\x7f]+")
    private val whitespaceRe = Regex("[\\p{javaWhitespace}\\u00A0\\u2007\\u202F\\u0085]+")
    private val json = Json { ignoreUnknownKeys = true }

    /** Texto puro: sem controle, espaços colapsados e cortado em [limit]. */
    fun cleanText(value: JsonElement?, limit: Int): String {
        val raw = value.string() ?: return ""
        // `str.split()` do Python: qualquer espaço Unicode separa palavras.
        val words = controlRe.replace(raw, " ").split(whitespaceRe).filter { it.isNotEmpty() }
        return words.joinToString(" ").take(limit)
    }

    fun parseManifest(raw: String): AddonManifest {
        val data = loadObject(raw, MANIFEST_MAX_BYTES)
        val id = data["id"].string()
        if (id == null || !idRe.matches(id)) {
            throw AddonContractException("manifesto com id inválido (3 a 128 letras, números, ponto, hífen ou _)")
        }
        val version = data["version"].string()
        if (version == null || !semverRe.matches(version)) {
            throw AddonContractException("manifesto com versão inválida (esperado 1.2.3)")
        }
        val types = knownTypes(data["types"])
        val resources = parseResources(data["resources"], types).toMutableList()
        val catalogs = parseCatalogs(data["catalogs"])
        if (resources.isEmpty() && catalogs.isEmpty()) {
            throw AddonContractException("manifesto sem recurso que o StreamWorks use")
        }
        if (catalogs.isNotEmpty() && resources.none { it.name == "catalog" }) {
            resources.add(0, AddonResource("catalog", types, null))
        }
        val prefixes = data["idPrefixes"]
        val hints = data["behaviorHints"] as? JsonObject ?: JsonObject(emptyMap())
        return AddonManifest(
            id = id,
            version = version,
            name = cleanText(data["name"], 80).ifEmpty { id },
            description = cleanText(data["description"], 500),
            logo = httpsUrl(data["logo"]),
            types = types,
            resources = resources,
            catalogs = catalogs,
            idPrefixes = if (prefixes is JsonArray) stringList(prefixes, 32, 64) else null,
            adult = hints["adult"].isTrue(),
            p2p = hints["p2p"].isTrue(),
            configurable = hints["configurable"].isTrue(),
            configurationRequired = hints["configurationRequired"].isTrue(),
        )
    }

    /** `url`, `infoHash`, `externalUrl`, `ytId` ou vazio (inválido). */
    fun classifyStream(item: JsonElement?): String {
        if (item !is JsonObject) return ""
        if (httpUrl(item["url"]).isNotEmpty()) return "url"
        if (item["infoHash"].string()?.let(infoHashRe::matches) == true) return "infoHash"
        if (httpUrl(item["externalUrl"]).isNotEmpty()) return "externalUrl"
        if (item["ytId"].string()?.let(youtubeIdRe::matches) == true) return "ytId"
        return ""
    }

    fun parseStream(item: JsonElement?): AddonStream? {
        val kind = classifyStream(item)
        if (kind.isEmpty() || item !is JsonObject) return null
        val hints = item["behaviorHints"] as? JsonObject ?: JsonObject(emptyMap())
        val request = (hints["proxyHeaders"] as? JsonObject)?.get("request") as? JsonObject
        val headers = request?.mapNotNull { (name, value) -> value.string()?.let { name to it } }?.toMap().orEmpty()
        val title = item["title"].takeIf { it.truthy() } ?: item["description"]
        return AddonStream(
            kind = kind,
            name = cleanText(item["name"], 120),
            title = cleanText(title, 500),
            headers = StreamHeaders.sanitize(headers),
            notWebReady = hints["notWebReady"].isTrue(),
            bingeGroup = cleanText(hints["bingeGroup"], 120),
            filename = cleanText(hints["filename"], 255),
            size = smallInt(hints["videoSize"], 1L shl 50),
            subtitles = subtitleList(item["subtitles"]),
            url = if (kind == "url") httpUrl(item["url"]) else if (kind == "externalUrl") httpUrl(item["externalUrl"]) else "",
            infoHash = if (kind == "infoHash") item["infoHash"].string().orEmpty().lowercase() else "",
            fileIdx = if (kind == "infoHash") smallInt(item["fileIdx"], 100_000) else null,
            ytId = if (kind == "ytId") item["ytId"].string().orEmpty() else "",
        )
    }

    fun parseStreams(raw: String): List<AddonStream> {
        val streams = loadObject(raw, 2 * 1024 * 1024)["streams"] as? JsonArray ?: return emptyList()
        return streams.asSequence().mapNotNull(::parseStream).take(200).toList()
    }

    private fun loadObject(raw: String, limit: Int): JsonObject {
        if (raw.toByteArray(Charsets.UTF_8).size > limit) {
            throw AddonContractException("resposta do addon maior que o limite")
        }
        val loaded = try {
            json.parseToJsonElement(raw)
        } catch (_: Exception) {
            throw AddonContractException("resposta do addon não é JSON válido")
        }
        return loaded as? JsonObject ?: throw AddonContractException("resposta do addon não é um objeto JSON")
    }

    private fun stringList(value: JsonElement?, limit: Int, itemLimit: Int): List<String> {
        if (value !is JsonArray) return emptyList()
        val found = mutableListOf<String>()
        for (item in value) {
            val text = cleanText(item, itemLimit)
            if (text.isNotEmpty() && text !in found) found += text
            if (found.size >= limit) break
        }
        return found
    }

    private fun knownTypes(value: JsonElement?): List<String> = stringList(value, 16, 32).filter { it in TYPES }

    private fun parseResources(value: JsonElement?, manifestTypes: List<String>): List<AddonResource> {
        if (value !is JsonArray) throw AddonContractException("manifesto sem a lista de recursos")
        val parsed = linkedMapOf<String, AddonResource>()
        for (item in value) {
            val resource = when {
                item is JsonPrimitive && item.isString -> AddonResource(item.content, manifestTypes, null)
                item is JsonObject -> {
                    val prefixes = item["idPrefixes"]
                    AddonResource(
                        item["name"].string().orEmpty(),
                        knownTypes(item["types"]).ifEmpty { manifestTypes },
                        if (prefixes is JsonArray) stringList(prefixes, 32, 64) else null,
                    )
                }
                else -> continue
            }
            if (resource.name in RESOURCES && resource.name !in parsed) parsed[resource.name] = resource
        }
        return parsed.values.toList()
    }

    private fun parseCatalogs(value: JsonElement?): List<AddonCatalog> {
        if (value !is JsonArray) return emptyList()
        val catalogs = mutableListOf<AddonCatalog>()
        val seen = mutableSetOf<Pair<String, String>>()
        for (item in value) {
            if (item !is JsonObject) continue
            val type = item["type"].string()?.takeIf { it in TYPES } ?: continue
            val id = validContentId(item["id"])
            if (id.isEmpty() || (type to id) in seen) continue
            val supported = mutableListOf<String>()
            val required = mutableListOf<String>()
            var genres = emptyList<String>()
            for (extra in item["extra"] as? JsonArray ?: JsonArray(emptyList())) {
                if (extra !is JsonObject) continue
                val name = extra["name"].string() ?: continue
                if (extra["isRequired"].isTrue() && name !in required) required += name
                if (name in CATALOG_EXTRAS && name !in supported) supported += name
                if (name == "genre") genres = stringList(extra["options"], 100, 60)
            }
            // Forma antiga do protocolo: listas soltas de nomes.
            for (name in stringList(item["extraSupported"], 16, 32)) {
                if (name in CATALOG_EXTRAS && name !in supported) supported += name
            }
            for (name in stringList(item["extraRequired"], 16, 32)) {
                if (name !in required) required += name
            }
            // Exige um parâmetro que o app não sabe preencher.
            if (required.any { it !in CATALOG_EXTRAS }) continue
            seen += type to id
            catalogs += AddonCatalog(type, id, cleanText(item["name"], 80).ifEmpty { id }, supported, required, genres)
            if (catalogs.size >= MAX_CATALOGS) break
        }
        return catalogs
    }

    private fun subtitleList(value: JsonElement?): List<AddonSubtitle> {
        val found = mutableListOf<AddonSubtitle>()
        for (item in value as? JsonArray ?: return found) {
            if (item !is JsonObject) continue
            val url = httpUrl(item["url"])
            val lang = item["lang"].string()?.trim()
            if (url.isEmpty() || lang == null || !langRe.matches(lang) || found.any { it.url == url }) continue
            found += AddonSubtitle(cleanText(item["id"].scalar(), 128).ifEmpty { url }, url, lang.lowercase())
            if (found.size >= MAX_SUBTITLES) break
        }
        return found
    }

    private fun validContentId(value: JsonElement?): String {
        val candidate = value.string()?.trim() ?: return ""
        val bad = candidate.isEmpty() || candidate.length > 256 || controlRe.containsMatchIn(candidate) ||
            '/' in candidate || candidate == "." || candidate == ".."
        return if (bad) "" else candidate
    }

    /** URL de imagem: só `https` com host; o resto vira vazio. */
    private fun httpsUrl(value: JsonElement?): String {
        val raw = value.string() ?: return ""
        if (raw.length > MAX_URL_LENGTH) return ""
        val candidate = raw.trim()
        if (controlRe.containsMatchIn(candidate)) return ""
        return if (schemeAndHost(candidate)?.first == "https") candidate else ""
    }

    private fun httpUrl(value: JsonElement?): String {
        val raw = value.string() ?: return ""
        if (raw.length > MAX_URL_LENGTH) return ""
        val candidate = raw.trim()
        if (controlRe.containsMatchIn(candidate) || ' ' in candidate) return ""
        return if (schemeAndHost(candidate)?.first in setOf("http", "https")) candidate else ""
    }

    /** Esquema (minúsculo) e host, como o `urlsplit` do Python os lê. */
    private fun schemeAndHost(url: String): Pair<String, String>? {
        val match = Regex("^([A-Za-z][A-Za-z0-9+.-]*):(.*)$").find(url) ?: return null
        val scheme = match.groupValues[1].lowercase()
        val rest = match.groupValues[2]
        if (!rest.startsWith("//")) return null
        val authority = rest.substring(2).takeWhile { it != '/' && it != '?' && it != '#' }
        val hostPort = authority.substringAfterLast('@')
        val host = if (hostPort.startsWith("[")) {
            if (!hostPort.contains(']')) return null
            hostPort.substring(1, hostPort.indexOf(']'))
        } else {
            hostPort.substringBefore(':')
        }
        return if (host.isEmpty()) null else scheme to host
    }

    private fun smallInt(value: JsonElement?, maximum: Long): Long? {
        val primitive = value as? JsonPrimitive ?: return null
        if (primitive.isString || primitive.booleanOrNull != null) return null
        val number = primitive.longOrNull ?: return null
        return number.takeIf { it in 0..maximum }
    }

    private fun JsonElement?.string(): String? =
        (this as? JsonPrimitive)?.takeIf { it.isString }?.content

    private fun JsonElement?.scalar(): JsonElement? = when {
        this is JsonPrimitive && this !is JsonNull && !isString && booleanOrNull == null -> JsonPrimitive(content)
        else -> this
    }

    private fun JsonElement?.isTrue(): Boolean =
        this is JsonPrimitive && !isString && booleanOrNull == true

    /** Valor "verdadeiro" no sentido do Python (`x or y`). */
    private fun JsonElement?.truthy(): Boolean = when (this) {
        null, JsonNull -> false
        is JsonArray -> isNotEmpty()
        is JsonObject -> isNotEmpty()
        is JsonPrimitive -> when {
            isString -> content.isNotEmpty()
            booleanOrNull != null -> booleanOrNull == true
            else -> content.toDoubleOrNull()?.let { it != 0.0 } ?: true
        }
    }
}
