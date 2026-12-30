package com.streamworks.android.catalog

import kotlinx.serialization.Serializable

/** Fonte declarada em sources.txt: `name|url|group|notes`. */
data class SourceSpec(
    val name: String,
    val url: String,
    val group: String = "",
    val notes: String = "",
)

/** Perfil temático de profiles.json. Campos não usados são ignorados. */
@Serializable
data class Profile(
    val slug: String = "",
    val title: String = "",
    val sources: List<String> = emptyList(),
    val include: List<String> = emptyList(),
    val exclude: List<String> = emptyList(),
    val languages: List<String> = emptyList(),
    val regions: List<String> = emptyList(),
    val max_entries: Int = 0,
)

/** Entrada bruta parseada de uma playlist M3U. */
data class Entry(
    val source: String,
    val sourceGroup: String,
    val url: String,
    val title: String,
    val attrs: Map<String, String>,
    val rawExtinf: String = "",
    val headers: Map<String, String> = emptyMap(),
)

/** Canal já limpo e classificado (espelha o dict `channel` do backend Python). */
@Serializable
data class Channel(
    val id: String,
    val title: String,
    val url: String,
    val logo: String = "",
    val group: String = "",
    val source: String = "",
    val quality: String = "SD",
    val tvg_id: String = "",
    val headers: Map<String, String> = emptyMap(),
    /**
     * Edição (ISO ou `LATAM`). Vazia: a fonte não tem país conhecido. Nula: o
     * item foi guardado por versão que não gravava a edição. O Hub distingue
     * os dois do mesmo jeito.
     */
    val country: String? = null,
    /**
     * Outras fontes do mesmo filme ou episódio, a que tocou na frente. O título
     * leva o id de uma delas: quando essa sai do catálogo, é por estas que ele
     * é reencontrado.
     */
    val source_ids: List<String> = emptyList(),
    /** Chave do progresso no Hub; o app só a devolve como veio. */
    val progress_key: String? = null,
)

/** Variante = Channel + rótulo curto para o popup de seleção. */
@Serializable
data class ChannelVariant(
    val id: String,
    val title: String,
    val url: String,
    val logo: String = "",
    val group: String = "",
    val source: String = "",
    val quality: String = "SD",
    /** Edição: país da fonte (ISO), `LATAM` ou vazio. Cada edição tem o próprio card. */
    val country: String = "",
    val tvg_id: String = "",
    val label: String = "",
    val headers: Map<String, String> = emptyMap(),
    /** Saúde atual do índice, sem alterar a preferência salva. */
    @kotlinx.serialization.Transient val indexHealth: String = "",
    /** Falso na cópia de um item antigo, sem edição gravada: `country` vazio aí não quer dizer "sem país". */
    @kotlinx.serialization.Transient val countryRecorded: Boolean = true,
    /** Dados reais do addon, sem a qualidade presumida pelo player. */
    @kotlinx.serialization.Transient val addonLabel: String? = null,
    @kotlinx.serialization.Transient val addonSource: com.streamworks.android.data.AddonSource? = null,
)

/** Grupo de canais (nome-base + variantes). Espelha /api/channel-groups. */
@Serializable
data class ChannelGroup(
    val key: String,
    val display_name: String,
    val brand: String,
    val logo: String = "",
    val group: String = "",
    val quality: String = "SD",
    val qualities: List<String> = emptyList(),
    /** Edição que o card abre (a da variante principal). */
    val country: String = "",
    /** Edições do card: uma só, menos no servidor anterior a 2026-12-22, que juntava todas. */
    val countries: List<String> = emptyList(),
    val variant_count: Int = 1,
    val primary: ChannelVariant,
    val variants: List<ChannelVariant>,
    /** Só da abertura atual: com todas em descanso, percorre a lista uma vez. */
    @kotlinx.serialization.Transient val allVodSourcesFailed: Boolean = false,
)

/** Rádio: o agrupamento, no servidor e no aparelho, põe esta marca em todas. */
val ChannelGroup.isRadio: Boolean get() = brand == "RADIO"

