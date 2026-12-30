package com.streamworks.android.data

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import kotlinx.serialization.Serializable

/*
 * ADD-05: addons no modo com servidor. O servidor (Control Room) guarda os
 * addons, valida as respostas e agrega os streams; o app só lê pelo gateway,
 * com o mesmo bearer do catálogo. Um título de addon vira um `VodTitle` com id
 * `addon:<tipo>:<id>`, para a grade, a ficha e a lista de episódios do Cinema
 * servirem sem telas novas. Os streams que tocam viram as variantes de um
 * `ChannelGroup`: a troca de fonte e a queda para a próxima quando uma falha
 * já existem no player.
 */

const val ADDON_ID_PREFIX = "addon:"

@Serializable
data class AddonCatalogRow(
    val addon: String, val type: String, val id: String, val addon_name: String = "", val name: String = "",
    val search: Boolean = false, val search_only: Boolean = false,
    /** ADD-23: estante da fileira (`anime`, `dorama`..., ou `movie`, `series`, `live`). */
    val section: String = "",
    @kotlinx.serialization.Transient val query: String = "",
    @kotlinx.serialization.Transient val pending: Boolean = false,
    @kotlinx.serialization.Transient val status: String = "",
    @kotlinx.serialization.Transient val reason: String = "",
)

@Serializable
data class MissingCatalog(val type: String = "", val id: String = "", val section: String = "", val name: String = "")

@Serializable
data class UnansweredAddon(
    val addon: String = "", val addon_name: String = "", val pending: Boolean = false,
    val catalogs: List<MissingCatalog> = emptyList(),
    val status: String = "", val reason: String = "",
) {
    fun rows(query: String = "") = catalogs.filter { addon.isNotBlank() && it.id.isNotBlank() && it.type.isNotBlank() }
        .map { AddonCatalogRow(
            addon, it.type, it.id, addon_name, it.name, section = it.section, query = query,
            pending = pending, status = status, reason = reason,
        ) }
}

/** Seção do Cinema com fileira de addon; `rows` conta as fileiras. */
@Serializable
data class AddonSection(val id: String, val label: String, val rows: Int = 0)
@Serializable
data class AddonCatalogs(
    val ok: Boolean = false, val catalogs: List<AddonCatalogRow> = emptyList(),
    val sections: List<AddonSection> = emptyList(),
    val unanswered: List<UnansweredAddon> = emptyList(),
)
@Serializable
data class AddonItem(
    val id: String, val type: String, val name: String, val poster: String = "", val release_info: String = "",
    val genres: List<String> = emptyList(), val description: String = "", val source: String? = null, val background: String = "",
)
@Serializable
data class AddonPage(
    val ok: Boolean = false, val items: List<AddonItem> = emptyList(), val error: String = "",
    val unanswered: List<UnansweredAddon> = emptyList(),
)
@Serializable
data class AddonSearchRow(val items: List<AddonItem> = emptyList())
@Serializable
data class AddonSearch(
    val ok: Boolean = false, val rows: List<AddonSearchRow> = emptyList(),
    val unanswered: List<UnansweredAddon> = emptyList(),
)
@Serializable
data class AddonVideo(val id: String, val title: String = "", val season: Int? = null, val episode: Int? = null, val thumbnail: String = "")
@Serializable
data class AddonMeta(
    val id: String, val type: String, val name: String, val poster: String = "", val description: String = "",
    val genres: List<String> = emptyList(), val videos: List<AddonVideo> = emptyList(), val background: String = "",
)
@Serializable
data class AddonMetaEnvelope(val ok: Boolean = false, val meta: AddonMeta? = null)
@Serializable
data class AddonSubtitle(val url: String, val lang: String = "", val label: String = "")
@Serializable
data class AddonSubtitles(val ok: Boolean = false, val subtitles: List<AddonSubtitle> = emptyList())
@Serializable
data class AddonStream(
    val kind: String = "", val name: String = "", val title: String = "", val url: String = "", val quality: String = "",
    val audio: String = "", val headers: Map<String, String> = emptyMap(), val addon_name: String = "",
    val playable: Boolean = false, val reason: String = "", val subtitles: List<AddonSubtitle> = emptyList(),
    /** `behaviorHints.bingeGroup`: streams do mesmo release entre episódios. */
    val binge_group: String = "",
    /** ADD-18: chaves ClearKey do fluxo DASH (`KID -> chave`, hexadecimal). */
    val clear_keys: Map<String, String> = emptyMap(),
    val addon: String = "", val expires: Boolean = false, val web_ready: Boolean = true,
    val debrid: AddonOffer? = null, val resolver: AddonOffer? = null,
    val ace_id: String = "", val nzb_id: String = "", val notice: String = "",
    val info_hash: String = "", val file_idx: Int? = null, val filename: String = "",
    @kotlinx.serialization.Transient val preparation: AddonSource? = null,
)

