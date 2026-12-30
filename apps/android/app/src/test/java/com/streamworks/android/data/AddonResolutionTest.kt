package com.streamworks.android.data

import com.streamworks.android.ui.addonEntry
import com.streamworks.android.ui.asGroup
import com.streamworks.android.ui.autoNextUrl
import com.streamworks.android.ui.firstSourceToPlay
import com.streamworks.android.ui.restoreAddon
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.*
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.After
import org.junit.Assert.*
import org.junit.Test

class AddonResolutionTest {
    private val fixtures = generateSequence(File("").absoluteFile) { it.parentFile }
        .map { it.resolve("tests/fixtures/contracts") }.first { it.isDirectory }
    private val server = MockWebServer().apply { start() }
    private val api = RemoteHubClient(server.url("/catalog/").toString()) { "aparelho" }
    private val title = VodTitle("addon:movie:lua", "Lua")

    @After fun close() = server.close()

    private fun fixture(name: String) = fixtures.resolve("addons-$name.json").readText()
    private fun answer(body: String, code: Int = 200) = server.enqueue(MockResponse.Builder().code(code).body(body).build())
    private fun request(path: String) = requireNotNull(server.takeRequest(5, TimeUnit.SECONDS)).also {
        assertEquals("/catalog/api/addons/$path", it.url.encodedPath)
        assertEquals("Bearer aparelho", it.headers["Authorization"])
        if (it.method == "GET") assertEquals("1", it.url.queryParameter("remote"))
        else assertEquals("POST", it.method)
    }
    private suspend fun streams(name: String): List<AddonStream> {
        answer(fixture("streams-$name"))
        return api.addonStreams("movie", "lua").also { request("streams/movie/lua") }
    }

    @Test fun debridRenewsWithoutPersistingTheLink() = runBlocking {
        val streams = streams("debrid")
        val group = streams.toPlaybackGroup(title, "Lua")!!
        val source = group.primary.addonSource!!
        assertTrue(group.primary.addonLabel!!.contains("Em cache"))
        for (cached in listOf(null, false)) {
            val changed = streams.single().copy(debrid = AddonOffer(cached = cached))
            assertFalse(listOf(changed).toPlaybackGroup(title, "Lua")!!.primary.addonLabel!!.contains("Em cache"))
        }
        answer(fixture("resolve"))
        val session = source.open(false)
        assertTrue(session.url.contains("assinatura="))
        val payload = Json.parseToJsonElement(request("resolve").body!!.utf8()).jsonObject
        assertEquals("3", payload["file_idx"].toString())
        assertEquals(streams.single().info_hash, payload["info_hash"]!!.jsonPrimitive.content)
        val saved = addonEntry(group, group.primary)
        assertFalse(Json.encodeToString(saved).contains("assinatura"))
        assertFalse(Json.encodeToString(group).contains(streams.single().info_hash))
        answer(fixture("streams-debrid"))
        answer("""{"ok":true,"subtitles":[]}""")
        val restored = api.restoreAddon(saved.asGroup())
        request("streams/movie/lua")
        server.takeRequest()
        answer("""{"ok":true,"url":"https://video.invalid/novo"}""")
        assertNotEquals(session.url, restored.primary.addonSource!!.open(false).url)
        request("resolve")
        Unit
    }

    @Test fun aceRequiresConsentAndCannotBeAnAutomaticFallback() = runBlocking {
        val streams = streams("resolver")
        val group = streams.toPlaybackGroup(title, "Lua")!!
        val ace = group.variants.last().addonSource!!
        assertTrue(ace.notice.contains("P2P"))
        assertTrue(runCatching { ace.open(false) }.exceptionOrNull() is ResolutionFailure)
        assertEquals(1, server.requestCount)
        assertNull(autoNextUrl(group, group.primary.url, 0))
        val reversed = group.copy(variants = group.variants.reversed())
        assertEquals(group.primary, firstSourceToPlay(reversed, emptySet()))
        answer(fixture("resolve-nzb"))
        assertTrue(group.primary.addonSource!!.open(false).url.contains("lua.mp4"))
        assertTrue(request("resolve").body!!.utf8().contains(streams.first().nzb_id))
        answer(fixture("resolve-acestream"))
        val opened = ace.open(true)
        assertTrue(opened.url.startsWith(server.url("/catalog/api/addons/acestream/").toString()))
        assertTrue(request("resolve").body!!.utf8().contains(streams.last().ace_id))
        answer(fixture("acestream-stop"))
        opened.close(0, 0)
        opened.close(0, 0)
        val stop = request("acestream/stop")
        assertEquals(Json.parseToJsonElement(fixture("resolve-acestream")).jsonObject["url"],
            Json.parseToJsonElement(stop.body!!.utf8()).jsonObject["url"])
        assertEquals(4, server.requestCount)
    }

