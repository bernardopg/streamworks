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
    fun nativeApiPaginatesWithCatalogBearerAndNeverSendsControlToken() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        var path = ""
        var method = ""
        var control: String? = null
        var bearer: String? = null
        server.createContext("/") { exchange ->
            path = exchange.requestURI.toString()
            method = exchange.requestMethod
            control = exchange.requestHeaders.getFirst("X-IPTV-Control-Token")
            bearer = exchange.requestHeaders.getFirst("Authorization")
            val payload = """{"ok":true,"available":true,"total":42,"items":[{"id":"x","title":"Filme","url":"https://media/film.mp4","headers":{"Referer":"https://media"}}]}""".toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/prefix") { "device-token" }
            val page = api.titles("movies", "ação & série", 40)
            assertTrue(path.startsWith("/prefix/api/vod/movies?"))
            assertTrue(path.contains("offset=40"))
            assertTrue(path.contains("limit=40"))
            assertEquals("https://media", page.items.single().headers["Referer"])
            // Pelo gateway o Cinema exige o bearer do aparelho; o app só lê.
            assertEquals("GET", method)
            assertEquals("Bearer device-token", bearer)
            assertNull(control)
        } finally { server.stop(0) }
    }

    @Test
    fun statsReadsTheSubsetTheScreenUsesAndRejectsRefusals() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        // "generated" é booleano no servidor; o app não depende dele.
        var body = """{"ok":true,"generated":true,"stats":{"today":"2026-12-05","metrics":{"published_entries":134518,"validated_entries":133781},
            "history":[{"date":"2026-12-05","valid":133781,"success_rate":54.57,"unknown":{"deep":[1,2]}}],
            "source_health":{"fetch_total":1782,"fetch_ok":1747,"fetch_success_pct":98.04,
            "regressions":[{"source":"s1","valid":732,"valid_delta":-247}]},
            "stage_durations_seconds":{"validate":31192.4}},"latest_validation":{"source_ranking":[{"source":"a"}]}}"""
        server.createContext("/") { exchange ->
            val payload = body.toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}") { "" }
            val stats = api.stats()
            assertEquals(134518L, stats.metrics.published_entries)
            assertEquals(54.57, stats.history.single().success_rate, 0.001)
            assertEquals(-247L, stats.source_health!!.regressions.single().valid_delta)
            assertEquals(31192.4, stats.stage_durations_seconds.getValue("validate"), 0.001)
            body = """{"ok":false}"""
            assertTrue(runCatching { api.stats() }.isFailure)
            body = """{"ok":true}"""
            assertEquals("O servidor ainda não publicou estatísticas", runCatching { api.stats() }.exceptionOrNull()?.message)
        } finally { server.stop(0) }
    }

    @Test
    fun statsCarryEveryNumberTheScreenShows() = runBlocking {
        // Resposta sintética com todos os blocos da tela: alertas, cartões,
        // histórico, etapas e as três listas de fontes.
        val body = """{"ok":true,"stats":{"today":"2026-12-06",
            "metrics":{"sources_total":1782,"normalized_entries":390963,"validated_entries":133607,"published_entries":135324,
              "live_channels":46701,"fresh_success_rate":34.17,"logos_accessible":8000,"validation_cache_hit_pct":61.5},
            "history":[{"date":"2026-12-05","run_id":"r1","valid":133781,"total":411000,"success_rate":32.5},
                       {"date":"2026-12-06","run_id":"r2","valid":133607,"total":390963,"success_rate":34.2}],
            "performance":{"status":"degraded","quality_score":90,"alerts":[{"level":"warning","message":"24/1782 fontes falharam no fetch"}]},
            "source_health":{"fetch_total":1782,"fetch_ok":1747,"fetch_failed":24,"fetch_success_pct":98.04,"zero_valid":12,
              "top_contributors":[{"source":"fixture-a","valid":44416,"success_rate":90.1}],
              "regressions":[{"source":"fixture-b","valid":10,"success_rate":5.0,"valid_delta":-779}],
              "gains":[{"source":"fixture-c","valid":2000,"success_rate":73.0,"valid_delta":1021}]},
            "stage_durations_seconds":{"fetch":43.2,"epgs":5.0,"validate":31192.4}}}"""
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            val payload = body.toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val stats = RemoteHubClient("http://127.0.0.1:${server.address.port}") { "" }.stats()
            assertEquals("2026-12-06", stats.today)
            with(stats.metrics) {
                assertEquals(1782L, sources_total)
                assertEquals(390963L, normalized_entries)
                assertEquals(133607L, validated_entries)
                assertEquals(135324L, published_entries)
                assertEquals(46701L, live_channels)
                assertEquals(34.17, fresh_success_rate, 0.001)
                assertEquals(8000L, logos_accessible)
                assertEquals(61.5, validation_cache_hit_pct, 0.001)
            }
            assertEquals(listOf("r1", "r2"), stats.history.map { it.run_id })
            assertEquals(411000L, stats.history.first().total)
            assertEquals("2026-12-06", stats.history.last().date)
            val performance = stats.performance!!
            assertEquals("degraded", performance.status)
            assertEquals(90, performance.quality_score)
            assertEquals("warning" to "24/1782 fontes falharam no fetch", performance.alerts.single().let { it.level to it.message })
            val health = stats.source_health!!
            assertEquals(listOf(1782, 1747, 24, 12), listOf(health.fetch_total, health.fetch_ok, health.fetch_failed, health.zero_valid))
            assertEquals(98.04, health.fetch_success_pct, 0.001)
            assertEquals("fixture-a", health.top_contributors.single().source)
            assertEquals(44416L, health.top_contributors.single().valid)
            assertEquals(90.1, health.top_contributors.single().success_rate, 0.001)
            assertNull(health.top_contributors.single().valid_delta)
            assertEquals(-779L, health.regressions.single().valid_delta)
            assertEquals(1021L, health.gains.single().valid_delta)
            // As etapas saem na ordem em que rodam, e só as que o servidor mediu.
            val stages = com.streamworks.android.data.STAGE_LABELS.mapNotNull { (key, label) -> stats.stage_durations_seconds[key]?.let { label to it } }
            assertEquals(listOf("Baixar fontes", "Guias (EPG)", "Validar streams"), stages.map { it.first })
            assertEquals("8h41", com.streamworks.android.data.formatDuration(stages.sumOf { it.second }))
        } finally { server.stop(0) }
    }

    @Test
    fun statsFormattingIsPtBrAndLocaleIndependent() {
        assertEquals("134.518", com.streamworks.android.data.formatCount(134518))
        assertEquals("-247", com.streamworks.android.data.formatCount(-247))
        assertEquals("999", com.streamworks.android.data.formatCount(999))
        assertEquals("8h40", com.streamworks.android.data.formatDuration(31192.4))
        assertEquals("1h00", com.streamworks.android.data.formatDuration(3590.0))
        assertEquals("40 min", com.streamworks.android.data.formatDuration(2394.84))
        assertEquals("50 s", com.streamworks.android.data.formatDuration(50.49))
        assertEquals("1 min", com.streamworks.android.data.formatDuration(59.6))
        assertEquals("05/12", com.streamworks.android.ui.shortDate("2026-12-05"))
        assertEquals("8,2 mil", com.streamworks.android.ui.formatCountShort(8204))
        assertEquals("8 mil", com.streamworks.android.ui.formatCountShort(8000))
        assertEquals("950", com.streamworks.android.ui.formatCountShort(950))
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
