package com.streamworks.android.data

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class GuideNowTest {
    private val group = """{"key":"match","display_name":"Jogo","variants":[
        {"id":"a","url":"https://example.invalid/a","country":"US"},
        {"id":"b","url":"https://example.invalid/b","country":"BR","tvg_id":"b"}]}"""
    private val body = """{"ok":true,"ready":true,"now":20,"sections":[
        {"slug":"news","title":"Jornal","live":[{"group":$group,"now":{"title":"Notícias"}}]},
        {"slug":"esportes","live":[{"group":$group,"now":{"title":"Final","start":10,"stop":30}}],
        "upcoming":[{"group":$group,"next":{"title":"Debate","start":30}}]}]}"""

    @Test fun compactOwnerAndSportsOrder() {
        val rows = parseGuideNow(body)
        assertEquals(listOf("Esportes no ar", "Esportes a seguir", "Jornal"), rows.map { it.title })
        assertEquals("b", rows.first().groups.single().primary.id)
        assertEquals("Debate", rows[1].guide.values.single().next?.title)
        assertEquals(.5f, programmeProgress(rows.first().guide.values.single().now!!, rows.first().now), 0f)
        assertTrue(parseGuideNow("""{"ok":true,"ready":false}""").isEmpty())
    }

    @Test fun cacheExpiresAndDoesNotCrossCredentials() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val seen = java.util.concurrent.CopyOnWriteArrayList<String>()
        server.createContext("/api/guide/now") { exchange ->
            seen.add(exchange.requestHeaders.getFirst("Authorization"))
            val bytes = body.toByteArray()
            exchange.sendResponseHeaders(200, bytes.size.toLong())
            exchange.responseBody.use { it.write(bytes) }
        }
        server.start()
        try {
            var token = "fixture"
            val client = RemoteHubClient("http://127.0.0.1:${server.address.port}") { token }
            assertEquals(3, client.guideNow(1).size)
            client.guideNow(2)
            client.guideNow(61_000)
            token = "changed"
            client.guideNow(61_001)
            assertEquals(listOf("Bearer fixture", "Bearer fixture", "Bearer changed"), seen)
        } finally {
            server.stop(0)
        }
    }
}
