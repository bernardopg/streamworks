package com.streamworks.android.player

import com.streamworks.android.data.MemoryPreferences
import com.streamworks.android.data.PreferencesDocument
import com.streamworks.android.data.PreferencesSyncClient
import com.sun.net.httpserver.HttpServer
import java.io.File
import java.net.InetSocketAddress
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

class SharedProgressTest {
    private val fixtures = generateSequence(File("").absoluteFile) { it.parentFile }
        .map { it.resolve("tests/fixtures") }.first { it.isDirectory }
    private fun fixture(name: String) = Json.parseToJsonElement(fixtures.resolve("$name.json").readText())
    private val key = "vod:vod_a"
    private val id = "vod_a"
    private val disk = MemoryPreferences()
    private var time = 100L
    private val store = PlaybackProgress(disk) { time }
    private fun records(record: JsonElement) = JsonObject(mapOf(id to record))

    private fun legacy() {
        val hash = playbackHash(key)
        disk.edit().putLong(hash, 45000).putLong("$hash:duration", 3600000).putLong("$hash:at", 500).apply()
    }

    @Test fun legacyRestartDeletes() {
        legacy()
        store.save(listOf(key), 0, 3600000)
        assertEquals(0L, store.read(key))
        assertEquals(JsonPrimitive(true), store.shared.pending().getValue(id).jsonObject["deleted"])
    }

    @Test fun legacyTrailerCannotReplaceMovie() {
        legacy()
        time = 600
        store.save(listOf(key), 12000, 60000)
        assertEquals(45000L, store.read(key))
        assertTrue(store.shared.pending().isEmpty())
    }

    @Test fun legacyClockDoesNotBlockSeek() {
        legacy()
        store.save(listOf(key), 65000, 3600000)
        assertEquals(65000L, store.read(key))
        assertEquals(501L, store.shared.pending().getValue(id).jsonObject.stamp)
    }

    @Test fun removingThroughSecondSourceAlsoDeletesFirstOnPeer() {
        val peer = PlaybackProgress(MemoryPreferences())
        store.save(listOf(key, "vod:vod_b"), 42000, 120000)
        val first = store.shared.pending()
        peer.shared.merge(first)
        store.shared.merge(first, first)
        store.save(listOf("vod:vod_b"), 0, 120000)
        peer.shared.merge(store.shared.pending())
        assertEquals(0L, peer.read(key))
        assertEquals(0L, peer.read("vod:vod_b"))
    }

    private fun record(at: Long, vararg ids: String) = buildJsonObject {
        put("updated_at", at)
        put("position", 25)
        put("duration", 120)
        put("finished", false)
        if (ids.isNotEmpty()) put("ids", JsonArray(ids.map(::JsonPrimitive)))
    }

    @Test fun migratedPointDoesNotReturnWhenTheServerCorrectsTheClock() {
        val hash = playbackHash(key)
        disk.edit().putLong(hash, 40000).putLong("$hash:duration", 120000).putLong("$hash:at", 3600100).apply()
        store.save(listOf(key), 65000, 120000)
        val sent = store.shared.pending()
        val corrected = JsonObject(sent.getValue(id).jsonObject + ("updated_at" to JsonPrimitive(100)))
        store.shared.merge(records(corrected), sent)
        assertEquals(65000L, store.read(key))
        assertEquals(65000L, store.claim(key, emptyList()))
        assertTrue(disk.all.keys.none { hash in it })
    }

    @Test fun removingReachesEverySourceOfTheTitleAndNoOther() {
        store.shared.merge(buildJsonObject {
            put("vod_a", record(1, "vod_b"))
            put("vod_b", record(2, "vod_c"))
            put("vod_x", record(3, "vod_y"))
        })
        store.save(listOf("vod:vod_c"), 0, 120000)
        assertEquals(setOf("vod_a", "vod_b", "vod_c"), store.shared.pending().keys)
        assertEquals(25000L, store.read("vod:vod_x"))
        // Assistir de novo por qualquer fonte vence as exclusões.
        time = 200
        store.save(listOf(key), 31000, 120000)
        assertEquals(31000L, store.read(key))
    }

    private fun JsonObject.with(vararg fields: Pair<String, Any>) = JsonObject(this + fields.associate { (name, value) ->
        name to if (value is Number) JsonPrimitive(value) else JsonPrimitive(value.toString())
    })

