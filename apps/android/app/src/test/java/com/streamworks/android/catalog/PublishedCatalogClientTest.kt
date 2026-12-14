package com.streamworks.android.catalog

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import mockwebserver3.SocketEffect
import okhttp3.OkHttpClient
import okio.Buffer
import okio.GzipSink
import okio.buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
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
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLHandshakeException

/**
 * T3-REPO: o cliente do catálogo publicado contra um servidor HTTP local.
 *
 * Cobre o caminho v2 (manifesto + chunks com SHA-256), ETag/304, cache de
 * chunks e poda por run, prefixo de path do gateway, fallback para v1 só sem
 * v2 e em stream, e a recusa de credencial (401/403) sem fallback silencioso.
 */
class PublishedCatalogClientTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private lateinit var server: MockWebServer
    private val progress = mutableListOf<SyncProgress>()
    private var current: CatalogSnapshot? = null
    private var token = ""
    private val run = "run-1"
    private var scope = ""

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.close()
    }

    private fun client(
        base: String = server.url("/").toString().trimEnd('/'),
        v1MaxBytes: Int = PublishedCatalogClient.PUBLISHED_SNAPSHOT_MAX_BYTES,
        snapshot: () -> CatalogSnapshot? = { current },
    ) =
        PublishedCatalogClient(
            httpClient = OkHttpClient(),
            filesDir = tmp.root,
            baseUrl = { base },
            bearerToken = { token },
            currentSnapshot = snapshot,
            onProgress = { progress += it },
            v1MaxBytes = v1MaxBytes,
            countryScope = { scope },
        )

    private val etagFile get() = File(tmp.root, "catalog-v2-manifest.etag")
    private val chunkDir get() = File(tmp.root, "catalog-v2-chunks")

    private fun chunkFileNames(): Set<String> = chunkDir.listFiles().orEmpty().map { it.name }.toSet()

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
        runId: String = run,
    ): String =
        """{"id":"$category-$page","category":"$category","page":$page,"bytes":$bytes,""" +
            """"sha256":"$hash","path":"$prefix/api/catalog-v2/chunks/$runId/$category-$page.json"}"""

    private fun manifest(
        vararg descriptors: String,
        contract: String = PublishedCatalogClient.V2_MANIFEST_CONTRACT,
        runId: String = run,
        country: String? = null,
    ) =
        """{"ok":true,"contract":"$contract","run_id":"$runId",""" +
            (country?.let { """"country":"$it",""" } ?: "") +
            """"snapshot":{"builtAt":7,"sourceCount":2,"channelCount":3,"categories":[]},""" +
            """"chunks":[${descriptors.joinToString(",")}]}"""

    private fun ok(body: String, vararg headers: Pair<String, String>): MockResponse =
        MockResponse.Builder().code(200).body(body).apply {
            headers.forEach { (name, value) -> addHeader(name, value) }
        }.build()

    private fun status(code: Int) = MockResponse.Builder().code(code).build()

    private class Seen(val path: String, val ifNoneMatch: String?)

    private class Part(val category: String, val page: Int, val body: String)

    private val seen = CopyOnWriteArrayList<Seen>()

    private fun chunkPaths(runId: String, parts: List<Part>): List<String> =
        parts.map { "/api/catalog-v2/chunks/$runId/${it.category}-${it.page}.json" }

    /**
     * Servidor de um run, como o Control Room: 304 quando o `If-None-Match`
     * é o ETag vigente, manifesto e chunks do run, e o v1 só se [v1] vier.
     * Cada pedido fica em [seen] para os testes contarem downloads.
     */
    private fun serve(
        runId: String,
        etag: String?,
        parts: List<Part>,
        v1: MockResponse? = null,
        failing: Set<String> = emptySet(),
    ) {
        val body = manifest(
            *parts.map { descriptor(it.category, it.page, it.body, runId = runId) }.toTypedArray(),
            runId = runId,
        )
        val bodies = chunkPaths(runId, parts).zip(parts.map { it.body }).toMap()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.url.encodedPath
                val ifNoneMatch = request.headers["If-None-Match"]
                seen += Seen(path, ifNoneMatch)
                return when {
                    path == "/api/catalog-v2/manifest" && etag != null && ifNoneMatch == etag -> status(304)
                    path == "/api/catalog-v2/manifest" && etag != null -> ok(body, "ETag" to etag)
                    path == "/api/catalog-v2/manifest" -> ok(body)
                    path == "/api/catalog-snapshot" -> v1 ?: status(404)
                    path in failing -> status(500)
                    else -> bodies[path]?.let { ok(it) } ?: status(404)
                }
            }
        }
    }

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
        // ATV-15: o ETag fica guardado com o run que ele descreve.
        assertEquals(listOf("\"v1\"", run), etagFile.readLines())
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

    // ---- ATV-15: ETag, poda por run e teto do v1 --------------------------

    @Test
    fun v2_unreadableLocalCacheRefetchesV2WithoutEtagAndNeverAsksV1() = runBlocking {
        val parts = listOf(Part("news", 0, chunk("news", 0)), Part("sports", 0, chunk("sports", 0)))
        serve(run, "\"e1\"", parts, v1 = ok(v1Envelope()))
        val first = requireNotNull(client().fetch())
        // catalog.json truncado: a abertura fica só com o recorte da tela
        // inicial, e o ETag guardado ainda faria o servidor responder 304.
        current = first.copy(partial = true)
        seen.clear()

        val again = client().fetch()

        // Um pedido só: manifesto sem If-None-Match. Nada de v1 em memória e
        // nenhum chunk baixado de novo (os do disco conferem pelo SHA-256).
        assertEquals(listOf("/api/catalog-v2/manifest"), seen.map { it.path })
        assertNull(seen.single().ifNoneMatch)
        assertEquals(run, again?.runId)
        assertEquals("published", again?.origin)
        assertFalse(again!!.partial)
        assertEquals(first.brandsByCategory, again.brandsByCategory)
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
    fun v2_rejectsCorruptChunkWithoutAskingV1() = runBlocking {
        val news = chunk("news", 0)
        server.enqueue(ok(manifest(descriptor("news", 0, news, hash = "0".repeat(64)))))
        server.enqueue(ok(news))
        assertNull(client().fetch())
        assertEquals(2, server.requestCount)
        assertTrue(File(tmp.root, "catalog-v2-chunks").listFiles()!!.isEmpty())
    }

    @Test
    fun v2_rejectsTruncatedOversizedAndMismatchedChunks() = runBlocking {
        val news = chunk("news", 0)
        // Declarado maior que o servido: truncado.
        server.enqueue(ok(manifest(descriptor("news", 0, news, bytes = news.length + 10L))))
        server.enqueue(ok(news))
        assertNull(client().fetch())
        // Servido maior que o declarado.
        server.enqueue(ok(manifest(descriptor("news", 0, news, bytes = 10))))
        server.enqueue(ok(news))
        assertNull(client().fetch())
        // Chunk de outro run.
        val foreign = chunk("news", 0, runId = "outro")
        server.enqueue(ok(manifest(descriptor("news", 0, foreign))))
        server.enqueue(ok(foreign))
        assertNull(client().fetch())
        // Manifesto e chunk de cada caso; o v1 nunca é pedido.
        assertEquals(6, server.requestCount)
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
            assertNull(client().fetch())
        }
        server.enqueue(status(502))
        assertNull(client().fetch())
        // Só os manifestos: nenhum chunk e nenhum v1.
        assertEquals(bad.size + 1, server.requestCount)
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
    fun v2_keepsOnlyTheCurrentRunChunksAfterThreeRuns() = runBlocking {
        val runs = listOf(
            "run-a" to listOf("news" to 0, "sports" to 0, "sports" to 1),
            "run-b" to listOf("news" to 0, "sports" to 0),
            "run-c" to listOf("kids" to 0, "news" to 0),
        )
        // Sobra de uma sincronização que o sistema matou no meio, e o que
        // não é do cache: arquivo de outra extensão e subdiretório ficam.
        chunkDir.mkdirs()
        val leftover = File(chunkDir, ".${"0".repeat(64)}.morto.tmp").apply { writeText("x".repeat(4096)) }
        val foreign = File(chunkDir, "notas.txt").apply { writeText("fica") }
        val nested = File(chunkDir, "outro.json").apply { mkdirs() }
        File(nested, "dentro.tmp").writeText("fica")
        var lastParts = emptyList<Part>()
        runs.forEachIndexed { index, (runId, pages) ->
            lastParts = pages.map { (category, page) -> Part(category, page, chunk(category, page, runId)) }
            serve(runId, "\"e$index\"", lastParts)
            seen.clear()
            current = requireNotNull(client().fetch())
            assertEquals(runId, current?.runId)
            // Manifesto mais um download por chunk: nada do run anterior serve.
            assertEquals(1 + lastParts.size, seen.size)
        }

        assertEquals(
            lastParts.map { "${sha256(it.body)}.json" }.toSet() + setOf(foreign.name, nested.name),
            chunkFileNames(),
        )
        assertFalse(leftover.exists())
        assertEquals("fica", foreign.readText())
        assertTrue(File(nested, "dentro.tmp").isFile)
        val declared = lastParts.sumOf { it.body.toByteArray().size.toLong() }
        val onDisk = chunkDir.listFiles { file -> file.extension == "json" && file.isFile }!!.sumOf { it.length() }
        assertTrue("$onDisk bytes para $declared declarados", onDisk <= declared * 12 / 10)
        assertEquals(listOf("\"e2\"", "run-c"), etagFile.readLines())
    }

    @Test
    fun v2_reusesUnchangedChunkAndDropsTheOneThatLeftTheManifest() = runBlocking {
        // O corpo do chunk leva o run_id, então chunk idêntico só existe
        // dentro do mesmo run: é o manifesto do run que muda de páginas.
        val news = Part("news", 0, chunk("news", 0))
        val sports = Part("sports", 0, chunk("sports", 0))
        val kids = Part("kids", 0, chunk("kids", 0))
        serve(run, "\"e1\"", listOf(news, sports))
        current = requireNotNull(client().fetch())
        assertEquals(setOf(news, sports).map { "${sha256(it.body)}.json" }.toSet(), chunkFileNames())

        serve(run, "\"e2\"", listOf(news, kids))
        seen.clear()
        val second = requireNotNull(client().fetch())

        assertEquals(
            listOf("/api/catalog-v2/manifest") + chunkPaths(run, listOf(kids)),
            seen.map { it.path },
        )
        assertEquals("\"e1\"", seen.first().ifNoneMatch)
        assertEquals(setOf("kids", "news"), second.brandsByCategory.keys)
        assertEquals(setOf(news, kids).map { "${sha256(it.body)}.json" }.toSet(), chunkFileNames())
    }

    @Test
    fun v2_interruptedSyncKeepsPreviousRunChunksAndEtag() = runBlocking {
        val old = listOf(Part("news", 0, chunk("news", 0, "run-a")), Part("sports", 0, chunk("sports", 0, "run-a")))
        serve("run-a", "\"ea\"", old)
        val first = requireNotNull(client().fetch())
        current = first
        val oldFiles = chunkFileNames()

        val new = listOf(Part("news", 0, chunk("news", 0, "run-b")), Part("sports", 0, chunk("sports", 0, "run-b")))
        // O segundo chunk do run novo falha no meio da sincronização.
        // O v1 responderia, mas falha no meio do v2 não é "servidor sem v2".
        serve("run-b", "\"eb\"", new, v1 = ok(v1Envelope()), failing = setOf(chunkPaths("run-b", new)[1]))
        seen.clear()
        val broken = client()
        assertNull(broken.fetch())
        assertEquals("Servidor indisponível.", broken.lastFailure)
        assertEquals(listOf("/api/catalog-v2/manifest") + chunkPaths("run-b", new), seen.map { it.path })

        // O run anterior continua inteiro no disco e o ETag ainda é dele:
        // a próxima abertura segue com o catálogo que já tinha.
        assertTrue(chunkFileNames().containsAll(oldFiles))
        assertEquals(oldFiles + "${sha256(new[0].body)}.json", chunkFileNames())
        assertEquals(listOf("\"ea\"", "run-a"), etagFile.readLines())
        serve("run-a", "\"ea\"", old)
        seen.clear()
        assertSame(first, client().fetch())
        assertEquals(listOf("\"ea\""), seen.map { it.ifNoneMatch })

        // Servidor de volta com o run novo: só o chunk que faltou é baixado,
        // e aí sim os do run anterior saem.
        serve("run-b", "\"eb\"", new)
        seen.clear()
        assertEquals("run-b", client().fetch()?.runId)
        assertEquals(
            listOf("/api/catalog-v2/manifest", chunkPaths("run-b", new)[1]),
            seen.map { it.path },
        )
        assertEquals(new.map { "${sha256(it.body)}.json" }.toSet(), chunkFileNames())
        assertEquals(listOf("\"eb\"", "run-b"), etagFile.readLines())
    }

    @Test
    fun v2_legacyEtagFileWithoutRunCostsOneRefetchThenSteady304() = runBlocking {
        val parts = listOf(Part("news", 0, chunk("news", 0)))
        serve(run, "\"e1\"", parts)
        current = requireNotNull(client().fetch())
        // Arquivo como a versão anterior gravava: só o ETag.
        etagFile.writeText("\"e1\"")
        seen.clear()

        val refetched = requireNotNull(client().fetch())
        assertEquals(listOf<String?>(null), seen.map { it.ifNoneMatch })
        assertEquals(listOf("/api/catalog-v2/manifest"), seen.map { it.path })
        assertEquals(listOf("\"e1\"", run), etagFile.readLines())

        current = refetched
        seen.clear()
        repeat(2) { assertSame(refetched, client().fetch()) }
        assertEquals(listOf("\"e1\"", "\"e1\""), seen.map { it.ifNoneMatch })
        assertEquals(listOf("/api/catalog-v2/manifest", "/api/catalog-v2/manifest"), seen.map { it.path })
    }

    @Test
    fun v2_etagOfAnotherRunIsNotSent() = runBlocking {
        val parts = listOf(Part("news", 0, chunk("news", 0)))
        serve(run, "\"e1\"", parts)
        val first = requireNotNull(client().fetch())
        // catalog.json de um run mais antigo que o ETag guardado.
        current = first.copy(runId = "run-0")
        seen.clear()
        assertEquals(run, client().fetch()?.runId)
        assertEquals(listOf<String?>(null), seen.map { it.ifNoneMatch })
    }

    @Test
    fun v2_304WithoutUsableSnapshotRetriesOnceWithoutEtag() = runBlocking {
        val parts = listOf(Part("news", 0, chunk("news", 0)))
        serve(run, "\"e1\"", parts, v1 = ok(v1Envelope()))
        val first = requireNotNull(client().fetch())
        seen.clear()
        // O snapshot some entre montar o pedido e chegar o 304.
        var reads = 0
        val racing = client(snapshot = { if (reads++ == 0) first else null })

        val again = racing.fetch()

        assertEquals(listOf("\"e1\"", null), seen.map { it.ifNoneMatch })
        assertEquals(listOf("/api/catalog-v2/manifest", "/api/catalog-v2/manifest"), seen.map { it.path })
        assertEquals(run, again?.runId)
        assertNull(racing.lastFailure)
        assertEquals(listOf("\"e1\"", run), etagFile.readLines())
    }

    @Test
    fun v2_304ToAnUnconditionalRequestIsAServerFailure() = runBlocking {
        etagFile.writeText("e1")
        current = null
        server.enqueue(status(304))
        val client = client()
        assertNull(client.fetch())
        assertEquals("Servidor indisponível.", client.lastFailure)
        assertNull(server.takeRequest().headers["If-None-Match"])
        // Nem o v1: o servidor tem o v2, só respondeu errado.
        assertEquals(1, server.requestCount)
    }

    @Test
    fun v2_manifestWithoutEtagForgetsTheStoredOne() = runBlocking {
        val parts = listOf(Part("news", 0, chunk("news", 0)))
        serve(run, "\"e1\"", parts)
        current = requireNotNull(client().fetch())
        assertTrue(etagFile.isFile)
        serve("run-2", null, listOf(Part("news", 0, chunk("news", 0, "run-2"))))
        assertEquals("run-2", client().fetch()?.runId)
        assertFalse(etagFile.exists())
    }

    @Test
    fun v2_304ForAnotherRunThanTheOneInMemoryRetriesWithoutEtag() = runBlocking {
        val parts = listOf(Part("news", 0, chunk("news", 0)))
        serve(run, "\"e1\"", parts, v1 = ok(v1Envelope()))
        val first = requireNotNull(client().fetch())
        seen.clear()
        // Entre o pedido e o 304, a tela passou a ter o snapshot de outro run.
        val other = first.copy(runId = "run-outro")
        var reads = 0
        val racing = client(snapshot = { if (reads++ == 0) first else other })

        val again = requireNotNull(racing.fetch())

        assertEquals(listOf("\"e1\"", null), seen.map { it.ifNoneMatch })
        assertEquals(listOf("/api/catalog-v2/manifest", "/api/catalog-v2/manifest"), seen.map { it.path })
        assertEquals(run, again.runId)
        assertFalse(again === other)
    }

    @Test
    fun v2_etagWriteFailureStillReturnsTheSnapshotAndPrunes() = runBlocking {
        // O caminho do ETag é um diretório com conteúdo: nem grava nem apaga.
        etagFile.mkdirs()
        File(etagFile, "ocupado").writeText("x")
        chunkDir.mkdirs()
        val stale = File(chunkDir, "${"a".repeat(64)}.json").apply { writeText("{}") }
        val parts = listOf(Part("news", 0, chunk("news", 0)))
        serve(run, "\"e1\"", parts, v1 = ok(v1Envelope()))

        val client = client()
        val snapshot = client.fetch()

        assertEquals(run, snapshot?.runId)
        assertNull(client.lastFailure)
        assertFalse(stale.exists())
        assertEquals(setOf("${sha256(parts[0].body)}.json"), chunkFileNames())
        assertEquals(listOf("/api/catalog-v2/manifest") + chunkPaths(run, parts), seen.map { it.path })
        assertTrue(etagFile.isDirectory)
    }

    @Test
    fun v2_rejectsRunIdThatLeavesTheChunksPath() = runBlocking {
        for (runId in listOf("../x", "a/b", "a..b", ".oculto", "a%2e%2e", "r".repeat(129))) {
            val parts = listOf(Part("news", 0, chunk("news", 0, runId)))
            serve(runId, null, parts, v1 = ok(v1Envelope()))
            seen.clear()
            val client = client()
            assertNull("run_id $runId", client.fetch())
            // Só o manifesto: nenhum chunk pedido e nenhum v1.
            assertEquals(listOf("/api/catalog-v2/manifest"), seen.map { it.path })
            assertEquals("Servidor indisponível.", client.lastFailure)
        }
        assertFalse(chunkDir.exists())
    }

    // ---- ATV-15: v1 em stream, só para servidor sem v2 --------------------

    private val sizeLimitMessage = "O catálogo do servidor passa do limite de tamanho do app."

    // ---- ATV-14: recorte por país ----------------------------------------

    /** Chunk de um recorte, com o id prefixado pelo país como o servidor emite. */
    private fun scopedDescriptor(country: String, category: String, body: String): String =
        """{"id":"$country.$category","category":"$category","page":0,"bytes":${body.toByteArray().size},""" +
            """"sha256":"${sha256(body)}","path":"/api/catalog-v2/chunks/$run/$country.$category"}"""

    private fun group(key: String): String =
        """{"key":"$key","display_name":"$key","brand":"$key","variants":[],""" +
            """"primary":{"id":"$key","title":"$key","url":"https://stream.example/$key"}}"""

    private fun scopedChunk(category: String, key: String): String =
        """{"contract":"${PublishedCatalogClient.V2_CHUNK_CONTRACT}","run_id":"$run",""" +
            """"category":"$category","page":0,"groups":[${group(key)}],"brands":[]}"""

    /**
     * Servidor com recorte por país: o catálogo inteiro tem dois chunks e o
     * de cada país em [countries], um. Com [supportsScope] falso ele ignora
     * `?country=` como um servidor anterior ao recorte.
     */
    private fun serveScoped(countries: Set<String> = setOf("BR"), supportsScope: Boolean = true) {
        val all = listOf("news" to scopedChunk("news", "todos-news"), "sports" to scopedChunk("sports", "todos-sports"))
        val allManifest = manifest(*all.map { (category, body) -> descriptor(category, 0, body) }.toTypedArray())
        val bodies = all.associate { (category, body) -> "/api/catalog-v2/chunks/$run/$category-0.json" to body }.toMutableMap()
        val manifests = mutableMapOf("" to allManifest)
        for (country in countries) {
            val body = scopedChunk("news", "so-$country")
            bodies["/api/catalog-v2/chunks/$run/$country.news"] = body
            manifests[country] = manifest(scopedDescriptor(country, "news", body), country = country)
        }
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.url.encodedPath
                val query = request.url.encodedQuery
                val ifNoneMatch = request.headers["If-None-Match"]
                seen += Seen(if (query == null) path else "$path?$query", ifNoneMatch)
                if (path != "/api/catalog-v2/manifest") return bodies[path]?.let { ok(it) } ?: status(404)
                val country = if (supportsScope) request.url.queryParameter("country").orEmpty() else ""
                val body = manifests[country] ?: return status(400)
                val etag = "\"etag-${country.ifEmpty { "todos" }}\""
                return if (ifNoneMatch == etag) status(304) else ok(body, "ETag" to etag)
            }
        }
    }

    private fun keys(snapshot: CatalogSnapshot?): Set<String> =
        snapshot?.groupsByCategory.orEmpty().values.flatten().map { it.key }.toSet()

    @Test
    fun scope_asksTheCountryAndKeepsTheScopeTheServerEchoed() = runBlocking {
        serveScoped()
        scope = " br "
        val published = client()

        val snapshot = requireNotNull(published.fetch())

        assertEquals(
            listOf("/api/catalog-v2/manifest?country=BR", "/api/catalog-v2/chunks/$run/BR.news"),
            seen.map { it.path },
        )
        assertEquals("BR", snapshot.scope)
        assertEquals(setOf("so-BR"), keys(snapshot))
        assertFalse(published.scopeIgnoredByServer)
        // ETag, run, escopo pedido e escopo entregue.
        assertEquals(listOf("\"etag-BR\"", run, "BR", "BR"), etagFile.readLines())
    }

    @Test
    fun scope_thatIsNotACountryCodeAsksForEverything() = runBlocking {
        serveScoped()
        for (invalid in listOf("BRA", "B", "1x", "b r")) {
            seen.clear()
            scope = invalid
            val published = client()
            val snapshot = requireNotNull(published.fetch())
            assertEquals("/api/catalog-v2/manifest", seen.first().path)
            assertEquals("", snapshot.scope)
            assertFalse(published.scopeIgnoredByServer)
        }
    }

    @Test
    fun scope_rejectsAManifestOfAnotherScope() = runBlocking {
        val body = scopedChunk("news", "so-PT")
        // Pediu Brasil e veio Portugal.
        scope = "BR"
        server.enqueue(ok(manifest(scopedDescriptor("PT", "news", body), country = "PT")))
        assertNull(client().fetch())
        // Não pediu recorte e veio um.
        scope = ""
        server.enqueue(ok(manifest(scopedDescriptor("BR", "news", body), country = "BR")))
        assertNull(client().fetch())
        // Só os dois manifestos: nenhum chunk baixado, nenhum v1, nada guardado.
        assertEquals(2, server.requestCount)
        assertFalse(etagFile.exists())
        assertTrue(chunkFileNames().isEmpty())
    }

    @Test
    fun scope_oldServerThatIgnoresTheParameterIsAcceptedAsFullCatalogAndFlagged() = runBlocking {
        serveScoped(supportsScope = false)
        scope = "BR"
        val published = client()

        val snapshot = requireNotNull(published.fetch())

        // Uma sincronização só, sem repetir o pedido: manifesto e os dois chunks.
        assertEquals(3, seen.size)
        assertEquals("/api/catalog-v2/manifest?country=BR", seen.first().path)
        assertEquals("", snapshot.scope)
        assertEquals(setOf("todos-news", "todos-sports"), keys(snapshot))
        assertTrue(published.scopeIgnoredByServer)

        // Na abertura seguinte o 304 devolve o mesmo catálogo e o aviso continua.
        current = snapshot
        seen.clear()
        val again = client()
        assertSame(snapshot, again.fetch())
        assertEquals("\"etag-todos\"", seen.single().ifNoneMatch)
        assertTrue(again.scopeIgnoredByServer)

        // Sem recorte pedido não há o que avisar.
        scope = ""
        val everything = client()
        assertNotNull(everything.fetch())
        assertFalse(everything.scopeIgnoredByServer)
    }

    @Test
    fun scope_etagIsNeverSentForAnotherScope() = runBlocking {
        serveScoped()
        val all = requireNotNull(client().fetch())
        assertEquals(listOf("\"etag-todos\"", run), etagFile.readLines())
        current = all

        // Todos -> Brasil: o ETag do catálogo inteiro não vai no pedido.
        scope = "BR"
        seen.clear()
        val brazil = requireNotNull(client().fetch())
        assertEquals("/api/catalog-v2/manifest?country=BR", seen.first().path)
        assertNull(seen.first().ifNoneMatch)
        assertEquals("BR", brazil.scope)
        current = brazil

        // Mesmo escopo de novo: agora o ETag do recorte vale e vem 304.
        seen.clear()
        assertSame(brazil, client().fetch())
        assertEquals("\"etag-BR\"", seen.single().ifNoneMatch)

        // Brasil -> todos: o ETag do recorte também não vai.
        scope = ""
        seen.clear()
        val back = requireNotNull(client().fetch())
        assertEquals("/api/catalog-v2/manifest", seen.first().path)
        assertNull(seen.first().ifNoneMatch)
        assertEquals("", back.scope)
        assertEquals(setOf("todos-news", "todos-sports"), keys(back))
    }

    @Test
    fun scope_etagOfAScopeIsNotSentWhileTheOtherCatalogIsStillOnScreen() = runBlocking {
        serveScoped()
        val all = requireNotNull(client().fetch())
        scope = "BR"
        assertNotNull(client().fetch())
        // A gravação do recorte falhou: a tela continua com o catálogo inteiro
        // do mesmo run, que o ETag do recorte não descreve.
        current = all
        seen.clear()

        val brazil = requireNotNull(client().fetch())

        assertNull(seen.first().ifNoneMatch)
        assertEquals("BR", brazil.scope)
    }

    @Test
    fun scope_changeDropsTheStoredEtagEvenWhenTheNewSyncFails() = runBlocking {
        serveScoped(countries = emptySet())
        current = requireNotNull(client().fetch())
        assertTrue(etagFile.exists())

        // O servidor recusa o país (400): o ETag do outro escopo já saiu.
        scope = "BR"
        assertNull(client().fetch())
        assertFalse(etagFile.exists())
    }

    @Test
    fun scope_changePrunesTheChunksOfTheOtherScope() = runBlocking {
        serveScoped()
        assertNotNull(client().fetch())
        val allChunks = chunkFileNames()
        assertEquals(2, allChunks.size)

        scope = "BR"
        assertNotNull(client().fetch())

        val brazilChunks = chunkFileNames()
        assertEquals(setOf(sha256(scopedChunk("news", "so-BR")) + ".json"), brazilChunks)
        assertTrue(brazilChunks.intersect(allChunks).isEmpty())

        // De volta a todos: os do recorte saem e os dois voltam a ser baixados.
        scope = ""
        seen.clear()
        assertNotNull(client().fetch())
        assertEquals(allChunks, chunkFileNames())
        assertEquals(3, seen.size)
    }

    @Test
    fun scope_twoLineEtagFileFromThePreviousVersionMeansAllCountries() = runBlocking {
        serveScoped()
        current = requireNotNull(client().fetch())
        etagFile.writeText("\"etag-todos\"\n$run\n")
        seen.clear()

        assertSame(current, client().fetch())
        assertEquals("\"etag-todos\"", seen.single().ifNoneMatch)

        scope = "BR"
        seen.clear()
        assertNotNull(client().fetch())
        assertNull(seen.first().ifNoneMatch)
        assertEquals(listOf("\"etag-BR\"", run, "BR", "BR"), etagFile.readLines())
    }

    /** Servidor com recorte que não tem canais de [missing]: 404 `country_not_available`. */
    private fun serveWithoutCountry(missing: String, errorBody: String? = null) {
        val all = scopedChunk("news", "todos-news")
        val allManifest = manifest(descriptor("news", 0, all))
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.url.encodedPath
                val query = request.url.encodedQuery
                val ifNoneMatch = request.headers["If-None-Match"]
                seen += Seen(if (query == null) path else "$path?$query", ifNoneMatch)
                return when {
                    path == "/api/catalog-v2/manifest" && request.url.queryParameter("country") == missing ->
                        MockResponse.Builder().code(404).body(
                            errorBody ?: """{"ok":false,"error":"country_not_available","country":"$missing"}""",
                        ).build()
                    path == "/api/catalog-v2/manifest" && ifNoneMatch == "\"etag-todos\"" -> status(304)
                    path == "/api/catalog-v2/manifest" -> ok(allManifest, "ETag" to "\"etag-todos\"")
                    path == "/api/catalog-v2/chunks/$run/news-0.json" -> ok(all)
                    else -> status(404)
                }
            }
        }
    }

    @Test
    fun scope_countryWithoutChannelsFallsBackToTheFullCatalogOnce() = runBlocking {
        serveWithoutCountry("BR")
        scope = "BR"
        val published = client()

        val snapshot = requireNotNull(published.fetch())

        // Recorte recusado, catálogo inteiro pedido uma vez, um chunk. Sem v1.
        assertEquals(
            listOf(
                "/api/catalog-v2/manifest?country=BR",
                "/api/catalog-v2/manifest",
                "/api/catalog-v2/chunks/$run/news-0.json",
            ),
            seen.map { it.path },
        )
        assertEquals("", snapshot.scope)
        assertEquals(setOf("todos-news"), keys(snapshot))
        assertEquals(ScopeFallback.COUNTRY_WITHOUT_CHANNELS, published.scopeFallback)
        assertTrue(published.scopeIgnoredByServer)
        assertNull(published.lastFailure)
        // ETag guardado para o escopo pedido, com o entregue vazio.
        assertEquals(listOf("\"etag-todos\"", run, "BR", ""), etagFile.readLines())

        // Próxima abertura: dois pedidos pequenos, o segundo responde 304.
        current = snapshot
        seen.clear()
        val again = client()
        assertSame(snapshot, again.fetch())
        assertEquals(listOf("/api/catalog-v2/manifest?country=BR", "/api/catalog-v2/manifest"), seen.map { it.path })
        assertEquals("\"etag-todos\"", seen.last().ifNoneMatch)
        assertEquals(ScopeFallback.COUNTRY_WITHOUT_CHANNELS, again.scopeFallback)
    }

    @Test
    fun scope_plain404StillMeansServerWithoutV2() = runBlocking {
        // 404 sem o código do recorte: nada de pedir o manifesto sem país.
        for (body in listOf("""{"ok":false,"error":"outra coisa"}""", "não é JSON", "")) {
            seen.clear()
            serveWithoutCountry("BR", errorBody = body)
            scope = "BR"
            val published = client()
            assertNull(published.fetch())
            assertEquals(
                listOf("/api/catalog-v2/manifest?country=BR", "/api/catalog-snapshot"),
                seen.map { it.path },
            )
        }
    }

    @Test
    fun scope_manifestWithoutChunksIsRejectedAndKeepsWhatIsOnScreen() = runBlocking {
        serveScoped()
        val all = requireNotNull(client().fetch())
        current = all
        val before = chunkFileNames()
        scope = "BR"
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                seen += Seen(request.url.encodedPath, request.headers["If-None-Match"])
                return ok(manifest(country = "BR"), "ETag" to "\"etag-vazio\"")
            }
        }
        seen.clear()
        val published = client()

        assertNull(published.fetch())

        // Um pedido só: sem v1, sem catálogo inteiro, sem repetir.
        assertEquals(1, seen.size)
        assertNotNull(published.lastFailure)
        assertEquals(before, chunkFileNames())
        // O ETag do outro escopo saiu e o do manifesto recusado não entrou.
        assertFalse(etagFile.exists())
    }

    @Test
    fun scope_v1FallbackIsTheFullCatalogAndFlagged() = runBlocking {
        scope = "BR"
        server.enqueue(status(404))
        server.enqueue(ok(v1Envelope()))
        val published = client()

        val snapshot = requireNotNull(published.fetch())

        assertEquals("", snapshot.scope)
        assertTrue(published.scopeIgnoredByServer)
        assertEquals(ScopeFallback.SERVER_WITHOUT_SCOPE, published.scopeFallback)
        assertEquals("country=BR", server.takeRequest().url.encodedQuery)
        assertNull(server.takeRequest().url.encodedQuery)
    }

    private fun gzip(text: String): Buffer {
        val buffer = Buffer()
        GzipSink(buffer).buffer().use { it.writeUtf8(text) }
        return buffer
    }

    @Test
    fun v1_refusesDeclaredLengthAboveTheLimit() = runBlocking {
        // Corpo válido, um byte acima do limite: sem a recusa ele viraria catálogo.
        val body = v1Envelope()
        val size = body.toByteArray().size
        server.enqueue(status(404))
        server.enqueue(ok(body))
        val refused = client(v1MaxBytes = size - 1)
        assertNull(refused.fetch())
        assertEquals(sizeLimitMessage, refused.lastFailure)

        server.enqueue(status(404))
        server.enqueue(ok(body))
        val accepted = client(v1MaxBytes = size)
        assertEquals("published", accepted.fetch()?.origin)
        assertNull(accepted.lastFailure)
    }

    @Test
    fun v1_refusesBodyAboveTheLimitMidStreamWithoutContentLength() = runBlocking {
        val body = v1Envelope()
        val size = body.toByteArray().size
        server.enqueue(status(404))
        server.enqueue(MockResponse.Builder().code(200).chunkedBody(body, 256).build())
        val refused = client(v1MaxBytes = size - 1)
        assertNull(refused.fetch())
        assertEquals(sizeLimitMessage, refused.lastFailure)

        // O mesmo corpo, sem Content-Length, dentro do limite: é lido em stream.
        server.enqueue(status(404))
        server.enqueue(MockResponse.Builder().code(200).chunkedBody(body, 256).build())
        val accepted = client(v1MaxBytes = size)
        assertTrue(accepted.fetch()!!.channelCount > 0)
    }

    @Test
    fun v1_gzipBodyIsDecodedAndTheLimitCountsDecompressedBytes() = runBlocking {
        val body = v1Envelope()
        val size = body.toByteArray().size
        val compressed = gzip(body).size
        assertTrue("$compressed bytes comprimidos para $size", compressed < size - 1)

        server.enqueue(status(404))
        server.enqueue(MockResponse.Builder().code(200).addHeader("Content-Encoding", "gzip").body(gzip(body)).build())
        val snapshot = client().fetch()
        assertEquals("published", snapshot?.origin)
        assertTrue(snapshot!!.channelCount > 0)
        server.takeRequest()
        val v1Request = server.takeRequest()
        assertEquals("/api/catalog-snapshot", v1Request.url.encodedPath)
        assertEquals("gzip", v1Request.headers["Accept-Encoding"])

        // Comprimido cabe no limite; descomprimido, não.
        server.enqueue(status(404))
        server.enqueue(MockResponse.Builder().code(200).addHeader("Content-Encoding", "gzip").body(gzip(body)).build())
        val refused = client(v1MaxBytes = size - 1)
        assertNull(refused.fetch())
        assertEquals(sizeLimitMessage, refused.lastFailure)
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
