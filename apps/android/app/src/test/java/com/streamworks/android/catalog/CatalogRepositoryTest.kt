package com.streamworks.android.catalog

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.data.DiagnosticsLogger
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.shadows.ShadowNetworkCapabilities
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.CopyOnWriteArrayList

/**
 * COV-09: o repositório inteiro, do pedido HTTP ao arquivo de cache, contra um
 * servidor local. Nenhuma fonte embarcada é consultada.
 */
@RunWith(AndroidJUnit4::class)
class CatalogRepositoryTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val server = MockWebServer()
    private val asked = CopyOnWriteArrayList<RecordedRequest>()
    private val answers = mutableMapOf<String, () -> MockResponse>()
    private val cache get() = File(context.filesDir, "catalog.json")
    private val slice get() = File(context.filesDir, "catalog-home.json")

    @Before
    fun setUp() {
        DiagnosticsLogger.install(context)
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                asked += request
                return answers[request.url.encodedPath]?.invoke() ?: status(404)
            }
        }
        server.start()
        // Rede validada: sem isto a sincronização espera até 20 s por uma.
        val connectivity = context.getSystemService(ConnectivityManager::class.java)
        val capabilities = ShadowNetworkCapabilities.newInstance()
        shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
        shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        shadowOf(connectivity).setNetworkCapabilities(connectivity.activeNetwork, capabilities)
    }

    @After
    fun tearDown() = server.close()

    private fun status(code: Int) = MockResponse.Builder().code(code).build()
    private fun ok(body: String) = MockResponse.Builder().code(200).body(body).build()

    private fun source(name: String, path: String = "/$name.m3u") =
        SourceSpec(name = name, url = server.url(path).toString(), group = "brasil")

    private fun standalone(vararg sources: SourceSpec) =
        CatalogRepository(context, loadSources = { sources.toList() })

    private fun playlist(vararg channels: Pair<String, String>) =
        channels.joinToString("\n", prefix = "#EXTM3U\n") { (title, url) ->
            "#EXTINF:-1 tvg-id=\"$title\" group-title=\"Notícias\",$title\n$url"
        }

    private fun titles(snapshot: CatalogSnapshot) =
        snapshot.groupsByCategory.values.flatten().map { it.display_name }.toSet()

    private fun snapshot(groups: Int = 1, run: String = "") = CatalogSnapshot(
        builtAt = 1, sourceCount = 1, channelCount = groups,
        categories = listOf(Category("news", "Notícias", groups)),
        groupsByCategory = mapOf(
            "news" to (1..groups).map { number ->
                val variant = ChannelVariant("c$number", "Canal $number", "https://fixture.invalid/$number.m3u8")
                ChannelGroup("c$number", "Canal $number", "", primary = variant, variants = listOf(variant))
            },
        ),
        brandsByCategory = mapOf("news" to listOf(Brand("Marca", 1))),
        runId = run,
        origin = if (run.isEmpty()) "embedded" else "published",
    )

    private fun store(snapshot: CatalogSnapshot) =
        cache.writeText(Json.encodeToString(CatalogSnapshot.serializer(), snapshot))

    private fun publish(run: String) {
        val variant = """{"id":"p1","title":"Publicado","url":"https://fixture.invalid/p.m3u8"}"""
        val group = """{"key":"p1","display_name":"Publicado","brand":"","primary":$variant,"variants":[$variant]}"""
        val chunk = """{"contract":"${PublishedCatalogClient.V2_CHUNK_CONTRACT}","run_id":"$run","category":"news","page":0,"groups":[$group],"brands":[]}"""
        val hash = MessageDigest.getInstance("SHA-256").digest(chunk.toByteArray()).joinToString("") { "%02x".format(it) }
        val path = "/api/catalog-v2/chunks/$run/news-0.json"
        val manifest = """{"ok":true,"contract":"${PublishedCatalogClient.V2_MANIFEST_CONTRACT}","run_id":"$run",""" +
            """"snapshot":{"builtAt":7,"sourceCount":2,"channelCount":1,"categories":[{"slug":"news","title":"Notícias","count":1}]},""" +
            """"chunks":[{"id":"news-0","category":"news","page":0,"bytes":${chunk.toByteArray().size},"sha256":"$hash","path":"$path"}]}"""
        answers["/api/catalog-v2/manifest"] = { ok(manifest) }
        answers[path] = { ok(chunk) }
    }

    @Test
    fun catalogStaysOnScreenWhenTheCacheCannotBeWritten() = runBlocking<Unit> {
        // Pasta no lugar do arquivo temporário: a gravação falha como em disco cheio.
        java.io.File(context.filesDir, "catalog.json.new/ocupado").mkdirs()
        answers["/lista.m3u"] = { ok(playlist("Canal Local" to "https://fixture.invalid/l.m3u8")) }
        val repo = standalone(source("lista"))
        assertTrue(repo.sync().isSuccess)
        assertEquals(setOf("Canal Local"), titles(repo.snapshot.value!!))
        assertEquals(SyncPhase.DONE, repo.progress.value.phase)
        assertFalse(cache.exists())
    }

    @Test
    fun standaloneSyncMergesSourcesAndKeepsTheOnesThatAnswered() = runBlocking<Unit> {
        answers["/a.m3u"] = {
            ok(playlist("Jornal Um" to "https://fixture.invalid/1.m3u8", "Fita" to "rtmp://fixture.invalid/2"))
        }
        // Mesma URL em outra lista: um canal só.
        answers["/b.m3u"] = {
            ok(playlist("Jornal Um" to "https://fixture.invalid/1.m3u8", "Jornal Dois" to "https://fixture.invalid/3.m3u8"))
        }
        answers["/vazia.m3u"] = { ok("#EXTM3U\n") }
        val repo = standalone(source("a"), source("b"), source("vazia"), source("fora"))

        val result = repo.sync(concurrency = 2).getOrThrow()

        assertEquals(setOf("Jornal Um", "Jornal Dois"), titles(result))
        assertEquals("embedded", result.origin)
        assertEquals(4, result.sourceCount)
        assertEquals(SyncProgress(SyncPhase.DONE, total = 4, done = 4, ok = 2, failed = 2), repo.progress.value)
        assertSame(result, repo.snapshot.value)

        // O que foi gravado abre sozinho na próxima vez, sem rede.
        asked.clear()
        val reopened = standalone()
        assertTrue(reopened.loadCached())
        assertEquals(result, reopened.snapshot.value)
        assertTrue(asked.isEmpty())
    }

    @Test
    fun credentialInTheSourceUrlBecomesAHeaderAndLeavesTheUrl() = runBlocking<Unit> {
        answers["/a.m3u"] = { ok(playlist("Jornal" to "https://fixture.invalid/1.m3u8")) }
        val spec = source("a").let { it.copy(url = it.url.replace("http://", "http://teste:senha@")) }

        assertTrue(standalone(spec).sync().isSuccess)

        val request = asked.single { it.url.encodedPath == "/a.m3u" }
        assertEquals("Basic dGVzdGU6c2VuaGE=", request.headers["Authorization"])
        assertEquals("", request.url.username)
    }

    @Test
    fun wholesaleFailureIsRetriedBecauseTheNetworkMayStillBeWaking() = runBlocking<Unit> {
        var tries = 0
        answers["/a.m3u"] = {
            if (++tries == 1) status(503) else ok(playlist("Jornal" to "https://fixture.invalid/1.m3u8"))
        }
        val repo = standalone(source("a"))

        assertEquals(setOf("Jornal"), titles(repo.sync().getOrThrow()))
        assertEquals(2, tries)
    }

    @Test
    fun listWithoutPlayableChannelFailsAndKeepsTheCatalogOnScreen() = runBlocking<Unit> {
        store(snapshot())
        answers["/a.m3u"] = { ok(playlist("Fita" to "rtmp://fixture.invalid/2")) }
        val repo = standalone(source("a"))
        repo.loadCached()
        val before = cache.readText()

        val failure = repo.sync().exceptionOrNull()

        assertTrue(failure is IllegalStateException)
        assertEquals(SyncPhase.ERROR, repo.progress.value.phase)
        assertFalse(repo.progress.value.serverUnavailable)
        assertEquals(failure?.message, repo.progress.value.error)
        assertEquals(setOf("Canal 1"), titles(repo.snapshot.value!!))
        assertEquals(before, cache.readText())
    }

    @Test
    fun publishedCatalogReplacesTheLocalOneAndIsCached() = runBlocking<Unit> {
        publish("run-7")
        val repo = CatalogRepository(context, loadSources = { error("as fontes embarcadas não deviam ser lidas") })
        repo.controlRoom.save(server.url("/").toString(), allowCleartext = true)
        val token = "swd_" + "a".repeat(43)
        repo.catalogCredentials.save(token)

        val result = repo.sync().getOrThrow()

        assertEquals("published", result.origin)
        assertEquals("run-7", result.runId)
        assertEquals(setOf("Publicado"), titles(result))
        assertEquals(SyncPhase.DONE, repo.progress.value.phase)
        assertTrue(asked.all { it.headers["Authorization"] == "Bearer $token" })
        val reopened = standalone()
        reopened.loadCached()
        assertEquals("run-7", reopened.snapshot.value?.runId)
    }

    @Test
    fun serverDownKeepsTheCatalogAndNeverFallsBackToTheEmbeddedSources() = runBlocking<Unit> {
        store(snapshot(run = "run-1"))
        answers["/api/catalog-v3/manifest"] = { status(503) }
        answers["/api/catalog-v2/manifest"] = { status(503) }
        val repo = CatalogRepository(context, loadSources = { error("as fontes embarcadas não deviam ser lidas") })
        repo.controlRoom.save(server.url("/").toString(), allowCleartext = true)
        repo.loadCached()

        val failure = repo.sync().exceptionOrNull()

        assertTrue("$failure", failure is ServerUnavailableException)
        assertTrue(repo.progress.value.serverUnavailable)
        assertEquals("run-1", repo.snapshot.value?.runId)
    }

    @Test
    fun oldCacheGainsTheHomeSliceAndADamagedOneOpensOnIt() = runBlocking<Unit> {
        store(snapshot(groups = HOME_SLICE_GROUPS + 5))
        val repo = standalone()
        assertTrue(repo.loadCached())
        assertEquals(HOME_SLICE_GROUPS + 5, repo.snapshot.value!!.groupsByCategory.getValue("news").size)
        assertFalse(repo.snapshot.value!!.partial)
        assertTrue(slice.exists())

        // O arquivo completo se perdeu: a tela inicial ainda abre, marcada como parcial.
        cache.writeText("{")
        val damaged = standalone()
        assertFalse(damaged.loadCached())
        assertEquals(HOME_SLICE_GROUPS, damaged.snapshot.value!!.groupsByCategory.getValue("news").size)
        assertTrue(damaged.snapshot.value!!.partial)

        slice.writeText("{")
        val lost = standalone()
        assertFalse(lost.loadCached())
        assertNull(lost.snapshot.value)
    }

    @Test
    fun firstOpeningHasNoCache() = runBlocking<Unit> {
        val repo = standalone()
        assertFalse(repo.loadCached())
        assertNull(repo.snapshot.value)
        assertEquals(SyncPhase.IDLE, repo.progress.value.phase)
    }
}
