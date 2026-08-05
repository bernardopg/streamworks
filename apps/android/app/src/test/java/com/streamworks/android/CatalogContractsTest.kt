package com.streamworks.android

import com.streamworks.android.catalog.CatalogRepository
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.CatalogV2Chunk
import com.streamworks.android.catalog.CatalogV2Manifest
import com.streamworks.android.catalog.PublishedCatalogEnvelope
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.net.URI

/**
 * Contract tests for catalog v1/v2 — consumer (Android) side.
 *
 * Consomem os mesmos fixtures versionados de `tests/fixtures` usados pelo
 * produtor Python e pelo consumidor Hub. Um payload que o backend passe a
 * emitir de forma incompatível quebra estas três suítes ao mesmo tempo.
 */
class CatalogContractsTest {

    /** `Json` do app em produção: campos desconhecidos são tolerados. */
    private val json = Json { ignoreUnknownKeys = true }

    /** `Json` estrito, usado apenas para provar que a tolerância é deliberada. */
    private val strictJson = Json { ignoreUnknownKeys = false }

    private fun fixturesDir(): File {
        var dir: File? = File("").absoluteFile
        while (dir != null) {
            val candidate = File(dir, "tests/fixtures")
            if (candidate.isDirectory) return candidate
            dir = dir.parentFile
        }
        throw IllegalStateException("tests/fixtures não encontrado a partir de ${File("").absolutePath}")
    }

    private fun loadFixture(name: String): JsonObject =
        json.parseToJsonElement(File(fixturesDir(), name).readText()).jsonObject

    private fun v1() = loadFixture("catalog_v1_baseline.json")

    private fun v2() = loadFixture("catalog_v2_baseline.json")

    private fun envelope(case: String): PublishedCatalogEnvelope =
        json.decodeFromString(v1().getValue(case).toString())

    private fun manifest(case: String): CatalogV2Manifest =
        json.decodeFromString(v2().getValue(case).jsonObject.getValue("manifest").toString())

    private fun chunks(case: String): Map<String, CatalogV2Chunk> =
        v2().getValue(case).jsonObject.getValue("chunks").jsonObject.mapValues { (_, body) ->
            json.decodeFromString(body.toString())
        }

    // ---------- v1: /api/catalog-snapshot ----------

    @Test
    fun v1Minimal_decodesEmptySnapshot() {
        val decoded = envelope("minimal")
        assertTrue(decoded.ok)
        assertEquals(CatalogRepository.PUBLISHED_SNAPSHOT_CONTRACT, decoded.contract)
        assertEquals("run-minimal", decoded.run_id)
        val snapshot = decoded.snapshot
        assertNotNull(snapshot)
        checkNotNull(snapshot)
        assertEquals(0, snapshot.channelCount)
        assertEquals(0, snapshot.sourceCount)
        assertTrue(snapshot.categories.isEmpty())
        assertTrue(snapshot.groupsByCategory.isEmpty())
        assertTrue(snapshot.brandsByCategory.isEmpty())
    }

    @Test
    fun v1Typical_decodesCategoriesGroupsAndVariants() {
        val snapshot = envelope("typical").snapshot!!
        assertEquals(1444, snapshot.sourceCount)
        assertEquals(14837, snapshot.channelCount)
        assertEquals(10, snapshot.categories.size)
        val esportes = snapshot.categories.first()
        assertEquals("esportes", esportes.slug)
        assertEquals("Esportes", esportes.title)
        assertEquals(1245, esportes.count)

        val group = snapshot.groupsByCategory.getValue("esportes").single()
        assertEquals("espn-brasil", group.key)
        assertEquals("ESPN Brasil", group.display_name)
        assertEquals(group.variants.size, group.variant_count)
        assertTrue(group.variants.any { it.id == group.primary.id })
        assertTrue(group.variants.all { it.label.isNotBlank() })
        assertEquals(listOf("SD", "HD", "FHD"), group.qualities)

        assertEquals(2, snapshot.brandsByCategory.getValue("esportes").size)
        assertEquals("Globo", snapshot.brandsByCategory.getValue("noticias").single().brand)
    }

    @Test
    fun v1Maximum_decodesUpperBoundCounts() {
        val snapshot = envelope("maximum").snapshot!!
        assertEquals(2000, snapshot.sourceCount)
        assertEquals(50000, snapshot.channelCount)
        assertEquals(10, snapshot.categories.size)
        assertEquals(50000, snapshot.categories.sumOf { it.count })
        assertEquals(10, snapshot.groupsByCategory.size)
    }

