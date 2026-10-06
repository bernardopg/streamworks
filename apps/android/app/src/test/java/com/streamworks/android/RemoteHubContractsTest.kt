package com.streamworks.android

import com.streamworks.android.catalog.M3uParser
import com.streamworks.android.catalog.SourceSpec
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.withCancellableResponse
import com.streamworks.android.data.cancellationAware
import com.streamworks.android.player.StreamHeaders
import com.streamworks.android.player.resumePosition
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.Executors
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.Assert.*
import org.junit.Test

class RemoteHubContractsTest {
    @Test
    fun cookiesRemainBoundToTheSelectedMediaOrigin() {
        assertTrue(StreamHeaders.sameOrigin("https://origin/playlist", "https://ORIGIN:443/segment"))
        for (target in listOf("https://cdn/segment", "http://origin/segment", "https://origin:8443/segment", "invalid")) {
            assertTrue(!StreamHeaders.sameOrigin("https://origin/playlist", target))
        }
        assertTrue(!StreamHeaders.sameOrigin("invalid", "https://origin/segment"))
    }

    @Test
    fun rejectsInvalidHttpTokensWithoutEchoingSecrets() {
        assertEquals("control-token", com.streamworks.android.data.validatedHttpToken(" control-token "))
        assertEquals("", com.streamworks.android.data.validatedHttpToken(""))
        for (secret in listOf("private\nheader", "privaté", "x".repeat(4097))) {
            val result = runCatching { com.streamworks.android.data.validatedHttpToken(secret) }
            assertTrue(result.isFailure)
            assertEquals("Token HTTP inválido; use somente caracteres ASCII imprimíveis.", result.exceptionOrNull()?.message)
        }
    }

    @Test
    fun headersAreScopedToEachEntryAndInjectionIsRejected() {
        val entries = M3uParser.parseM3u("""
            #EXTM3U
            #EXTINF:-1,Protegido
            #EXTVLCOPT:http-user-agent=Player especial
            #KODIPROP:inputstream.adaptive.stream_headers=Referer=https%3A%2F%2Fsource%2F&Cookie=session%3Dx
            https://source/a.m3u8|Origin=https%3A%2F%2Fsource
            #EXTINF:-1,Normal
            https://source/b.m3u8
        """.trimIndent(), SourceSpec("source", "https://source/list"))
        assertEquals("https://source/a.m3u8", entries[0].url)
        assertEquals("Player especial", entries[0].headers["User-Agent"])
        assertEquals("session=x", entries[0].headers["Cookie"])
        assertEquals("https://source", entries[0].headers["Origin"])
        assertTrue(entries[1].headers.isEmpty())
        assertTrue(StreamHeaders.sanitize(mapOf("Host" to "other", "Cookie" to "a\r\nb", "Authorization" to "secret")).isEmpty())
        assertTrue(StreamHeaders.sanitize(mapOf("Referer" to "https://origem/ação", "User-Agent" to "a\u0080b")).isEmpty())
    }

    @Test
    fun vodResumeResetsAtEndAndClampsInvalidPositions() {
        assertEquals(0L, resumePosition(-1, 100000))
        assertEquals(0L, resumePosition(2000, 100000))
        assertEquals(25000L, resumePosition(25000, 100000))
        assertEquals(0L, resumePosition(95000, 100000))
    }

    @Test
    fun cancellationIsNeverConvertedToOrdinaryFailure() {
        try { cancellationAware<Unit> { throw CancellationException("cancel") }; fail() }
        catch (_: CancellationException) { /* sinal preservado */ }
    }

    @Test
    fun nativeApiPaginatesAndKeepsControlCredentialOffReads() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        var path = ""
        var control: String? = null
        server.createContext("/") { exchange ->
            path = exchange.requestURI.toString()
            control = exchange.requestHeaders.getFirst("X-IPTV-Control-Token")
            val payload = """{"ok":true,"available":true,"total":42,"items":[{"id":"x","title":"Filme","url":"https://media/film.mp4","headers":{"Referer":"https://media"}}]}""".toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/prefix") { "control-secret" }
            val page = api.titles("movies", "ação & série", 40)
            assertTrue(path.startsWith("/prefix/api/vod/movies?"))
            assertTrue(path.contains("offset=40"))
            assertTrue(path.contains("limit=40"))
            assertEquals("https://media", page.items.single().headers["Referer"])
            assertNull(control)
        } finally { server.stop(0) }
    }

    @Test
    fun nativeWritesUseControlTokenAndRefuseUnsupportedActions() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        var requests = 0
        var method = ""
        var header: String? = null
        var body = ""
        server.createContext("/") { exchange ->
            requests++
            method = exchange.requestMethod
            header = exchange.requestHeaders.getFirst("X-IPTV-Control-Token")
            body = exchange.requestBody.bufferedReader().readText()
            val payload = """{"ok":true}""".toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val base = "http://127.0.0.1:${server.address.port}"
            val api = RemoteHubClient(base) { "test-control-secret" }
            api.operation("validate")
            assertEquals("POST", method)
            assertEquals("test-control-secret", header)
            assertTrue(body.contains("fast"))
            try { api.operation("delete-all"); fail() } catch (_: IllegalArgumentException) { }
            try { RemoteHubClient(base).operation("update"); fail() } catch (_: IllegalArgumentException) { }
            assertEquals(1, requests)
        } finally { server.stop(0) }
    }

    @Test
    fun bodyDownloadIsCancelledWithoutWaitingForNetworkTimeout() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val executor = Executors.newCachedThreadPool()
        server.executor = executor
        server.createContext("/") { exchange ->
            try {
                exchange.sendResponseHeaders(200, 100000)
                exchange.responseBody.write(byteArrayOf(1))
                exchange.responseBody.flush()
                Thread.sleep(10000)
            } catch (_: Exception) { }
            finally { exchange.close() }
        }
        server.start()
        val started = System.nanoTime()
        try {
            try {
                withTimeout(500) {
                    OkHttpClient().withCancellableResponse(Request.Builder().url("http://127.0.0.1:${server.address.port}").build()) { it.body.bytes() }
                }
                fail("download não foi cancelado")
            } catch (_: TimeoutCancellationException) { }
            assertTrue("cancelamento aguardou timeout de socket", (System.nanoTime() - started) / 1_000_000 < 3000)
        } finally { server.stop(0); executor.shutdownNow() }
    }
}
