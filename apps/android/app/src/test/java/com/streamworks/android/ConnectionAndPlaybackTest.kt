package com.streamworks.android

import com.streamworks.android.data.catalogConnectionLabel
import com.streamworks.android.data.remoteHubUrl
import com.streamworks.android.data.serverResponseLabel
import com.streamworks.android.player.shouldReplaceMedia
import com.streamworks.android.player.xtreamHlsCandidate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import com.streamworks.android.data.ServerReachability
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import kotlinx.coroutines.runBlocking

class ConnectionAndPlaybackTest {
    @Test
    fun hubRoutesPreservePrefixAndRestrictDestinations() {
        assertEquals("https://machine.ts.net/app/#/cinema", remoteHubUrl("https://machine.ts.net/", "cinema"))
        assertNull(remoteHubUrl("http://192.168.1.2:8080/sw", "operations"))
        assertEquals("https://host/app/#/hub", remoteHubUrl("https://host", "hub"))
        assertNull(remoteHubUrl("https://host", "javascript:alert(1)"))
        assertNull(remoteHubUrl("", "cinema"))
        assertNull(remoteHubUrl("https://user:secret@host", "cinema"))
        assertNull(remoteHubUrl("https://host?token=secret", "cinema"))
        assertNull(remoteHubUrl("file:///etc/passwd", "cinema"))
    }

    @Test
    fun configuredUrlAndCachedSnapshotNeverClaimLiveConnectivity() {
        assertTrue(catalogConnectionLabel("", "embedded", "DONE").contains("Sem servidor"))
        assertTrue(catalogConnectionLabel("https://host", "embedded", "DONE").contains("salvo neste aparelho"))
        assertTrue(catalogConnectionLabel("https://host", "published", "DONE").contains("teste a conexão"))
        assertTrue(catalogConnectionLabel("https://host", "published", "ERROR").contains("Não foi possível atualizar"))
        for (phase in listOf("FETCHING", "BUILDING")) {
            assertTrue(catalogConnectionLabel("https://host", "published", phase).contains("Atualizando"))
        }
    }

    @Test
    fun serverStatusDistinguishesAuthenticationRedirectsAndErrors() {
        assertTrue(serverResponseLabel(200).contains("liberado"))
        for (code in listOf(401, 403)) assertTrue(serverResponseLabel(code).contains("permissão"))
        // Com o token do aparelho enviado, 401/403 é recusa dele, não falta de token.
        for (code in listOf(401, 403)) assertTrue(serverResponseLabel(code, sentToken = true).contains("recusado"))
        assertTrue(serverResponseLabel(302).contains("endereço final"))
        for (code in listOf(404, 500, 503)) assertTrue(serverResponseLabel(code).contains("indisponível"))
    }

    @Test
    fun reachabilityUsesReadOnlyRouteWithoutCredentialsOrRedirects() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        var requests = 0
        var path = ""
        var method = ""
        var authorization: String? = null
        server.createContext("/") { exchange ->
            requests++
            path = exchange.requestURI.path
            method = exchange.requestMethod
            authorization = exchange.requestHeaders.getFirst("Authorization")
            exchange.responseHeaders.add("Location", "/unexpected")
            exchange.sendResponseHeaders(302, -1)
            exchange.close()
        }
        server.start()
        try {
            val result = ServerReachability.check("http://127.0.0.1:${server.address.port}/prefix")
            assertTrue(result.contains("endereço final"))
            // Rota que existe no Control Room direto e atrás do gateway
            // (/catalog/...); /api/status dava 404 pelo homelab.
            assertEquals("/prefix/api/catalog-v3/manifest", path)
            assertEquals("GET", method)
            assertEquals(1, requests)
            assertNull(authorization)
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun reachabilitySendsDeviceTokenAndReportsRejection() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        var path = ""
        var authorization: String? = null
        server.createContext("/") { exchange ->
            path = exchange.requestURI.path
            authorization = exchange.requestHeaders.getFirst("Authorization")
            val code = if (authorization == "Bearer swd_valido") 200 else 401
            exchange.sendResponseHeaders(code, -1)
            exchange.close()
        }
        server.start()
        try {
            val base = "http://127.0.0.1:${server.address.port}/catalog"
            assertTrue(ServerReachability.check(base, "swd_valido").contains("liberado"))
            assertEquals("/catalog/api/catalog-v3/manifest", path)
            assertEquals("Bearer swd_valido", authorization)
            assertTrue(ServerReachability.check(base, "swd_revogado").contains("recusado"))
            assertTrue(ServerReachability.check(base).contains("precisa de permissão"))
            assertNull(authorization)
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun reachabilityAsksV2OnlyWhenTheServerHasNoV3() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val paths = mutableListOf<String>()
        server.createContext("/") { exchange ->
            paths += exchange.requestURI.path
            val v3 = exchange.requestURI.path.startsWith("/api/catalog-v3/")
            exchange.sendResponseHeaders(if (v3) 404 else 200, -1)
            exchange.close()
        }
        server.start()
        try {
            val result = ServerReachability.check("http://127.0.0.1:${server.address.port}", "swd_valido")
            assertTrue(result.contains("liberado"))
            assertEquals(listOf("/api/catalog-v3/manifest", "/api/catalog-v2/manifest"), paths)
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun reachabilityRejectsInvalidAddressWithoutNetwork() = runBlocking {
        assertTrue(ServerReachability.check("javascript:bad").contains("válido"))
    }

    @Test
    fun retryIsConsumedOnceEvenWhenPipRecreatesTheSurface() {
        assertTrue(shouldReplaceMedia("u1", 0, null, 0, false))
        assertFalse(shouldReplaceMedia("u1", 0, "u1", 0, true))
        assertTrue(shouldReplaceMedia("u1", 1, "u1", 0, true))
        // Reentrar no overlay/PiP com o mesmo token não reinicia o stream.
        assertFalse(shouldReplaceMedia("u1", 1, "u1", 1, true))
        assertTrue(shouldReplaceMedia("u2", 0, "u1", 1, true))
        assertTrue(shouldReplaceMedia("u1", 0, "u1", 0, false))
    }

    @Test
    fun xtreamLiveTsPrefersOriginHls() {
        assertEquals("http://panel:80/u/p/306838.m3u8", xtreamHlsCandidate("http://panel:80/u/p/306838.ts"))
        assertEquals("https://panel/live/u/p/7.m3u8?t=1", xtreamHlsCandidate("https://panel/live/u/p/7.ts?t=1"))
        assertNull(xtreamHlsCandidate("http://panel/movie/u/p/7.mp4"))
        assertNull(xtreamHlsCandidate("http://panel/u/p/canal.ts"))
        assertNull(xtreamHlsCandidate("http://cdn/a/b/c/1.ts"))
        assertNull(xtreamHlsCandidate("rtmp://panel/u/p/1.ts"))
        assertNull(xtreamHlsCandidate("http://panel/u/p/1.m3u8"))
    }
}
