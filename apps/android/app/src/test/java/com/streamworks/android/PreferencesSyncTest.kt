package com.streamworks.android

import com.streamworks.android.catalog.Channel
import com.streamworks.android.data.PreferencesDecision
import com.streamworks.android.data.PreferencesDocument
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PreferencesSyncTest {
    private val hubDocument = Json.parseToJsonElement(
        """
        {
          "updated_at": 1700000000000,
          "favorites": [
            {"key": "globo", "addedAt": 5, "channel": {"id": "c1", "title": "Globo", "url": "http://x/1",
             "logo": "", "group": "Abertos", "source": "iptv-org-br", "quality": "HD", "tvg_id": "Globo.br",
             "logo_candidates": ["a"], "categories": ["abertos"]}},
            {"key": "quebrado", "channel": {"title": "sem id"}},
            {"sem": "channel"}
          ],
          "history": [
            {"id": "c2", "title": "SBT", "url": "http://x/2", "logo": "", "group": "", "source": "s",
             "quality": "4K", "tvg_id": ""},
            {"id": "c2", "title": "SBT duplicado", "url": "http://x/2"}
          ],
          "vod_progress": {"filme": {"position": 10}},
          "extra": "preservado"
        }
        """.trimIndent(),
    ).jsonObject

    @Test
    fun parseReadsHubShapeAndDropsInvalidEntries() {
        val parsed = PreferencesDocument.parse(hubDocument)
        assertEquals(1_700_000_000_000L, parsed.updatedAt)
        assertEquals(listOf("c1"), parsed.favorites.map { it.id })
        assertEquals("HD", parsed.favorites.single().quality)
        assertEquals(listOf("c2"), parsed.history.map { it.id })
    }

    @Test
    fun parseToleratesMissingAndFractionalFields() {
        val parsed = PreferencesDocument.parse(
            Json.parseToJsonElement("""{"updated_at": 12.7}""").jsonObject,
        )
        assertEquals(12L, parsed.updatedAt)
        assertTrue(parsed.favorites.isEmpty() && parsed.history.isEmpty())
        assertEquals(0L, PreferencesDocument.parse(JsonObject(emptyMap())).updatedAt)
    }

    @Test
    fun buildPreservesVodProgressExtrasAndKnownFavoriteKeys() {
        val favorites = listOf(
            Channel(id = "c1", title = "Globo", url = "http://x/1"),
            Channel(id = "c9", title = "Nova", url = "http://x/9"),
        )
        val built = PreferencesDocument.build(hubDocument, 1_800_000_000_000L, favorites, emptyList())

        assertEquals(1_800_000_000_000L, built["updated_at"]!!.jsonPrimitive.long)
        assertEquals("preservado", built["extra"]!!.jsonPrimitive.content)
        assertEquals(hubDocument["vod_progress"], built["vod_progress"])
        val entries = built["favorites"]!!.jsonArray.map { it.jsonObject }
        assertEquals("globo", entries[0]["key"]!!.jsonPrimitive.content)
        assertEquals(5L, entries[0]["addedAt"]!!.jsonPrimitive.long)
        assertEquals("c9", entries[1]["key"]!!.jsonPrimitive.content)
        assertEquals(1_800_000_000_000L, entries[1]["addedAt"]!!.jsonPrimitive.long)
        assertEquals(JsonArray(emptyList()), built["history"])
    }

    @Test
    fun titlesUseTheCatalogIdInTheHubAndThePrefixHere() {
        val film = Channel(id = "vod:vod_a", title = "Filme", url = "http://x/f.mp4", group = "Cinema", source_ids = listOf("vod:vod_b", "vod:vod_c"), progress_key = "vod_z")
        val built = PreferencesDocument.build(null, 1, listOf(film), listOf(film, Channel(id = "c1", title = "SBT", url = "http://x/1")))
        val sent = built["history"]!!.jsonArray[0].jsonObject
        assertEquals("vod_a", sent["id"]!!.jsonPrimitive.content)
        assertEquals(listOf("vod_b", "vod_c"), sent["source_ids"]!!.jsonArray.map { it.jsonPrimitive.content })
        assertEquals("vod_z", sent["progress_key"]!!.jsonPrimitive.content)
        assertEquals("movie", sent["catalog"]!!.jsonObject["kind"]!!.jsonPrimitive.content)
        assertEquals("vod_a", built["favorites"]!!.jsonArray[0].jsonObject["key"]!!.jsonPrimitive.content)
        assertEquals("c1", built["history"]!!.jsonArray[1].jsonObject["id"]!!.jsonPrimitive.content)
        assertTrue("catalog" !in built["history"]!!.jsonArray[1].jsonObject)
        // De volta, é o mesmo item; o que o Hub gravou vira título aqui também.
        val parsed = PreferencesDocument.parse(built)
        assertEquals(listOf(film.id, "c1"), parsed.history.map { it.id })
        assertEquals(film.source_ids, parsed.history[0].source_ids)
        assertEquals("vod_z", parsed.history[0].progress_key)
    }

    @Test
    fun buildWithoutBaseCreatesEmptyVodProgressAndCapsCollections() {
        val many = (1..600).map { Channel(id = "c$it", title = "T$it", url = "http://x/$it") }
        val built = PreferencesDocument.build(null, 1L, many, many)
        assertEquals(PreferencesDocument.MAX_FAVORITES, built["favorites"]!!.jsonArray.size)
        assertEquals(PreferencesDocument.MAX_HISTORY, built["history"]!!.jsonArray.size)
        assertEquals(JsonObject(emptyMap()), built["vod_progress"])
    }

    @Test
    fun aFavoriteThisAppCannotReadGoesBackUntouched() {
        val unread = Json.parseToJsonElement(
            """{"key":"vod_9","channel":{"id":"vod_9","title":"Sem URL"},"addedAt":7}""",
        ).jsonObject
        val base = buildJsonObject { put("favorites", kotlinx.serialization.json.JsonArray(listOf(unread))) }
        assertTrue(PreferencesDocument.parse(base).favorites.isEmpty())
        assertEquals(1, PreferencesDocument.parse(base).unread)
        val many = (1..600).map { Channel(id = "c$it", title = "C$it", url = "http://x/$it") }
        val sent = PreferencesDocument.build(base, 8L, many, emptyList())["favorites"]!!.jsonArray
        assertEquals(unread, sent.last())
        assertEquals(PreferencesDocument.MAX_FAVORITES, sent.size)
    }

    @Test
    fun decideIsLastWriterWins() {
        val remote = PreferencesDocument.parse(hubDocument)
        assertEquals(PreferencesDecision.ADOPT_REMOTE, PreferencesDocument.decide(1L, remote))
        assertEquals(PreferencesDecision.PUSH_LOCAL, PreferencesDocument.decide(remote.updatedAt + 1, remote))
        assertEquals(PreferencesDecision.IN_SYNC, PreferencesDocument.decide(remote.updatedAt, remote))
    }
}