/** Legenda externa pronta para o player: URL do proxy do servidor, que entrega WebVTT. */
data class ExternalSubtitle(val url: String, val lang: String, val label: String)

/**
 * ADD-18: chaves ClearKey das fontes DASH que estão para tocar, pela URL. O
 * modelo de canal não carrega a chave; o player a busca aqui ao abrir a fonte.
 * ClearKey é chave publicada junto do fluxo, não DRM com servidor de licença.
 */
object AddonClearKeyStore {
    private const val MAX_ENTRIES = 64
    private val entries = LinkedHashMap<String, Map<String, String>>()

    @Synchronized
    fun put(url: String, keys: Map<String, String>) {
        entries.remove(url)
        if (keys.isEmpty()) return
        entries[url] = keys
        while (entries.size > MAX_ENTRIES) entries.remove(entries.keys.first())
    }

    @Synchronized
    fun get(url: String): Map<String, String> = entries[url].orEmpty()

    /**
     * O conjunto de chaves no formato que o ClearKey do Android espera (JWK
     * Set, com KID e chave em base64url sem preenchimento); vazio se alguma
     * chave não tem 32 hexadecimais.
     */
    fun license(keys: Map<String, String>): String {
        if (keys.isEmpty()) return ""
        val hex = Regex("^[0-9a-fA-F]{32}$")
        if (keys.any { (kid, key) -> !hex.matches(kid) || !hex.matches(key) }) return ""
        // Base64url sem preenchimento, à mão: `java.util.Base64` exige API 26
        // (o app roda na 24) e `android.util.Base64` não existe no teste da JVM.
        fun encode(value: String): String {
            val bytes = value.chunked(2).map { it.toInt(16) }
            val alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
            return buildString {
                for (index in bytes.indices step 3) {
                    val chunk = bytes.subList(index, minOf(index + 3, bytes.size))
                    val bits = chunk.fold(0) { total, byte -> (total shl 8) or byte } shl (8 * (3 - chunk.size))
                    for (position in 0..chunk.size) append(alphabet[(bits shr (18 - 6 * position)) and 0x3f])
                }
            }
        }
        val entries = keys.entries.joinToString(",") { (kid, key) ->
            """{"kty":"oct","k":"${encode(key)}","kid":"${encode(kid)}"}"""
        }
        return """{"keys":[$entries],"type":"temporary"}"""
    }
}

/**
 * Legendas das fontes que estão para tocar, por id de variante. O modelo de
 * canal espelha o contrato do catálogo e não carrega legendas; o player as
 * busca aqui ao abrir a fonte.
 */
object AddonSubtitleStore {
    private const val MAX_ENTRIES = 64
    private val entries = LinkedHashMap<String, List<ExternalSubtitle>>()

    @Synchronized
    fun put(variantId: String, subtitles: List<ExternalSubtitle>) {
        entries.remove(variantId)
        if (subtitles.isEmpty()) return
        entries[variantId] = subtitles
        while (entries.size > MAX_ENTRIES) entries.remove(entries.keys.first())
    }

    @Synchronized
    fun forVariant(variantId: String): List<ExternalSubtitle> = entries[variantId].orEmpty()

    @Synchronized
    fun clear() = entries.clear()
}

/** A ordem precisa ser idêntica para a seleção, o grupo da série e as legendas. */
internal fun List<AddonStream>.playerStreams() = filter {
    it.preparation != null || (it.playable && (it.url.startsWith("http://") || it.url.startsWith("https://")))
}.take(MAX_ADDON_VARIANTS)

/**
 * Legendas de cada fonte: as do próprio stream primeiro, depois as dos addons
 * de legenda, sem repetir. `proxy` monta a URL do servidor para cada uma.
 */
fun List<AddonStream>.registerSubtitles(group: ChannelGroup, shared: List<AddonSubtitle>, proxy: (String) -> String?) {
    val playable = playerStreams()
    group.variants.forEachIndexed { index, variant ->
        val own = playable.getOrNull(index)?.subtitles.orEmpty()
        val tracks = (own + shared).distinctBy { it.url }.take(MAX_SUBTITLES_PER_SOURCE)
            .mapNotNull { subtitle -> proxy(subtitle.url)?.let { ExternalSubtitle(it, subtitle.lang, subtitle.label.ifBlank { subtitle.lang.uppercase() }) } }
        AddonSubtitleStore.put(variant.id, tracks)
    }
}