    @Test
    fun v1UnknownFields_areIgnoredByTheAppParser() {
        val snapshot = envelope("unknown_fields").snapshot!!
        assertEquals(1, snapshot.channelCount)
        assertEquals("test", snapshot.categories.single().slug)
        assertEquals("test", snapshot.groupsByCategory.getValue("test").single().key)
    }

    @Test
    fun v1UnknownFields_wouldBreakAStrictParser() {
        // Garante que ignoreUnknownKeys no CatalogRepository é requisito de contrato,
        // não um detalhe acidental: o backend pode adicionar campos sem quebrar o app.
        val payload = v1().getValue("unknown_fields").toString()
        try {
            strictJson.decodeFromString<PublishedCatalogEnvelope>(payload)
            fail("parser estrito deveria recusar campos desconhecidos")
        } catch (expected: Exception) {
            assertTrue(expected.message.orEmpty().isNotBlank())
        }
    }

    @Test
    fun v1InvalidPayload_decodesWithoutSnapshot() {
        val decoded = envelope("invalid_payload")
        assertTrue(!decoded.ok)
        assertNull(decoded.snapshot)
        assertEquals("", decoded.run_id)
    }

    // ---------- v2: /api/catalog-v2/manifest + chunks ----------

    @Test
    fun v2Minimal_decodesManifestWithoutChunks() {
        val decoded = manifest("minimal")
        assertTrue(decoded.ok)
        assertEquals(CatalogRepository.V2_MANIFEST_CONTRACT, decoded.contract)
        assertTrue(decoded.chunks.isEmpty())
        assertTrue(decoded.snapshot.categories.isEmpty())
    }

    @Test
    fun v2Typical_manifestRespectsRepositoryLimits() {
        val decoded = manifest("typical")
        assertEquals("run-typical-20260803", decoded.run_id)
        assertEquals(3, decoded.chunks.size)
        assertTrue(decoded.chunks.size <= CatalogRepository.V2_MAX_CHUNKS)
        val total = decoded.chunks.sumOf { it.bytes }
        assertTrue(total in 1..CatalogRepository.PUBLISHED_SNAPSHOT_MAX_BYTES.toLong())
        decoded.chunks.forEach { descriptor ->
            // Mesmas invariantes exigidas por CatalogRepository.validatedChunkFile.
            assertTrue(descriptor.sha256.matches(Regex("[0-9a-f]{64}")))
            assertTrue(descriptor.bytes in 1..CatalogRepository.V2_CHUNK_MAX_BYTES.toLong())
            assertTrue(descriptor.page >= 0)
            assertTrue(descriptor.category.isNotBlank())
            assertEquals(
                "/api/catalog-v2/chunks/${decoded.run_id}/${descriptor.id}",
                descriptor.path,
            )
        }
    }

    @Test
    fun v2Typical_chunksMatchTheirDescriptors() {
        val decoded = manifest("typical")
        val bodies = chunks("typical")
        decoded.chunks.forEach { descriptor ->
            val chunk = bodies.getValue(descriptor.id)
            assertEquals(CatalogRepository.V2_CHUNK_CONTRACT, chunk.contract)
            assertEquals(decoded.run_id, chunk.run_id)
            assertEquals(descriptor.category, chunk.category)
            assertEquals(descriptor.page, chunk.page)
            // Marcas só viajam na primeira página de cada categoria.
            if (chunk.page != 0) assertTrue(chunk.brands.isEmpty())
        }
    }

    @Test
    fun v2Chunks_rebuildTheSameSnapshotAsV1() {
        val decoded = manifest("typical")
        val bodies = chunks("typical")
        val groups = linkedMapOf<String, MutableList<com.streamworks.android.catalog.ChannelGroup>>()
        val brands = linkedMapOf<String, List<com.streamworks.android.catalog.Brand>>()
        decoded.chunks.sortedWith(compareBy({ it.category }, { it.page })).forEach { descriptor ->
            val chunk = bodies.getValue(descriptor.id)
            groups.getOrPut(chunk.category) { mutableListOf() }.addAll(chunk.groups)
            if (chunk.page == 0) brands[chunk.category] = chunk.brands
        }
        val rebuilt = CatalogSnapshot(
            builtAt = decoded.snapshot.builtAt,
            sourceCount = decoded.snapshot.sourceCount,
            channelCount = decoded.snapshot.channelCount,
            categories = decoded.snapshot.categories,
            groupsByCategory = groups,
            brandsByCategory = brands,
            runId = decoded.run_id,
            origin = "published",
        )

        val v1Snapshot = envelope("typical").snapshot!!
        assertEquals(v1Snapshot.builtAt, rebuilt.builtAt)
        assertEquals(v1Snapshot.sourceCount, rebuilt.sourceCount)
        assertEquals(v1Snapshot.channelCount, rebuilt.channelCount)
        assertEquals(v1Snapshot.categories, rebuilt.categories)
        assertEquals(
            v1Snapshot.groupsByCategory.getValue("esportes"),
            rebuilt.groupsByCategory.getValue("esportes"),
        )
        assertEquals(
            v1Snapshot.brandsByCategory.getValue("noticias"),
            rebuilt.brandsByCategory.getValue("noticias"),
        )
    }

