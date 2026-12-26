package com.streamworks.android.catalog

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.decodeFromStream
import java.io.File

@Serializable
internal data class V3Part(val bucket: Int, val sha256: String, val bytes: Long, val cards: Int)

@Serializable
internal data class V3Manifest(
    val run_id: String,
    val country: String,
    val working: Set<String>,
    val tabs: List<Category>,
    val parts: List<V3Part>,
) {
    fun validate(scope: String) {
        require(run_id.isNotBlank() && country == scope && working.isNotEmpty())
        require(parts.size in 1..16 && parts.zipWithNext().all { (a, b) -> a.bucket < b.bucket })
        for (part in parts) {
            require(part.bucket in 0..15 && part.cards > 0 && part.sha256.matches(HASH))
            require(part.bytes in 1..PublishedCatalogClient.V2_CHUNK_MAX_BYTES.toLong())
        }
        if (parts.sumOf { it.bytes } > PublishedCatalogClient.PUBLISHED_SNAPSHOT_MAX_BYTES) {
            throw CatalogSizeLimitException("catálogo v3")
        }
        require(tabs.map { it.slug }.distinct().size == tabs.size && tabs.any { it.slug == "todos" })
    }

    companion object {
        private val HASH = Regex("[a-f0-9]{64}")
    }
}

@Serializable
private data class Bucket(val bucket: Int, val cards: List<Card>)

@Serializable
private data class Card(
    val key: String,
    val name: String,
    val brand: String,
    val genre: String,
    val adult: Boolean,
    val logo: String,
    val variants: List<WireVariant>,
)

/** Só um bucket decodificado por vez. As abas compartilham os mesmos grupos. */
internal class V3Catalog(private val manifest: V3Manifest) {
    private val genres = mutableMapOf<String, MutableList<ChannelGroup>>()
    private val keys = hashSetOf<String>()
    private val sources = hashSetOf<String>()

    @OptIn(kotlinx.serialization.ExperimentalSerializationApi::class)
    fun append(json: Json, file: File, part: V3Part) {
        val bucket = file.inputStream().buffered().use { json.decodeFromStream<Bucket>(it) }
        require(bucket.bucket == part.bucket && bucket.cards.size == part.cards)
        for (card in bucket.cards) {
            require(card.key.isNotBlank() && keys.add(card.key) && card.variants.isNotEmpty())
            require(card.variants.all { it.id.isNotBlank() && it.url.isNotBlank() })
            if (manifest.country.isNotEmpty()) {
                require(card.variants.first().country == manifest.country)
                require(card.variants.all { it.country.isEmpty() || it.country == manifest.country })
            }
            if (card.adult) continue
            val rows = card.variants.filter { it.health in manifest.working }
            val first = rows.firstOrNull() ?: continue
            rows.forEach { sources.add(it.source) }
            val wire = WireGroup(
                key = card.key, display_name = card.name, brand = card.brand, genre = card.genre,
                logo = card.logo.ifBlank { first.logo }, group = card.genre,
                quality = first.quality, qualities = rows.map { it.quality }.distinct(),
                country = first.country, countries = rows.map { it.country }.distinct(), variants = rows,
            )
            val group = requireNotNull(ChannelIndexMapper.toCard(wire)).group
            genres.getOrPut(card.genre) { mutableListOf() }.add(group)
        }
    }

    fun snapshot(etag: String): CatalogSnapshot {
        val order = compareBy(String.CASE_INSENSITIVE_ORDER) { group: ChannelGroup -> group.display_name }.thenBy { it.key }
        val all = genres.values.flatten().sortedWith(order)
        require(all.isNotEmpty())
        genres.values.forEach { it.sortWith(order) }
        val groups = manifest.tabs.associate { tab ->
            val items = when (tab.slug) {
                "todos" -> all
                "destaque" -> manifest.tabs.flatMap { category ->
                    genres[category.slug].orEmpty().asSequence().filter { it.logo.isNotBlank() }.take(4).toList()
                }.take(24)
                else -> genres[tab.slug].orEmpty()
            }
            require(tab.slug == "destaque" || items.size == tab.count)
            tab.slug to items
        }
        require(groups.keys.containsAll(genres.keys))
        val brands = groups.mapValues { (_, items) ->
            items.groupingBy { it.brand }.eachCount().map { Brand(it.key, it.value) }
        }
        return CatalogSnapshot(
            builtAt = System.currentTimeMillis(), sourceCount = sources.size, channelCount = all.size,
            categories = manifest.tabs.map { it.copy(count = groups.getValue(it.slug).size) },
            groupsByCategory = groups, brandsByCategory = brands, runId = manifest.run_id,
            scope = manifest.country, origin = "published", v3Etag = etag,
        )
    }
}