/** As legendas que [registerSubtitles] vai usar, na ordem, sem repetir. */
fun List<AddonStream>.subtitlesFor(group: ChannelGroup, shared: List<AddonSubtitle>): List<AddonSubtitle> {
    val playable = playerStreams()
    return group.variants.indices.flatMap { index ->
        (playable.getOrNull(index)?.subtitles.orEmpty() + shared).distinctBy { it.url }.take(MAX_SUBTITLES_PER_SOURCE)
    }.distinctBy { it.url }
}
@Serializable
data class AddonStreams(val ok: Boolean = false, val streams: List<AddonStream> = emptyList())

/** Addon instalado no servidor, como a gestão o mostra. A URL dele nunca chega ao aparelho. */
@Serializable
data class InstalledAddon(
    val id: String, val name: String = "", val description: String = "", val version: String = "",
    val enabled: Boolean = true, val health: String = "ok", val adult: Boolean = false, val p2p: Boolean = false,
    val catalogs: Int = 0, val resources: List<String> = emptyList(), val last_error_message: String = "",
    val configurable: Boolean = false,
)
/** ADD-09: addon que é uma lista do usuário (M3U ou conta Xtream), com as contagens. */
@Serializable
data class AddonListInfo(
    val kind: String = "m3u", val live: Int = 0, val movies: Int = 0, val series: Int = 0, val error: String = "",
)
/** `can_manage`: a credencial deste aparelho tem o escopo "addons". `lists`: quais addons são listas do usuário. */
@Serializable
data class AddonsInstalled(
    val ok: Boolean = false, val addons: List<InstalledAddon> = emptyList(), val can_manage: Boolean = false,
    val lists: Map<String, AddonListInfo> = emptyMap(),
)

/** "Lista M3U · 1.200 canais · 3 filmes": o que a gestão mostra no lugar da descrição do addon. */
fun AddonListInfo.summary(): String {
    fun count(value: Int, one: String, many: String) =
        if (value > 0) "${"%,d".format(java.util.Locale("pt", "BR"), value)} ${if (value == 1) one else many}" else null
    val source = when (kind) {
        "xtream" -> "Conta Xtream"
        "saimo" -> "Lista do Saimo"
        "fast" -> "Canais FAST"
        else -> "Lista M3U"
    }
    return listOfNotNull(source, count(live, "canal", "canais"), count(movies, "filme", "filmes"), count(series, "série", "séries"))
        .joinToString(" · ")
}

/** URL de lista ou de servidor de conta: `http(s)`, sem espaço. O servidor confere o resto. */
fun looksLikeListUrl(raw: String): Boolean {
    val value = raw.trim()
    if (value.length !in 10..2000 || value.any { it.isWhitespace() || it.isISOControl() }) return false
    return value.startsWith("https://") || value.startsWith("http://")
}

/** URL que o usuário colou: o que o servidor aceita, incluindo o `stremio://` dos sites de addon. */
fun looksLikeAddonUrl(raw: String): Boolean {
    val value = raw.trim()
    if (value.length !in 12..4096 || value.any { it.isWhitespace() || it.isISOControl() }) return false
    return value.startsWith("https://") || value.startsWith("http://") || value.startsWith("stremio://")
}

/** `(tipo, id)` do título de addon, ou `null` quando o título é do VOD próprio. */
fun VodTitle.addonRef(): Pair<String, String>? {
    if (!id.startsWith(ADDON_ID_PREFIX)) return null
    val rest = id.removePrefix(ADDON_ID_PREFIX)
    val type = rest.substringBefore(':')
    val contentId = rest.substringAfter(':', "")
    return if (type.isBlank() || contentId.isBlank()) null else type to contentId
}

fun VodTitle.isAddonSeries(): Boolean = addonRef()?.first == "series" && episode == null

fun AddonItem.toVodTitle(): VodTitle = VodTitle(
    id = "$ADDON_ID_PREFIX$type:$id",
    title = name,
    source = source.orEmpty(),
    logo = poster,
    genre = genres.firstOrNull().orEmpty(),
    year = Regex("\\d{4}").find(release_info)?.value?.toIntOrNull(),
    meta = VodMeta(title = name, overview = description, genres = genres, backdrop_path = background),
)

/** Temporadas que o addon listou, em ordem; especiais (0) ficam por último. */
fun AddonMeta.seasons(): List<VodSeason> = videos
    .groupBy { it.season ?: 1 }
    .map { (season, episodes) -> VodSeason(season, episodes.size) }
    .sortedBy { if (it.season == 0) Int.MAX_VALUE else it.season }