    @Test
    fun v2Maximum_staysWithinRepositoryBudgets() {
        val decoded = manifest("maximum")
        assertTrue(decoded.chunks.size <= CatalogRepository.V2_MAX_CHUNKS)
        assertTrue(
            decoded.chunks.sumOf { it.bytes } <= CatalogRepository.PUBLISHED_SNAPSHOT_MAX_BYTES.toLong(),
        )
        assertTrue(decoded.chunks.all { it.bytes <= CatalogRepository.V2_CHUNK_MAX_BYTES.toLong() })
        assertEquals(50000, decoded.snapshot.channelCount)
    }

    @Test
    fun v2UnknownFields_areIgnoredByTheAppParser() {
        val decoded = manifest("unknown_fields")
        assertEquals("run-unknown-v2", decoded.run_id)
        assertEquals("chunk-test", decoded.chunks.single().id)
        assertEquals("test", decoded.snapshot.categories.single().slug)
        assertEquals("test", chunks("unknown_fields").getValue("chunk-test").category)
    }

    @Test
    fun v2InvalidPayloads_decodeAsRefused() {
        val invalidManifest = json.decodeFromString<CatalogV2Manifest>(
            v2().getValue("invalid_manifest").toString(),
        )
        assertTrue(!invalidManifest.ok)
        assertTrue(invalidManifest.chunks.isEmpty())
        assertEquals("", invalidManifest.contract)

        val invalidChunk = json.decodeFromString<CatalogV2Chunk>(
            v2().getValue("invalid_chunk").toString(),
        )
        assertEquals("", invalidChunk.contract)
        assertTrue(invalidChunk.groups.isEmpty())
    }

    // ---------- compatibilidade entre versões ----------

    @Test
    fun v2SnapshotMetadata_isASubsetOfV1() {
        val v1Keys = v1().getValue("typical").jsonObject
            .getValue("snapshot").jsonObject.keys
        val v2Keys = v2().getValue("typical").jsonObject
            .getValue("manifest").jsonObject.getValue("snapshot").jsonObject.keys
        assertTrue("v2 introduz campos fora do contrato v1: ${v2Keys - v1Keys}", v1Keys.containsAll(v2Keys))
    }

    @Test
    fun chunkUri_keepsTheEndpointPathPrefix() {
        val run = "7581d3ae-886b-4ea2-baa5-5c7f87845e0e"
        val path = "/api/catalog-v2/chunks/$run/5dade47201293ade21bf34b3"
        // Droplet: o contrato de leitura é público sob /catalog.
        assertEquals(
            URI("https://host.example/catalog$path"),
            CatalogRepository.chunkUri(URI("https://host.example/catalog"), run, path),
        )
        // Control Room direto na raiz continua igual.
        assertEquals(
            URI("http://10.0.2.2:8472$path"),
            CatalogRepository.chunkUri(URI("http://10.0.2.2:8472"), run, path),
        )
    }

    @Test
    fun chunkUri_rejectsPathsOutsideTheControlRoom() {
        val run = "7581d3ae-886b-4ea2-baa5-5c7f87845e0e"
        val base = URI("https://host.example/catalog")
        listOf(
            "https://evil.example/api/catalog-v2/chunks/$run/abc",
            "/api/catalog-v2/chunks/outro-run/abc",
            "/api/catalog-snapshot",
        ).forEach { path ->
            try {
                CatalogRepository.chunkUri(base, run, path)
                fail("chunk fora do Control Room aceito: $path")
            } catch (expected: IllegalArgumentException) {
                assertNotNull(expected.message)
            }
        }
    }

    @Test
    fun contractIdentifiers_matchTheFixtureBaselines() {
        assertEquals(
            CatalogRepository.PUBLISHED_SNAPSHOT_CONTRACT,
            v1().getValue("contract").jsonPrimitive.content,
        )
        assertEquals(
            CatalogRepository.V2_MANIFEST_CONTRACT,
            v2().getValue("manifest_contract").jsonPrimitive.content,
        )
        assertEquals(
            CatalogRepository.V2_CHUNK_CONTRACT,
            v2().getValue("chunk_contract").jsonPrimitive.content,
        )
    }
}