    @Test fun errorsNeverEchoServerData() = runBlocking {
        val source = streams("resolver").first().preparation!!
        for (code in listOf("unknown_source", "invalid_key", "not_cached", "no_usenet", "rate_limited", "outro")) {
            answer("""{"ok":false,"code":"$code","error":"https://segredo.invalid/chave?id=privado"}""", 409)
            val error = runCatching { source.open(false) }.exceptionOrNull()
            assertTrue(error is ResolutionFailure)
            assertFalse(error.toString().contains("segredo"))
            assertFalse(error.toString().contains("privado"))
            request("resolve")
        }
    }

    @Test fun remoteRenewsTicketsAndReportsSecondsInOrder() = runBlocking {
        answer(fixture("catalog-remote"))
        val page = api.addonCatalog(AddonCatalogRow("casa", "movie", "lista"))
        request("catalog/casa/movie/lista")
        assertTrue(page.items.first().poster.startsWith(server.url("/catalog/api/addons/remote/").toString()))
        val group = streams("remote").toPlaybackGroup(title, "Lua")!!
        assertFalse(Json.encodeToString(group).contains("/remote/"))
        answer(fixture("streams-remote").replace("video.mp4", "novo.mp4"))
        val session = group.primary.addonSource!!.open(false)
        request("streams/movie/lua")
        assertTrue(session.url.endsWith("/novo.mp4"))
        assertEquals("por", session.subtitles.single().lang)
        repeat(4) { answer(fixture("progress")) }
        for (event in listOf("start", "progress", "pause")) session.report(event, 12500, 30000)
        session.close(12500, 30000)
        for (event in listOf("start", "progress", "pause", "stop")) {
            val report = Json.parseToJsonElement(request("progress").body!!.utf8()).jsonObject
            assertEquals(event, report["event"]!!.jsonPrimitive.content)
            assertEquals("12.5", report["position"].toString())
            assertTrue(report["stream"]!!.jsonPrimitive.content.endsWith("/novo.mp4"))
        }
    }

    @Test fun bearerIsScopedOnRedirectsAndSegments() {
        MockWebServer().use { other ->
            other.start()
            val http = api.mediaClient(OkHttpClient())
            answer("ok")
            server.enqueue(MockResponse.Builder().code(302).addHeader("Location", other.url("/video")).build())
            repeat(2) { other.enqueue(MockResponse.Builder().body("ok").build()) }
            for (address in listOf(server.url("/video"), server.url("/redirect"), other.url("/segment"))) {
                http.newCall(Request.Builder().url(address).build()).execute().use { assertEquals(200, it.code) }
            }
            repeat(2) {
                assertEquals("Bearer aparelho", server.takeRequest().headers["Authorization"])
                assertNull(other.takeRequest().headers["Authorization"])
            }
        }
    }

    @Test fun cancelInterruptsPendingResponse() = runBlocking {
        val source = streams("debrid").first().preparation!!
        server.enqueue(MockResponse.Builder().headersDelay(10, TimeUnit.SECONDS).body(fixture("resolve")).build())
        val job = launch(Dispatchers.IO) { source.open(false) }
        request("resolve")
        withTimeout(2000) { job.cancelAndJoin() }
        assertTrue(job.isCancelled)
    }

    @Test fun sessionKeepsTheCredentialItWasOpenedWith() = runBlocking {
        var token = "aparelho"
        val own = RemoteHubClient(server.url("/catalog/").toString()) { token }
        val stream = AddonStream(kind = "acestream", ace_id = "a".repeat(40))
        answer(fixture("resolve-acestream"))
        val session = AddonSource(own, stream, "movie", "lua").open(true)
        request("resolve")
        // O aparelho passou para outro servidor com o vídeo aberto.
        token = "outro-servidor"
        answer(fixture("acestream-stop"))
        session.close(0, 0)
        request("acestream/stop")
        val http = session.api.mediaClient(OkHttpClient())
        answer("ok")
        http.newCall(Request.Builder().url(session.url).build()).execute().close()
        assertEquals("Bearer aparelho", server.takeRequest().headers["Authorization"])
    }