/** Nomes do servidor para os códigos de grupo do catálogo publicado. */
private val GROUP_NAMES = mapOf(
    "abertos" to "TV Aberta", "ciencia" to "Ciência", "compras" to "Compras", "documentarios" to "Documentários",
    "educacao" to "Educação", "entretenimento" to "Entretenimento", "esportes" to "Esportes", "filmes" to "Filmes",
    "infantil" to "Infantil", "musica" to "Música", "noticias" to "Notícias", "outros" to "Outros",
    "radio" to "Rádios", "religiosos" to "Religiosos", "series" to "Séries",
)

/** Grupo como a tela mostra: o catálogo guarda o código ("noticias"). */
fun groupName(group: String): String = GROUP_NAMES[group] ?: group

val ChannelGroup.groupName: String get() = groupName(group)

/** Categoria com contagem de grupos. Espelha /api/categories. */
@Serializable
data class Category(
    val slug: String,
    val title: String,
    val count: Int,
)

/** Snapshot completo do catálogo, serializável para cache em disco. */
@Serializable
data class CatalogSnapshot(
    val builtAt: Long,
    val sourceCount: Int,
    val channelCount: Int,
    val categories: List<Category>,
    val groupsByCategory: Map<String, List<ChannelGroup>>,
    val brandsByCategory: Map<String, List<Brand>>,
    /** Identifica a geração publicada; vazio preserva caches antigos locais. */
    val runId: String = "",
    /** `published` vem do Hub; `embedded` é o fallback standalone. */
    val origin: String = "embedded",
    /**
     * ATV-14: país do recorte que o servidor entregou (`BR`), ou vazio para o
     * catálogo inteiro. É o que veio, não o que foi pedido: servidor antigo
     * ignora o pedido e entrega tudo.
     */
    val scope: String = "",
    /**
     * Recorte da tela inicial lido do cache enquanto o catálogo completo ainda
     * carrega. Não vai para o disco: o recorte em si é gravado sem ele.
     */
    @kotlinx.serialization.Transient
    val partial: Boolean = false,
    /** Só é enviado com o catálogo v3 gravado na mesma troca atômica. */
    val v3Etag: String = "",
)

@Serializable
data class Brand(val brand: String, val count: Int)

/** Contrato de `/api/catalog-snapshot`, independente dos endpoints paginados. */
@Serializable
data class PublishedCatalogEnvelope(
    val ok: Boolean = false,
    val contract: String = "",
    val run_id: String = "",
    val snapshot: CatalogSnapshot? = null,
)

@Serializable
data class CatalogV2SnapshotMetadata(
    val builtAt: Long = 0,
    val sourceCount: Int = 0,
    val channelCount: Int = 0,
    val categories: List<Category> = emptyList(),
)

@Serializable
data class CatalogV2ChunkDescriptor(
    val id: String,
    val category: String,
    val page: Int,
    val bytes: Long,
    val sha256: String,
    val path: String,
)

@Serializable
data class CatalogV2Manifest(
    val ok: Boolean = false,
    val contract: String = "",
    val run_id: String = "",
    /** ATV-14: recorte por país que o servidor aplicou; ausente no catálogo inteiro. */
    val country: String = "",
    val snapshot: CatalogV2SnapshotMetadata = CatalogV2SnapshotMetadata(),
    val chunks: List<CatalogV2ChunkDescriptor> = emptyList(),
)

@Serializable
data class CatalogV2Chunk(
    val contract: String = "",
    val run_id: String = "",
    val category: String = "",
    val page: Int = 0,
    val groups: List<ChannelGroup> = emptyList(),
    val brands: List<Brand> = emptyList(),
)

/** Corpo de erro do manifesto v2; só o código interessa. */
@Serializable
data class CatalogV2Error(val error: String = "")

/** ATV-14: por que o recorte por país pedido não é o catálogo que chegou. */
enum class ScopeFallback {
    /** Sem recorte pedido, ou o servidor entregou o recorte pedido. */
    NONE,
    /** Servidor anterior ao recorte (ou sem o v2): ignora o pedido. */
    SERVER_WITHOUT_SCOPE,
    /** O servidor recorta, mas não tem canal nenhum do país. */
    COUNTRY_WITHOUT_CHANNELS,
}
