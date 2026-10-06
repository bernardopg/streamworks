package com.streamworks.android

import com.streamworks.android.data.catalogConnectionLabel
import com.streamworks.android.data.remoteHubUrl
import com.streamworks.android.data.serverResponseLabel
import com.streamworks.android.player.shouldReplaceMedia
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
        assertEquals("http://192.168.1.2:8080/sw/app/#/operations", remoteHubUrl("http://192.168.1.2:8080/sw", "operations"))
        assertEquals("https://host/app/#/hub", remoteHubUrl("https://host", "hub"))
        assertNull(remoteHubUrl("https://host", "javascript:alert(1)"))
        assertNull(remoteHubUrl("", "cinema"))
        assertNull(remoteHubUrl("https://user:secret@host", "cinema"))
        assertNull(remoteHubUrl("https://host?token=secret", "cinema"))
        assertNull(remoteHubUrl("file:///etc/passwd", "cinema"))
    }

    @Test
    fun configuredUrlAndCachedSnapshotNeverClaimLiveConnectivity() {
        assertTrue(catalogConnectionLabel("", "embedded", "DONE").contains("Standalone"))
        assertTrue(catalogConnectionLabel("https://host", "embedded", "DONE").contains("local"))
        assertTrue(catalogConnectionLabel("https://host", "published", "DONE").contains("não verificada"))
        assertTrue(catalogConnectionLabel("https://host", "published", "ERROR").contains("Falha"))
        for (phase in listOf("FETCHING", "BUILDING")) {
            assertTrue(catalogConnectionLabel("https://host", "published", phase).contains("Sincronizando"))
        }
    }

    @Test
    fun serverStatusDistinguishesAuthenticationRedirectsAndErrors() {
        assertTrue(serverResponseLabel(200).contains("operações"))
        for (code in listOf(401, 403)) assertTrue(serverResponseLabel(code).contains("permissão"))
        assertTrue(serverResponseLabel(302).contains("redirecionamento"))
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
            assertTrue(result.contains("redirecionamento"))
            assertEquals("/prefix/api/status", path)
            assertEquals("GET", method)
            assertEquals(1, requests)
            assertNull(authorization)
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
}