    @Test fun aceOpenedDuringACancelIsStopped() = runBlocking {
        val held = java.util.concurrent.LinkedBlockingQueue<Runnable>()
        val screen = object : CoroutineDispatcher() {
            override fun dispatch(context: kotlin.coroutines.CoroutineContext, block: Runnable) { held.add(block) }
        }
        fun nextStep(stage: String) = checkNotNull(held.poll(5, TimeUnit.SECONDS)) { stage }
        // withContext(IO) pode terminar antes de suspender a tela. Só liberamos
        // cada resultado depois que a etapa anterior devolveu o controle.
        val releaseToken = CountDownLatch(1)
        val client = RemoteHubClient(server.url("/catalog/").toString()) {
            check(releaseToken.await(5, TimeUnit.SECONDS)) { "Credencial não liberada" }
            "aparelho"
        }
        val stream = AddonStream(kind = "acestream", ace_id = "a".repeat(40))
        val job = CoroutineScope(screen).launch { AddonSource(client, stream, "movie", "lua").open(true) }
        nextStep("Início da abertura").run()
        releaseToken.countDown()
        nextStep("Entrega da credencial").run()
        request("resolve")
        answer(fixture("resolve-acestream"))
        val resume = nextStep("Entrega da resposta do AceStream")
        answer(fixture("acestream-stop"))
        job.cancel()
        resume.run()
        val stop = request("acestream/stop")
        assertEquals(Json.parseToJsonElement(fixture("resolve-acestream")).jsonObject["url"],
            Json.parseToJsonElement(stop.body!!.utf8()).jsonObject["url"])
        assertTrue(job.isCancelled && job.isCompleted)
        assertEquals(2, server.requestCount)
    }

    @Test fun oversizedAnswerIsRefusedEvenWithAValidStart() = runBlocking {
        val source = streams("debrid").first().preparation!!
        val valid = """{"ok":true,"url":"https://video.invalid/novo"}"""
        for (tail in listOf(" ".repeat(66_000) + "resto", "resto")) {
            answer(valid + tail)
            assertTrue(runCatching { source.open(false) }.exceptionOrNull() is ResolutionFailure)
            request("resolve")
        }
        answer(valid)
        assertEquals("https://video.invalid/novo", source.open(false).url)
    }

    @Test fun debridCanOnlyUseTheTorrentOfferedByThatItem() = runBlocking {
        val torrent = "/api/addons/torrent/bilhete/filme.mp4"
        val stream = AddonStream(kind = "infoHash", info_hash = "a".repeat(40), url = torrent)
        answer("""{"ok":false,"code":"not_cached"}""", 404)
        val session = AddonSource(api, stream, "movie", "lua").open(false)
        assertEquals(server.url("/catalog$torrent").toString(), session.url)
        request("resolve")
        answer("""{"ok":false,"code":"not_cached"}""", 404)
        val external = AddonSource(api, stream.copy(url = "https://video.invalid/filme"), "movie", "lua")
        assertTrue(runCatching { external.open(false) }.exceptionOrNull() is ResolutionFailure)
    }

    @Test fun malformedOrUnauthorizedResponsesRemainPrivate() = runBlocking {
        val source = streams("debrid").first().preparation!!
        for ((status, body) in listOf(401 to "segredo", 200 to "{segredo", 200 to """{"ok":true,"url":"file:///segredo"}""")) {
            answer(body, status)
            val error = runCatching { source.open(false) }.exceptionOrNull()
            assertTrue(error is ResolutionFailure)
            assertFalse(error.toString().contains("segredo"))
        }
    }

    @Test fun sameNamedRemoteEditionsKeepTheirOwnPosition() = runBlocking {
        val item = """{"name":"Original","addon":"casa","playable":true,"expires":true,"url":"/api/addons/remote/um/video.mp4"}"""
        val body = """{"ok":true,"streams":[$item,${item.replace("/um/", "/dois/")}]}"""
        answer(body)
        val second = api.addonStreams("movie", "lua").last().preparation!!
        answer(body)
        val session = second.open(false)
        assertTrue(session.url.endsWith("/dois/video.mp4"))
        answer(fixture("progress"))
        session.close(0, 0)
        repeat(2) { request("streams/movie/lua") }
        request("progress")
        answer("""{"ok":true,"streams":[$item]}""")
        assertTrue(runCatching { second.open(false) }.exceptionOrNull() is ResolutionFailure)
    }
}
