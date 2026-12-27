package com.streamworks.android.catalog

import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.serialization.json.Json
import mockwebserver3.SocketEffect
import java.io.IOException
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.OkHttpClient
import okio.Buffer
import okio.GzipSink
import okio.buffer
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

class CatalogV3Test {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer().apply { start() }
    private val fixture = generateSequence(File("").absoluteFile) { it.parentFile }
        .map { File(it, "tests/fixtures/catalog_v3") }.first { it.isDirectory }
    private val manifest = File(fixture, "manifest.json").readText()
    private fun bucket(n: Int) = File(fixture, "bucket-$n.json").readText()
    private var scope = ""
    private val current = MutableStateFlow<CatalogSnapshot?>(null)
    private val client by lazy { PublishedCatalogClient(
        OkHttpClient(), tmp.root, { server.url("/catalog").toString() }, { "fixture" },
        { current.value }, {}, readTimeoutMs = 800, countryScope = { scope },
    ) }

    @After fun close() = server.close()
    private fun status(code: Int) = server.enqueue(MockResponse.Builder().code(code).build())
    private fun body(text: String) = server.enqueue(MockResponse.Builder().body(text).addHeader("ETag", "tag").build())
    private fun gzip(text: String): Long {
        val buffer = Buffer()
        GzipSink(buffer).buffer().use { it.writeUtf8(text) }
        val size = buffer.size
        server.enqueue(MockResponse.Builder().body(buffer).addHeader("Content-Encoding", "gzip").build())
        return size
    }

    @Test fun officialVectorsAndConditionalRefresh() = runBlocking {
        body(manifest)
        gzip(bucket(4))
        gzip(bucket(7))
        val snap = requireNotNull(client.fetch())
        current.value = snap
        assertEquals(2, snap.groupsByCategory.getValue("todos").size)
        val tv = snap.groupsByCategory.getValue("noticias").first { it.key == "tv" }
        assertEquals("Ação 日本", tv.display_name)
        assertEquals("Exemplo", tv.primary.headers["User-Agent"])
        // AUD-06: o Python confere que estas abas são as da rota do Hub
        // (`test_vectors`); aqui, que o app usa as mesmas, sem taxonomia própria.
        assertEquals(
            listOf("destaque" to "Em Destaque", "noticias" to "Notícias", "todos" to "Todos os Canais"),
            snap.categories.map { it.slug to it.title },
        )
        assertEquals(listOf(2, 2), snap.categories.drop(1).map { it.count })
        assertEquals("/catalog/api/catalog-v3/manifest", server.takeRequest().url.encodedPath)
        repeat(2) {
            val request = server.takeRequest()
            assertEquals("gzip", request.headers["Accept-Encoding"])
            assertEquals("Bearer fixture", request.headers["Authorization"])
            assertTrue(request.url.encodedPath.startsWith("/catalog/api/catalog-v3/parts/"))
        }
        status(304)
        assertSame(snap, client.fetch())
        assertEquals("tag", server.takeRequest().headers["If-None-Match"])
    }

    @Test fun emptyV2CannotReplaceCurrentCatalog() = runBlocking {
        status(404)
        val chunk = """{"contract":"streamworks_catalog_chunk_v2","run_id":"r","category":"news","page":0,"groups":[],"brands":[]}"""
        body("""{"ok":true,"contract":"streamworks_catalog_manifest_v2","run_id":"r","snapshot":{"builtAt":7,"sourceCount":1,"channelCount":0,"categories":[]},"chunks":[{"id":"a","category":"news","page":0,"sha256":"${hash(chunk)}","bytes":${chunk.length},"path":"/api/catalog-v2/chunks/r/a"}]}""")
        body(chunk)
        assertNull(client.fetch())
        assertNotNull(client.lastFailure)
    }

