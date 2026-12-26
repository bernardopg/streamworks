package com.streamworks.android.ui

import com.streamworks.android.data.RemoteHubClient
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class RemoteHubRequestsTest {
    @Test fun queryPaginationAndFailurePreservePreviousPage() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val client = RemoteHubClient(server.url("/catalog").toString())
            val state = MutableStateFlow(RemoteHubState(error = "anterior").loadingTitles("series", "Ação", 0))
            assertTrue(state.value.loading)
            assertNull(state.value.error)
            server.enqueue(MockResponse.Builder().body(
                """{"ok":true,"available":true,"total":2,"items":[{"id":"a","title":"Ação"}]}""",
            ).build())
            state.fetchTitles(client)
            val request = server.takeRequest()
            assertEquals("Ação", request.url.queryParameter("q"))
            assertTrue(request.url.encodedPath.endsWith("/api/vod/series"))
            assertTrue(state.value.canLoadMore())
            assertEquals("a", state.value.items.single().id)
            server.enqueue(MockResponse.Builder().body("{").build())
            state.value = state.value.copy(loading = true)
            state.fetchTitles(client)
            assertEquals("1", server.takeRequest().url.queryParameter("offset"))
            assertEquals("Resposta do servidor incompatível", state.value.error)
            assertFalse(state.value.loading)
            assertEquals("a", state.value.items.single().id)
            state.value = state.value.loadingTitles("movies", "", 0)
            assertTrue(state.value.items.isEmpty())
            server.enqueue(MockResponse.Builder().code(503).build())
            state.fetchTitles(client)
            assertNotNull(state.value.error)
            assertFalse(state.value.loading)
        }
    }
}