    @Test fun oldListDoesNotDeleteAnotherEpisode() {
        store.shared.merge(records(record(100, "vod_b").with("episode" to 1)))
        // O catálogo mudou: hoje são dois episódios, e nenhum cita o outro.
        store.shared.merge(buildJsonObject {
            put("vod_a", record(200).with("episode" to 1))
            put("vod_b", record(300).with("episode" to 2, "position" to 40))
        })
        assertEquals(25000L, store.read(key))
        store.save(listOf(key), 0, 120000)
        assertEquals(setOf("vod_a"), store.shared.pending().keys)
        assertEquals(40000L, store.read("vod:vod_b"))
        assertEquals(0L, store.read(key))
    }

    @Test fun listThatContradictsTheEpisodeNumberIsIgnored() {
        store.shared.merge(buildJsonObject {
            put("vod_a", record(300, "vod_b").with("season" to 1, "episode" to 1))
            put("vod_b", record(100).with("season" to 1, "episode" to 2, "position" to 40))
        })
        assertEquals(40000L, store.read("vod:vod_b"))
        store.save(listOf("vod:vod_b"), 0, 120000)
        assertEquals(setOf("vod_b"), store.shared.pending().keys)
        assertEquals(25000L, store.read(key))
    }

    /** Uma fonte sem registro, citada por dois episódios, não leva de um ao outro. */
    @Test fun sharedSourceDoesNotJoinTwoEpisodes() {
        store.shared.merge(buildJsonObject {
            put("vod_a", record(100, "vod_b").with("episode" to 1))
            put("vod_c", record(300, "vod_b").with("episode" to 2, "position" to 40))
        })
        assertEquals(25000L, store.read(key, listOf("vod:vod_b")))
        assertEquals(0L, store.read("vod:vod_b"))
        store.save(listOf(key, "vod:vod_b"), 0, 120000)
        assertEquals(setOf("vod_a", "vod_b"), store.shared.pending().keys)
        assertEquals(40000L, store.read("vod:vod_c"))
    }

    /** O mesmo, com a fonte sem número a dois passos: a identidade acompanha a busca. */
    @Test fun sourceWithoutNumberDoesNotJoinTwoEpisodes() {
        store.shared.merge(buildJsonObject {
            put("vod_a", record(100, "vod_b").with("episode" to 1))
            put("vod_b", record(90, "vod_c"))
            put("vod_c", record(80).with("episode" to 2, "position" to 40))
        })
        store.save(listOf(key), 0, 120000)
        assertEquals(setOf("vod_a", "vod_b"), store.shared.pending().keys)
        assertEquals(40000L, store.read("vod:vod_c"))
    }

    /** Sai o ponto que a tela mostrou, mesmo que a fonte sem número cite outro episódio antes. */
    @Test fun removingFollowsThePointThatWasShown() {
        store.shared.merge(buildJsonObject {
            put("vod_a", record(100, "vod_b"))
            put("vod_b", record(90).with("episode" to 2, "position" to 40))
            put("vod_d", record(300, "vod_a").with("episode" to 1, "position" to 60))
        })
        assertEquals(60000L, store.read(key))
        store.save(listOf(key), 0, 120000)
        assertEquals(setOf("vod_a", "vod_d"), store.shared.pending().keys)
        assertEquals(0L, store.read(key))
        assertEquals(40000L, store.read("vod:vod_b"))
    }

    @Test fun abandonedSourceDoesNotComeBackAfterADeletion() {
        store.shared.merge(records(record(100, "vod_b")))
        store.shared.merge(records(record(200, "vod_c")))
        store.save(listOf(key), 0, 120000)
        assertEquals(setOf("vod_a", "vod_c"), store.shared.pending().keys)
        time = 300
        store.save(listOf("vod:vod_b"), 31000, 120000)
        assertNull(store.shared.pending().getValue("vod_b").jsonObject["ids"])
        // A fonte que valia na exclusão segue ligada.
        assertEquals(0L, store.read("vod:vod_c"))
    }

    /** A cópia sai antes; a gravação entra entre ela e a edição. */
    private class Racing(private val disk: MemoryPreferences) : android.content.SharedPreferences by disk {
        var play: (() -> Unit)? = null
        override fun getAll() = disk.all.toMap().toMutableMap().also { play?.invoke(); play = null }
    }