    @Test fun invalidV3StillUsesV2() = runBlocking {
        body(manifest.replace("\"cards\":1", "\"cards\":2"))
        gzip(bucket(4))
        val group = """{"key":"k","brand":"TV","display_name":"Canal","logo":"","primary":{"id":"v","title":"Canal","url":"https://example.invalid/v"},"variants":[{"id":"v","title":"Canal","url":"https://example.invalid/v"}]}"""
        val chunk = """{"contract":"streamworks_catalog_chunk_v2","run_id":"r","category":"news","page":0,"groups":[$group],"brands":[]}"""
        body("""{"ok":true,"contract":"streamworks_catalog_manifest_v2","run_id":"r","snapshot":{"builtAt":7,"sourceCount":1,"channelCount":1,"categories":[]},"chunks":[{"id":"a","category":"news","page":0,"sha256":"${hash(chunk)}","bytes":${chunk.length},"path":"/api/catalog-v2/chunks/r/a"}]}""")
        body(chunk)
        assertEquals("r", client.fetch()?.runId)
        assertNull(client.lastFailure)
    }

    private fun hash(text: String) = MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
        .joinToString("") { "%02x".format(it) }

    private val disk get() = File(tmp.root, "catalog.json")
    private val cache get() = File(tmp.root, "catalog-v2-chunks")
    private suspend fun sync() = syncPublished(client, current) { disk.writeText(Json.encodeToString(it)) }

    @Test fun failedUpdatePreservesMemoryDiskAndPreviousParts() = runBlocking {
        body(manifest)
        gzip(bucket(4))
        gzip(bucket(7))
        val old = requireNotNull(sync())
        val saved = disk.readBytes()
        val first = bucket(4).replace("Ação", "AçãX")
        val second = bucket(7).replace("https:", "HTTPS:")
        val update = manifest.replace("run-1", "run-2")
            .replace(hash(bucket(4)), hash(first)).replace(hash(bucket(7)), hash(second))
        suspend fun refused() {
            assertTrue(runCatching { sync() }.exceptionOrNull() is ServerUnavailableException)
            assertSame(old, current.value)
            assertArrayEquals(saved, disk.readBytes())
            for (n in listOf(4, 7)) assertTrue(File(cache, "${hash(bucket(n))}.json").exists())
            assertFalse(cache.listFiles()!!.any { it.extension == "tmp" })
        }
        // Resposta v3 inválida ainda pergunta pelo v2, que aqui não existe.
        body("{")
        status(404)
        refused()
        body(manifest.replace("\"cards\":1", "\"cards\":2"))
        status(404)
        refused()
        body(manifest.replace("\"bytes\":989", "\"bytes\":99999999"))
        status(404)
        refused()
        body(update)
        gzip(first)
        gzip(bucket(7))
        status(404)
        refused()
        val before = server.requestCount
        repeat(2) { body(update); status(404) }
        refused()
        assertEquals(before + 4, server.requestCount)
        body(update)
        status(404)
        status(404)
        refused()
        assertEquals(before + 7, server.requestCount)
        server.enqueue(MockResponse.Builder().onResponseStart(SocketEffect.Stall).build())
        refused()
        body(update)
        gzip(second)
        assertTrue(runCatching { syncPublished(client, current) { throw IOException("disco cheio") } }
            .exceptionOrNull() is IOException)
        assertSame(old, current.value)
        assertArrayEquals(saved, disk.readBytes())
        body(update)
        assertEquals("run-2", sync()?.runId)
        assertEquals(setOf(hash(first), hash(second)), cache.listFiles()!!.map { it.nameWithoutExtension }.toSet())
    }

    @Test fun expiredPartReloadsOnceWithoutConditionAndRejectsAuthErrors() = runBlocking {
        body(manifest)
        gzip(bucket(4))
        status(404)
        body(manifest.replace("run-1", "run-2"))
        gzip(bucket(7))
        assertEquals("run-2", sync()?.runId)
        assertEquals(5, server.requestCount)
        repeat(3) { server.takeRequest() }
        assertNull(server.takeRequest().headers["If-None-Match"])
        status(401)
        assertTrue(runCatching { sync() }.exceptionOrNull() is CatalogAuthenticationException)
        assertEquals("run-2", current.value?.runId)
    }

