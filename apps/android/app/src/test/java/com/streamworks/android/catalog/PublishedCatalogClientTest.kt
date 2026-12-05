package com.streamworks.android.catalog

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.SocketEffect
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLHandshakeException

/**
 * T3-REPO: o cliente do catálogo publicado contra um servidor HTTP local.
 *
 * Cobre o caminho v2 (manifesto + chunks com SHA-256), ETag/304, cache de
 * chunks, prefixo de path do gateway, fallback para v1 e a recusa de
 * credencial (401/403) sem fallback silencioso.
 */
class PublishedCatalogClientTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private lateinit var server: MockWebServer
    private val progress = mutableListOf<SyncProgress>()
    private var current: CatalogSnapshot? = null
    private var token = ""
    private val run = "run-1"

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.close()
    }

    private fun client(base: String = server.url("/").toString().trimEnd('/')) =
        PublishedCatalogClient(
            httpClient = OkHttpClient(),
            filesDir = tmp.root,
            baseUrl = { base },
            bearerToken = { token },
            currentSnapshot = { current },
            onProgress = { progress += it },
        )

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
            .joinToString("") { "%02x".format(it) }

    private fun chunk(category: String, page: Int, runId: String = run): String =
        """{"contract":"${PublishedCatalogClient.V2_CHUNK_CONTRACT}","run_id":"$runId",""" +
            """"category":"$category","page":$page,"groups":[],""" +
            """"brands":[{"brand":"$category-brand","count":1}]}"""

    private fun descriptor(
        category: String,
        page: Int,
        body: String,
        prefix: String = "",
        bytes: Long = body.toByteArray().size.toLong(),
        hash: String = sha256(body),
    ): String =
        """{"id":"$category-$page","category":"$category","page":$page,"bytes":$bytes,""" +
            """"sha256":"$hash","path":"$prefix/api/catalog-v2/chunks/$run/$category-$page.json"}"""

    private fun manifest(vararg descriptors: String, contract: String = PublishedCatalogClient.V2_MANIFEST_CONTRACT) =
        """{"ok":true,"contract":"$contract","run_id":"$run",""" +
            """"snapshot":{"builtAt":7,"sourceCount":2,"channelCount":3,"categories":[]},""" +
            """"chunks":[${descriptors.joinToString(",")}]}"""

    private fun ok(body: String, vararg headers: Pair<String, String>): MockResponse =
        MockResponse.Builder().code(200).body(body).apply {
            headers.forEach { (name, value) -> addHeader(name, value) }
        }.build()

    private fun status(code: Int) = MockResponse.Builder().code(code).build()

    private fun v1Envelope(): String {
        var dir: File? = File("").absoluteFile
        while (dir != null && !File(dir, "tests/fixtures").isDirectory) dir = dir.parentFile
        val fixture = File(requireNotNull(dir), "tests/fixtures/catalog_v1_baseline.json")
        return Json.parseToJsonElement(fixture.readText()).jsonObject.getValue("typical").toString()
    }

    @Test
    fun v2_downloadsChunksInOrderAndStoresEtag() = runBlocking {
        val news = chunk("news", 0)
        val sports0 = chunk("sports", 0)
        val sports1 = chunk("sports", 1)
        server.enqueue(
            ok(
                manifest(descriptor("sports", 1, sports1), descriptor("news", 0, news), descriptor("sports", 0, sports0)),
                "ETag" to "\"v1\"",
            ),
        )
        server.enqueue(ok(news))
        server.enqueue(ok(sports0))
        server.enqueue(ok(sports1))
        token = "swd_" + "a".repeat(43)

        val snapshot = requireNotNull(client().fetch())

        assertEquals("published", snapshot.origin)
        assertEquals(run, snapshot.runId)
        assertEquals(3, snapshot.channelCount)
        assertEquals(setOf("news", "sports"), snapshot.brandsByCategory.keys)
        assertEquals("\"v1\"", File(tmp.root, "catalog-v2-manifest.etag").readText())
        val manifestRequest = server.takeRequest()
        assertEquals("/api/catalog-v2/manifest", manifestRequest.url.encodedPath)
        assertEquals("Bearer $token", manifestRequest.headers["Authorization"])
        val paths = (1..3).map { server.takeRequest().url.encodedPath }
        assertEquals(
            listOf("news-0", "sports-0", "sports-1").map { "/api/catalog-v2/chunks/$run/$it.json" },
            paths,
        )
        assertEquals(3, progress.last().done)
        assertEquals(3, File(tmp.root, "catalog-v2-chunks").listFiles()!!.size)
    }

    @Test
    fun v2_reusesCachedChunksAndAnswers304WithCurrentSnapshot() = runBlocking {
        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news)), "ETag" to "e1"))
        server.enqueue(ok(news))
        server.enqueue(ok(manifest(descriptor("news", 0, news)), "ETag" to "e1"))
        val first = client().fetch()
        assertNotNull(first)
        // Segundo fetch: manifesto igual, chunk vem do cache (sem request).
        assertNotNull(client().fetch())
        assertEquals(3, server.requestCount)

        current = first
        server.enqueue(status(304))
        assertEquals(first, client().fetch())
        server.takeRequest()
        server.takeRequest()
        server.takeRequest()
        assertEquals("e1", server.takeRequest().headers["If-None-Match"])
    }

    @Test
    fun v2_304WithoutPublishedSnapshotReturnsNull() = runBlocking {
        File(tmp.root, "catalog-v2-manifest.etag").writeText("e1")
        current = null
        server.enqueue(status(304))
        assertNull(client().fetch())
    }

    @Test
    fun v2_keepsGatewayPathPrefixForChunks() = runBlocking {
        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news))))
        server.enqueue(ok(news))
        val base = server.url("/catalog").toString()
        assertNotNull(client(base).fetch())
        assertEquals("/catalog/api/catalog-v2/manifest", server.takeRequest().url.encodedPath)
        assertEquals("/catalog/api/catalog-v2/chunks/$run/news-0.json", server.takeRequest().url.encodedPath)
    }

    @Test
    fun v2_unavailableFallsBackToV1() = runBlocking {
        server.enqueue(status(404))
        server.enqueue(ok(v1Envelope()))
        val snapshot = client().fetch()
        assertEquals("published", snapshot?.origin)
        assertTrue(snapshot!!.channelCount > 0)
        server.takeRequest()
        assertEquals("/api/catalog-snapshot", server.takeRequest().url.encodedPath)
    }

    @Test
    fun v2_rejectsCorruptChunkAndV1FailureKeepsFallback() = runBlocking {
        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news, hash = "0".repeat(64)))))
        server.enqueue(ok(news))
        server.enqueue(status(503))
        assertNull(client().fetch())
        assertTrue(File(tmp.root, "catalog-v2-chunks").listFiles()!!.isEmpty())
    }

    @Test
    fun v2_rejectsTruncatedOversizedAndMismatchedChunks() = runBlocking {
        val news = chunk("news", 0)
        // Declarado maior que o servido: truncado.
        server.enqueue(ok(manifest(descriptor("news", 0, news, bytes = news.length + 10L))))
        server.enqueue(ok(news))
        server.enqueue(status(500))
        assertNull(client().fetch())
        // Servido maior que o declarado.
        server.enqueue(ok(manifest(descriptor("news", 0, news, bytes = 10))))
        server.enqueue(ok(news))
        server.enqueue(status(500))
        assertNull(client().fetch())
        // Chunk de outro run.
        val foreign = chunk("news", 0, runId = "outro")
        server.enqueue(ok(manifest(descriptor("news", 0, foreign))))
        server.enqueue(ok(foreign))
        server.enqueue(status(500))
        assertNull(client().fetch())
    }

    @Test
    fun v2_rejectsInvalidManifests() = runBlocking {
        val news = chunk("news", 0)
        val bad = listOf(
            manifest(descriptor("news", 0, news), contract = "outro"),
            manifest(),
            manifest(descriptor("news", 0, news, hash = "NAO-HEX")),
            manifest(descriptor("news", 0, news).replace("/api/catalog-v2/chunks/$run/", "/../../etc/")),
            "{nao json",
        )
        for (body in bad) {
            server.enqueue(ok(body))
            server.enqueue(status(500))
            assertNull(client().fetch())
        }
        server.enqueue(status(502))
        server.enqueue(status(500))
        assertNull(client().fetch())
    }

    @Test
    fun authenticationFailuresAreNotSwallowed() = runBlocking {
        for (code in listOf(401, 403)) {
            server.enqueue(status(code))
            try {
                client().fetch()
                fail("esperava CatalogAuthenticationException para HTTP $code")
            } catch (expected: CatalogAuthenticationException) {
                assertTrue(expected.message!!.contains("credencial"))
            }
        }
        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news))))
        server.enqueue(status(401))
        try {
            client().fetch()
            fail("chunk 401 deveria propagar")
        } catch (_: CatalogAuthenticationException) {
        }
        server.enqueue(status(404))
        server.enqueue(status(403))
        try {
            client().fetch()
            fail("v1 403 deveria propagar")
        } catch (_: CatalogAuthenticationException) {
        }
    }

    @Test
    fun v1_rejectsInvalidEnvelopesAndEndpoints() = runBlocking {
        assertNull(client("").fetch())
        assertNull(client("ftp://host.example").fetchPublishedSnapshotV1())
        assertNull(client("http://").fetchPublishedSnapshotV1())
        assertEquals(0, server.requestCount)
        val envelope = Json.parseToJsonElement(v1Envelope()).jsonObject
        val variants = listOf(
            envelope.toString().replace("\"ok\":true", "\"ok\":false"),
            envelope.toString().replace(PublishedCatalogClient.PUBLISHED_SNAPSHOT_CONTRACT, "outro"),
            """{"ok":true,"contract":"${PublishedCatalogClient.PUBLISHED_SNAPSHOT_CONTRACT}","run_id":"r"}""",
            """{"ok":true,"contract":"${PublishedCatalogClient.PUBLISHED_SNAPSHOT_CONTRACT}","run_id":""}""",
        )
        for (body in variants) {
            server.enqueue(ok(body))
            assertNull(client().fetchPublishedSnapshotV1())
        }
    }

    @Test
    fun v2_prunesOldInactiveChunksBeyondCacheLimit() = runBlocking {
        val cacheDir = File(tmp.root, "catalog-v2-chunks").apply { mkdirs() }
        val limit = PublishedCatalogClient.V2_CACHE_MAX_FILES
        repeat(limit + 5) { index ->
            File(cacheDir, "old$index.json").apply {
                writeText("{}")
                setLastModified(1_000L + index)
            }
        }
        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news))))
        server.enqueue(ok(news))
        assertNotNull(client().fetch())
        val remaining = cacheDir.listFiles { file -> file.extension == "json" }!!
        assertEquals(limit, remaining.size)
        assertTrue(remaining.any { it.name == "${sha256(news)}.json" })
        assertFalse(remaining.any { it.name == "old0.json" })
    }

    // ---- ATV-07: servidor que não responde -------------------------------

    @Test
    fun silentServerFailsFastWithReasonAndSkipsV1() = runBlocking {
        // Aceita a conexão e nunca responde: antes, o app esperava até 60 s por
        // chamada (v2 e depois v1) com o indicador girando.
        server.enqueue(MockResponse.Builder().onResponseStart(SocketEffect.Stall).build())
        server.enqueue(MockResponse.Builder().onResponseStart(SocketEffect.Stall).build())
        val client = PublishedCatalogClient(
            httpClient = OkHttpClient(),
            filesDir = tmp.root,
            baseUrl = { server.url("/").toString().trimEnd('/') },
            bearerToken = { "" },
            currentSnapshot = { null },
            onProgress = { progress += it },
            readTimeoutMs = 300,
        )
        val started = System.nanoTime()
        assertNull(client.fetch())
        val elapsedMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started)
        assertTrue("levou $elapsedMs ms", elapsedMs < 5_000)
        assertEquals("O servidor não respondeu a tempo.", client.lastFailure)
        // Host mudo: o v1 no mesmo host não é tentado.
        assertEquals(1, server.requestCount)
    }

    @Test
    fun totalDeadlineCutsADownloadThatDragsOn() = runBlocking {
        server.enqueue(
            ok(manifest(descriptor("news", 0, chunk("news", 0))))
                .newBuilder()
                .throttleBody(1, 1, TimeUnit.SECONDS)
                .build(),
        )
        val client = PublishedCatalogClient(
            httpClient = OkHttpClient(),
            filesDir = tmp.root,
            baseUrl = { server.url("/").toString().trimEnd('/') },
            bearerToken = { "" },
            currentSnapshot = { null },
            onProgress = { progress += it },
            totalDeadlineMs = 500,
        )
        val started = System.nanoTime()
        assertNull(client.fetch())
        assertTrue(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started) < 5_000)
        assertEquals("O servidor não terminou de responder a tempo.", client.lastFailure)
    }

    @Test
    fun noFailureIsReportedWithoutServerOrAfterSuccess() = runBlocking {
        val standalone = client(base = "")
        assertNull(standalone.fetch())
        assertNull(standalone.lastFailure)

        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news))))
        server.enqueue(ok(news))
        val online = client()
        assertNotNull(online.fetch())
        assertNull(online.lastFailure)
    }

    @Test
    fun failureMessagesNameTheCauseWithoutLeakingTheAddress() {
        val msg = PublishedCatalogClient.Companion::serverFailureMessage
        assertEquals("Endereço do servidor não encontrado.", msg(UnknownHostException("srv.example"), false))
        assertEquals("O servidor recusou a conexão ou está fora do ar.", msg(ConnectException("x"), false))
        assertEquals("O servidor não respondeu a tempo.", msg(SocketTimeoutException("x"), false))
        assertTrue(msg(SSLHandshakeException("x"), false).startsWith("Certificado do servidor recusado"))
        assertEquals("Servidor indisponível.", msg(java.io.IOException("HTTP 500"), false))
        assertEquals("Servidor indisponível.", msg(null, false))
        assertFalse(msg(UnknownHostException("srv.example"), false).contains("srv.example"))
        assertTrue(PublishedCatalogClient.isUnreachable(SocketTimeoutException()))
        assertFalse(PublishedCatalogClient.isUnreachable(java.io.IOException("HTTP 500")))
        assertFalse(PublishedCatalogClient.isUnreachable(null))
    }
}