    @Test fun pruningKeepsTheLinksOfATitlePlayedMeanwhile() {
        val racing = Racing(disk)
        val device = PlaybackProgress(racing) { time }
        device.shared.merge(buildJsonObject {
            put(id, record(1, "vod_b"))
            for (index in 1..999) put("vod_$index", record(10_000L + index))
        })
        device.save(listOf("vod:vod_novo"), 30000, 120000)
        racing.play = { time = 20_000; device.save(listOf(key), 31000, 120000) }
        device.shared.prune()
        assertEquals(31000L, device.read(key))
        assertEquals(31000L, device.read("vod:vod_b"))
    }

    @Test fun discardedAnswerLeavesNoLink() {
        val racing = Racing(disk)
        val device = PlaybackProgress(racing) { time }
        device.save(listOf(key), 30000, 120000)
        device.shared.merge(buildJsonObject { put("vod_b", record(90)) })
        racing.play = { time = 101; device.save(listOf(key), 31000, 120000) }
        device.shared.merge(records(record(500, "vod_b")))
        assertEquals(31000L, device.read(key))
        device.save(listOf(key), 0, 120000)
        assertEquals(25000L, device.read("vod:vod_b"))
    }

    @Test fun futureSourceDoesNotProtectTheOthers() {
        val now = 1_000_000L
        time = now
        val current = buildJsonObject {
            put("vod_a", record(now + 110_000, "vod_b"))
            put("vod_b", record(now + 500_000))
        }
        store.shared.merge(current)
        store.save(listOf(key), 0, 120000)
        // Como watch_progress.receive: a data além de dois minutos vira a hora do servidor.
        fun capped(all: JsonObject, ceiling: Long) = all.mapValues { (_, value) ->
            value.jsonObject.let { if (it.stamp > now + 120_000) it.with("updated_at" to ceiling) else it }
        }
        val sent = capped(store.shared.pending(), now)
        for ((source, saved) in capped(current, now - 1)) {
            val winner = listOf(saved, sent.getValue(source)).maxWith(progressOrder)
            assertEquals(source, JsonPrimitive(true), winner["deleted"])
        }
    }

    @Test fun pruningKeepsWhatWasNotSentYet() {
        store.shared.merge(buildJsonObject { for (index in 1..1000) put("vod_$index", record(10_000L + index)) })
        store.save(listOf(key), 30000, 120000)
        store.shared.prune()
        assertEquals(setOf(id), store.shared.pending().keys)
        assertEquals(30000L, store.read(key))
        assertEquals(0L, store.read("vod:vod_1"))
        assertEquals(25000L, store.read("vod:vod_2"))
    }

    @Test fun lateClockStillRemovesTheNewestSource() {
        time = 12
        store.shared.merge(buildJsonObject {
            put("vod_a", record(10, "vod_b"))
            put("vod_b", record(100))
        })
        store.save(listOf(key), 0, 120000)
        val sent = store.shared.pending()
        for ((source, last) in listOf("vod_a" to 10, "vod_b" to 100)) {
            val marker = sent.getValue(source).jsonObject
            assertEquals(JsonPrimitive(true), marker["deleted"])
            assertTrue(marker.stamp > last)
        }
    }

    @Test fun ticksAreSpacedAndPauseBypassesTheInterval() {
        assertTrue(SharedProgress.request(true, 100))
        for (time in 101L..20099L step 1000) assertFalse(SharedProgress.request(false, time))
        assertTrue(SharedProgress.request(false, 20100))
        assertTrue(SharedProgress.request(true, 20101))
    }

    @Test fun sameWinnerInBothOrdersAndOnReplay() {
        for (row in fixture("progress-order").jsonArray) {
            val winner = row.jsonObject.getValue("winner")
            val loser = row.jsonObject.getValue("loser")
            for (pair in listOf(listOf(winner, loser), listOf(loser, winner))) {
                val device = SharedProgress(MemoryPreferences())
                for (point in pair + pair.last()) device.merge(records(point))
                assertEquals(row.toString(), winner, device.latest(listOf(key)))
                assertTrue(device.pending().isEmpty())
            }
        }
    }