    private fun part(n: Int, name: String, country: String = "BR") =
        """{"bucket":$n,"cards":[{"key":"k$n","name":"$name","brand":"TV","genre":"news","adult":false,"logo":"","variants":[{"id":"v$n","title":"$name","country":"$country","url":"https://example.invalid/$n","health":"ok","quality":"HD","headers":{}}]}]}"""

    private fun index(parts: List<String>, run: String, country: String = ""): String {
        val descriptors = parts.mapIndexed { n, text ->
            """{"bucket":$n,"cards":1,"sha256":"${hash(text)}","bytes":${text.toByteArray().size}}"""
        }
        return """{"contract":"streamworks_catalog_v3","country":"$country","run_id":"$run","working":["ok"],"tabs":[{"slug":"news","title":"Notícias","count":${parts.size}},{"slug":"todos","title":"Todos","count":${parts.size}}],"parts":[${descriptors.joinToString(",")}]}"""
    }

    @Test fun scopeIsRepeatedAndEnforcedOnBothRoutes() = runBlocking {
        scope = " br "
        val text = part(0, "Local")
        body(index(listOf(text), "br", "BR"))
        gzip(text)
        assertEquals("BR", sync()?.scope)
        repeat(2) { assertEquals("country=BR", server.takeRequest().url.encodedQuery) }
        body(manifest)
        status(404)
        assertNull(client.fetch())
        val foreign = part(0, "Outro", "US")
        body(index(listOf(foreign), "other", "BR"))
        gzip(foreign)
        status(404)
        assertNull(client.fetch())
        assertEquals("br", current.value?.runId)
    }

    @Test fun transferForOneChangedBucketOutOfSixteen() = runBlocking {
        val old = List(16) { part(it, "Canal $it") }
        body(index(old, "a"))
        old.forEach { gzip(it) }
        val initial = requireNotNull(sync())
        val changed = old.toMutableList().apply { this[9] = part(9, "Novo") }
        val before = server.requestCount
        val next = index(changed, "b")
        body(next)
        val v3 = next.toByteArray().size + gzip(changed[9])
        val updated = requireNotNull(sync())
        assertEquals(2, server.requestCount - before)
        assertEquals("Novo", updated.groupsByCategory.getValue("news").last().display_name)
        assertEquals(16, cache.listFiles()!!.size)

        // Mesmos grupos, uma página v2 por card. O run entra em todas as páginas.
        suspend fun v2(snapshot: CatalogSnapshot): Long {
            val pages = snapshot.groupsByCategory.getValue("news").mapIndexed { n, group ->
                Json.encodeToString(CatalogV2Chunk("streamworks_catalog_chunk_v2", snapshot.runId, "news", n, listOf(group)))
            }
            val descriptors = pages.mapIndexed { n, text ->
                CatalogV2ChunkDescriptor("p$n", "news", n, text.toByteArray().size.toLong(), hash(text),
                    "/api/catalog-v2/chunks/${snapshot.runId}/p$n")
            }
            val raw = Json.encodeToString(CatalogV2Manifest(true, "streamworks_catalog_manifest_v2", snapshot.runId,
                snapshot = CatalogV2SnapshotMetadata(1, 1, 16, snapshot.categories.take(1)), chunks = descriptors))
            body("""{"contract":"future"}""")
            body(raw)
            val bytes = raw.toByteArray().size + pages.sumOf { gzip(it) }
            assertEquals(Json.encodeToString(snapshot.groupsByCategory["news"]), Json.encodeToString(sync()?.groupsByCategory?.get("news")))
            return bytes
        }
        v2(initial)
        val count = server.requestCount
        val v2 = v2(updated)
        assertEquals(18, server.requestCount - count)
        assertTrue(v3 < v2)
        println("Corpos HTTP (manifesto + partes gzip, sem sonda): v2=$v2 v3=$v3")
    }
}