fun AddonMeta.episodes(series: VodTitle, season: Int): List<VodTitle> = videos
    .filter { (it.season ?: 1) == season }
    .sortedBy { it.episode ?: 0 }
    .map { video ->
        VodTitle(
            id = "$ADDON_ID_PREFIX$type:${video.id}",
            title = video.title.ifBlank { "Episódio ${video.episode ?: ""}".trim() },
            logo = video.thumbnail.ifBlank { series.logo },
            genre = series.genre,
            season = season,
            episode = video.episode ?: 0,
            meta = VodMeta(title = video.title.ifBlank { series.displayName() }, overview = description, genres = genres, backdrop_path = background),
        )
    }

private fun VodTitle.displayName(): String = meta?.title?.ifBlank { title } ?: title

// Metadados vêm de terceiros. Descarte o campo inteiro se puder conter um endereço.
private val ADDRESS = Regex("""[\w-]+\.[a-zA-Z]{2,}\b""")
internal fun String.safeAddonText(): String = trim().takeIf { text ->
    text.isNotEmpty() && text.none { it.isISOControl() || it in "/\\:@?&#%" } &&
        !text.contains("www.", ignoreCase = true) && !ADDRESS.containsMatchIn(text)
}.orEmpty()

private fun AddonStream.playerLabel(): String {
    val language = when (audio.lowercase()) {
        "dual" -> "Dual áudio"
        "dub", "leg" -> audioPreferenceLabel(audio.lowercase())
        else -> audio.safeAddonText()
    }
    val offer = (debrid ?: resolver).takeIf { preparation != null }
    val cache = if (offer?.cached == true) "Em cache" else ""
    return listOf(quality.safeAddonText(), language, addon_name.safeAddonText(), offer?.name.orEmpty().safeAddonText(), cache)
        .filter { it.isNotEmpty() }.distinct().joinToString(" · ")
}

/** Fontes com o mesmo rótulo ganham número: quatro linhas "StreamWorks" não dizem qual já falhou. */
private fun List<ChannelVariant>.numberRepeatedLabels(): List<ChannelVariant> {
    val total = groupingBy { it.addonLabel }.eachCount()
    val seen = mutableMapOf<String, Int>()
    return map {
        val label = it.addonLabel.orEmpty()
        if (label.isEmpty() || total[label] == 1) return@map it
        val number = (seen[label] ?: 0) + 1
        seen[label] = number
        it.copy(addonLabel = "$label ($number)")
    }
}

private val KNOWN_QUALITIES = setOf("4K", "FHD", "HD", "SD")

/**
 * Os streams que tocam no player, na ordem do servidor (melhor primeiro), como
 * as fontes de um título. `null` quando nenhum addon entregou algo tocável.
 */
fun List<AddonStream>.toPlaybackGroup(title: VodTitle, name: String): ChannelGroup? {
    val variants = playerStreams()
        .mapIndexed { index, stream ->
            val quality = stream.quality.takeIf { it in KNOWN_QUALITIES } ?: "HD"
            ChannelVariant(
                id = "${title.id}#$index",
                title = name,
                url = if (stream.preparation == null) stream.url else "$ADDON_HANDLE${title.id}#$index",
                addonSource = stream.preparation,
                logo = title.logo,
                group = "Addons",
                source = stream.addon_name,
                quality = quality,
                label = listOf(stream.addon_name, stream.name).filter { it.isNotBlank() }.joinToString(" · "),
                addonLabel = stream.playerLabel(),
                headers = if (stream.preparation == null) stream.headers else emptyMap(),
            ).also { AddonClearKeyStore.put(it.url, stream.clear_keys) }
        }.numberRepeatedLabels()
    val primary = variants.firstOrNull() ?: return null
    return ChannelGroup(
        key = title.id, display_name = name, brand = "", logo = title.logo, group = "Addons",
        quality = primary.quality, primary = primary, variants = variants, variant_count = variants.size,
    )
}

/** Motivo para mostrar quando nada toca: o do primeiro stream recusado, se houver. */
fun List<AddonStream>.unplayableReason(): String =
    firstOrNull { !it.playable && it.reason.isNotBlank() }?.reason
        ?: if (isEmpty()) "Nenhum addon tem stream para este título." else "Os streams deste título só abrem fora do app."

const val MAX_ADDON_VARIANTS = 12
const val MAX_SUBTITLES_PER_SOURCE = 24
const val MAX_ADDON_ROWS = 8