    @Test fun episodeKeepsOnlyContractFields() {
        val response = fixture("contracts/preferences-progress").jsonObject.getValue("progress").jsonObject
        val local = "addon:series:tt7654321:1:2"
        val wire = response.keys.single()
        val original = response.getValue(wire).jsonObject
        val extended = JsonObject(original + buildJsonObject {
            put("future", "secret")
            put("url", "https://secret.invalid")
            put("headers", buildJsonObject { put("Authorization", "secret") })
            put("logo", "https://cover.invalid/?secret")
            put("title", "a".repeat(250))
        })
        store.shared.merge(JsonObject(mapOf(wire to extended)))
        assertFalse(disk.values.toString().contains("secret"))
        assertEquals(1830500, store.claim(local, emptyList()))
        store.save(listOf(local, "https://private.invalid/video"), 1900000, 3600000)
        val next = store.shared.pending().getValue(wire).jsonObject
        assertEquals(1700000000001L, next.stamp)
        assertEquals(1900000L, next.point)
        assertFalse(disk.values.toString().contains("secret"))
        assertEquals(200, next.getValue("title").jsonPrimitive.content.length)
        assertFalse("future" in next)
        assertEquals(original["series_id"], next["series_id"])
        assertFalse(next.toString().contains("private"))
        assertNull(progressId("addon:movie:https://private.invalid/video"))
        assertNull(progressId("news"))
    }

    @Test fun wholeDocumentAlsoFiltersProgressBeforePostingFavorites() {
        val raw = Json.parseToJsonElement(
            """{"future":true,"progress":{"vod_a":{"position":1,"duration":10,"updated_at":2,
                "logo":"https://name:secret@image.invalid/logo","imdb":"secret","tmdb":-1,
                "series_id":"https://secret.invalid","addon_type":"${"x".repeat(60)}",
                "ids":["https://secret.invalid","vod_b"],"extra":"secret","kind":"secret"},
                "vod_bad":{"deleted":true,"updated_at":3,"url":"secret"},
                "vod_invalid":{"position":-1,"updated_at":1,"duration":10}}}""",
        ).jsonObject
        val built = PreferencesDocument.build(raw, 5, emptyList(), emptyList())
        assertEquals(JsonPrimitive(true), built["future"])
        val progress = built.getValue("progress").jsonObject
        assertFalse("secret" in progress.toString())
        assertEquals(setOf("vod_a", "vod_bad"), progress.keys)
        assertEquals(40, progress.getValue(id).jsonObject.getValue("addon_type").jsonPrimitive.content.length)
        assertEquals(JsonArray(listOf(JsonPrimitive("vod_b"))), progress.getValue(id).jsonObject["ids"])
    }

    @Test fun delayedReplyNeverErasesLaterSeekAndAcceptedClockReplacesFuture() {
        time = 900000
        store.save(listOf(key), 44000, 100000)
        val sent = store.shared.pending()
        val corrected = records(JsonObject(sent.getValue(id).jsonObject + ("updated_at" to JsonPrimitive(200))))
        store.save(listOf(key), 51000, 100000)
        store.shared.merge(corrected, sent)
        val latest = store.shared.pending()
        assertEquals(51000L, latest.getValue(id).jsonObject.point)
        val accepted = records(JsonObject(latest.getValue(id).jsonObject + ("updated_at" to JsonPrimitive(201))))
        store.shared.merge(accepted, latest)
        assertTrue(store.shared.pending().isEmpty())
        assertEquals(201L, store.shared.latest(listOf(key))!!.stamp)
        time = 210
        store.save(listOf(key), 53000, 100000)
        assertEquals(210L, store.shared.pending().getValue(id).jsonObject.stamp)
        store.shared.merge(JsonObject(emptyMap()), store.shared.pending())
        assertTrue(store.shared.pending().isEmpty())
        assertEquals(53000, store.read(key))
    }

    @Test fun finishedDeletedAndRewatchSurviveRestartAndStalePeer() {
        store.save(listOf(key), 42000, 100000)
        val stale = store.shared.pending()
        store.save(listOf(key), 95000, 100000)
        store.shared.merge(stale)
        assertEquals(JsonPrimitive(true), store.shared.pending().getValue(id).jsonObject["finished"])
        store.save(listOf(key), 0, 100000)
        assertEquals(0, PlaybackProgress(disk).read(key))
        store.save(listOf(key), 43000, 100000)
        assertEquals(.43f, store.fraction(key, emptyList()))
        store.save(listOf(key), 0, 100000)
        val deleted = store.shared.pending()
        assertEquals(setOf("updated_at", "deleted"), deleted.getValue(id).jsonObject.keys)
        val peer = PlaybackProgress(MemoryPreferences())
        peer.shared.merge(stale)
        peer.shared.merge(deleted)
        peer.shared.merge(stale)
        assertEquals(0L, peer.claim(key, emptyList()))
        assertNull(peer.fraction(key, emptyList()))
        assertTrue(peer.shared.pending().isEmpty())
    }