class PreferencesSyncClientTest {
    private fun serve(status: Int, body: String, seen: MutableList<String> = mutableListOf()): com.sun.net.httpserver.HttpServer {
        val server = com.sun.net.httpserver.HttpServer.create(java.net.InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/catalog/api/preferences") { exchange ->
            seen += "${exchange.requestMethod} ${exchange.requestHeaders.getFirst("Authorization")} " +
                exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            val bytes = body.toByteArray()
            exchange.sendResponseHeaders(status, bytes.size.toLong())
            exchange.responseBody.use { it.write(bytes) }
        }
        server.start()
        return server
    }

    private fun base(server: com.sun.net.httpserver.HttpServer) = "http://127.0.0.1:${server.address.port}/catalog"

    @Test
    fun fetchAndPushUseDeviceBearer() = kotlinx.coroutines.runBlocking {
        val seen = mutableListOf<String>()
        val server = serve(200, """{"ok":true,"preferences":{"updated_at":3,"favorites":[],"history":[]}}""", seen)
        try {
            val client = com.streamworks.android.data.PreferencesSyncClient(base(server), { "swd_token_de_teste_com_tamanho" })
            assertEquals(3L, PreferencesDocument.parse(client.fetch().document).updatedAt)
            val old = client.push(PreferencesDocument.build(null, 4L, emptyList(), emptyList()))
            assertEquals(null to true, old.revision to old.saved)
            assertTrue("sem revisão lida, o campo não vai", "revision" !in seen[1])
            client.push(PreferencesDocument.build(null, 5L, emptyList(), emptyList()), "r1")
            assertTrue(seen[2].endsWith("\"revision\":\"r1\"}"))
            assertTrue(seen[0].startsWith("GET Bearer swd_token_de_teste_com_tamanho"))
            assertTrue(seen[1].startsWith("POST Bearer swd_") && seen[1].contains("\"preferences\""))
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun unauthorizedAndMissingRouteAreDistinct() = kotlinx.coroutines.runBlocking {
        for ((status, expected) in listOf(401 to "Unauthorized", 403 to "Unauthorized", 404 to "404", 500 to "500")) {
            val server = serve(status, """{"ok":false}""")
            try {
                val client = com.streamworks.android.data.PreferencesSyncClient(base(server), { "swd_token_de_teste_com_tamanho" })
                val error = runCatching { client.fetch() }.exceptionOrNull()!!
                val label = if (error is com.streamworks.android.data.PreferencesUnauthorized) "Unauthorized" else error.message.orEmpty()
                assertTrue("$status -> $label", label.contains(expected))
            } finally {
                server.stop(0)
            }
        }
    }

    @Test
    fun rejectsMissingTokenAndRefusedPayload() = kotlinx.coroutines.runBlocking {
        val server = serve(200, """{"ok":false,"preferences":{}}""")
        try {
            val noToken = com.streamworks.android.data.PreferencesSyncClient(base(server), { "" })
            assertTrue(runCatching { noToken.fetch() }.exceptionOrNull() is com.streamworks.android.data.PreferencesUnauthorized)
            val client = com.streamworks.android.data.PreferencesSyncClient(base(server), { "swd_token_de_teste_com_tamanho" })
            assertTrue(runCatching { client.fetch() }.exceptionOrNull()!!.message!!.contains("recusada"))
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun buildAlwaysSendsTheTextFieldsTheHubRequires() {
        // Canal sem logo, grupo, fonte e tvg_id: o serializador omitiria todos.
        val bare = Channel(id = "c9", title = "Sem Logo", url = "http://x/9")
        val document = PreferencesDocument.build(null, 5L, listOf(bare), listOf(bare))
        val favorite = document["favorites"]!!.jsonArray.single().jsonObject["channel"]!!.jsonObject
        val recent = document["history"]!!.jsonArray.single().jsonObject
        listOf(favorite, recent).forEach { channel ->
            listOf("id", "title", "url", "logo", "group", "source", "tvg_id").forEach { field ->
                assertTrue("$field ausente", channel[field]?.jsonPrimitive?.isString == true)
            }
            assertEquals("", channel["logo"]!!.jsonPrimitive.content)
            assertEquals("SD", channel["quality"]!!.jsonPrimitive.content)
            assertEquals("http://x/9", channel["url"]!!.jsonPrimitive.content)
        }
        // E o que o app lê de volta continua sendo o mesmo canal.
        assertEquals(listOf("c9"), PreferencesDocument.parse(document).history.map { it.id })
    }
}