    @Test fun onlyNewestThousandRemainAndSourceAliasesCanResume() {
        val batch = buildJsonObject {
            for (index in 1..1001) put("vod_$index", buildJsonObject {
                put("updated_at", index)
                put("position", 40)
                put("duration", 120)
                put("ids", JsonArray(listOf(JsonPrimitive("vod_alias$index"))))
            })
        }
        store.shared.merge(batch)
        assertTrue(store.shared.pending().isEmpty())
        assertEquals(0L, store.read("vod:vod_1"))
        assertEquals(0L, store.read("vod:vod_alias1"))
        assertEquals(40000L, store.read("vod:vod_alias1001"))
    }

    @Test fun oldServerKeepsItsOwnDocumentAndPendingMovie() = runBlocking {
        val doc = fixture("contracts/preferences").jsonObject.getValue("preferences").jsonObject
        val old = JsonObject(doc - "progress" + ("future" to JsonPrimitive(42)))
        val parsed = PreferencesDocument.parse(old)
        val built = PreferencesDocument.build(old, 10, parsed.favorites, parsed.history)
        assertEquals(old["future"], built["future"])
        assertEquals(old["vod_progress"], built["vod_progress"])
        assertFalse("progress" in built)
        store.save(listOf("addon:movie:tt1234567"), 40000, 100000)
        PreferencesSyncClient("http://127.0.0.1:1", { error("não deve enviar") }).syncProgress(built, store.shared)
        assertEquals(40000L, store.shared.pending().getValue("addon:movie:tt1234567").jsonObject.point)
    }

    @Test fun pauseOfflineRetryOnRestartThenResumeOnSecondDevice() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val document = fixture("contracts/preferences").jsonObject.getValue("preferences").jsonObject
        var saved = document.getValue("progress").jsonObject
        var posts = 0
        server.createContext("/api/preferences") { request ->
            val response = if (request.requestMethod == "GET") {
                buildJsonObject { put("preferences", JsonObject(document + ("progress" to saved))) }
            } else {
                val body = Json.parseToJsonElement(request.requestBody.bufferedReader().readText()).jsonObject
                check(body.keys == setOf("progress"))
                if (++posts == 1) {
                    request.sendResponseHeaders(200, 500)
                    request.responseBody.write("""{"ok":true,"progress":""".toByteArray())
                    request.responseBody.flush()
                    request.close()
                    return@createContext
                }
                saved = body.getValue("progress").jsonObject
                buildJsonObject { put("progress", saved) }
            }
            val bytes = JsonObject(response + ("ok" to JsonPrimitive(true))).toString().toByteArray()
            request.sendResponseHeaders(200, bytes.size.toLong())
            request.responseBody.use { it.write(bytes) }
        }
        server.start()
        try {
            suspend fun sync(device: PlaybackProgress) {
                val client = PreferencesSyncClient("http://127.0.0.1:${server.address.port}", { "swd_token_de_teste_com_tamanho" })
                client.syncProgress(client.fetch().document, device.shared)
            }
            store.save(listOf(key, "vod:vod_b"), 42100, 100000)
            val failure = runCatching { sync(store) }.exceptionOrNull()
            assertEquals(failure?.javaClass?.simpleName, 1, posts)
            assertNotNull("Resposta interrompida não pode confirmar o envio", failure)
            val reopened = PlaybackProgress(disk)
            assertEquals(42100L, reopened.read(key))
            assertEquals(setOf(id), reopened.shared.pending().keys)
            sync(reopened)
            assertTrue(reopened.shared.pending().isEmpty())
            val tv = PlaybackProgress(MemoryPreferences())
            sync(tv)
            assertEquals(42100L, tv.read(key))
            assertEquals(42100L, tv.claim(key, emptyList()))
            assertEquals(42100L, tv.read("vod:vod_b"))
            assertEquals(2, posts)
        } finally {
            server.stop(0)
        }
    }
}
