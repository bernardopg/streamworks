package com.streamworks.android.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class PlaybackReportTest {
    @get:Rule val folder = TemporaryFolder()

    private class RecordingSink : PlaybackSink {
        val calls = mutableListOf<String>()
        override fun started(kind: String, startupMs: Long) { calls += "started:$kind:$startupMs" }
        override fun failed(kind: String, error: String) { calls += "failed:$kind:$error" }
        override fun ended(kind: String, watch: WatchSummary) { calls += "ended:$kind:$watch" }
    }

    private var now = 1_000L
    private val sink = RecordingSink()
    private val tracker = PlaybackAttemptTracker({ now }, sink)

    private lateinit var server: MockWebServer

    @Before fun startServer() {
        server = MockWebServer()
        server.start()
        // O envio agendado não corre durante o teste: ele manda à mão.
        PlaybackReporter.flushDelayMs = 60 * 60 * 1000L
    }

    @After fun stopServer() {
        PlaybackReporter.flushDelayMs = PlaybackReporter.FLUSH_DELAY_MS
        server.close()
    }

    private fun event(id: String, kind: String = "live") =
        PlaybackEvent(id = id, kind = kind, outcome = "started", client = "android", startup_ms = 10)

    @Test fun readyReportsOnceWithTheTimeSinceTheMediaArrived() {
        tracker.begin("vod")
        now += 1_850
        tracker.ready()
        now += 5_000
        tracker.ready()
        tracker.failed("ERROR_CODE_IO_NETWORK_CONNECTION_FAILED")
        assertEquals(listOf("started:vod:1850"), sink.calls)
    }

    @Test fun failureBeforeTheFirstFrameReportsTheErrorClass() {
        tracker.begin("live")
        tracker.failed("ERROR_CODE_IO_BAD_HTTP_STATUS")
        tracker.ready()
        assertEquals(listOf("failed:live:io_bad_http_status"), sink.calls)
    }

    @Test fun newMediaIsANewAttempt() {
        tracker.begin("live")
        tracker.ready()
        tracker.begin("live")
        now += 300
        tracker.ready()
        assertEquals(listOf("started:live:0", "started:live:300"), sink.calls)
    }

    private fun play(ms: Long) {
        tracker.ready()
        tracker.watch(WatchState.PLAYING)
        now += ms
    }

    @Test fun sessionCrossesAutomaticSwitchesAndEndsOnce() {
        tracker.begin("live")
        play(10_000)
        tracker.watch(WatchState.STALLED)
        now += 2_000
        tracker.beginAutomatic("live", otherSource = false)
        now += 1_000
        tracker.beginAutomatic("live", otherSource = true)
        now += 500
        play(4_000)
        tracker.end()
        tracker.end()
        assertEquals(
            listOf("started:live:0", "started:live:500", "ended:live:${WatchSummary(14_000, 3_500, 1, 1)}"),
            sink.calls,
        )
    }

    @Test fun anotherChoiceEndsTheSessionBeforeTheNewAttempt() {
        tracker.begin("live")
        play(3_000)
        tracker.begin("vod")
        play(5_000)
        tracker.end()
        assertEquals(
            listOf(
                "started:live:0", "ended:live:${WatchSummary(3_000, 0, 0, 0)}",
                "started:vod:0", "ended:vod:${WatchSummary(5_000, 0, 0, 0)}",
            ),
            sink.calls,
        )
    }

    @Test fun zappingAndSourcesThatNeverOpenedLeaveNoSession() {
        tracker.begin("live")
        play(999)
        tracker.begin("live")
        tracker.beginAutomatic("live", otherSource = true)
        tracker.failed("ERROR_CODE_TIMEOUT")
        tracker.end()
        assertEquals(listOf("started:live:0", "failed:live:timeout"), sink.calls)
    }

    @Test fun nothingIsReportedWithoutMedia() {
        tracker.ready()
        tracker.failed("ERROR_CODE_TIMEOUT")
        tracker.end()
        assertTrue(sink.calls.isEmpty())
    }

    @Test fun clockGoingBackwardsNeverGivesANegativeTime() {
        tracker.begin("live")
        now -= 50
        tracker.ready()
        assertEquals(listOf("started:live:0"), sink.calls)
    }

    @Test fun errorClassIsShortAndSafe() {
        assertEquals("decoding_failed", playbackErrorClass("ERROR_CODE_DECODING_FAILED"))
        assertEquals("desconhecido", playbackErrorClass("ERROR_CODE_"))
        assertEquals("x_y", playbackErrorClass("X Y"))
        assertEquals(40, playbackErrorClass("A".repeat(80)).length)
    }

    @Test fun queueSurvivesRestartAndKeepsOnlyTheNewest() {
        val file = folder.root.resolve("q/playback-events.json")
        val queue = PlaybackEventQueue(file, max = 3)
        (1..5).forEach { queue.add(event("evento-$it")) }
        val reopened = PlaybackEventQueue(file, max = 3)
        assertEquals(listOf("evento-3", "evento-4", "evento-5"), reopened.all().map { it.id })
        reopened.remove(setOf("evento-3", "evento-5"))
        assertEquals(listOf("evento-4"), queue.all().map { it.id })
        reopened.remove(setOf("evento-4"))
        assertFalse(file.exists())
    }

    @Test fun brokenQueueFileReadsAsEmpty() {
        val file = folder.root.resolve("playback-events.json")
        file.writeText("{quebrado")
        assertTrue(PlaybackEventQueue(file).all().isEmpty())
    }

    @Test fun clientPostsTheBatchWithTheDeviceBearer() = runBlocking {
        server.enqueue(MockResponse.Builder().code(200).body("""{"ok":true}""").build())
        val failed = PlaybackEvent("evento-2", "vod", "failed", "android-tv", error = "timeout")
        val status = PlaybackEventsClient(server.url("/").toString(), { "swd_token" })
            .send(listOf(event("evento-1"), failed))
        assertEquals(200, status)
        val request = server.takeRequest()
        assertEquals("/api/playback-events", request.url.encodedPath)
        assertEquals("Bearer swd_token", request.headers["Authorization"])
        val events = Json.parseToJsonElement(request.body!!.utf8()).jsonObject["events"]!!.jsonArray
        assertEquals("evento-1", events[0].jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals("10", events[0].jsonObject["startup_ms"]!!.jsonPrimitive.content)
        assertNull(events[0].jsonObject["error"])
        assertEquals("timeout", events[1].jsonObject["error"]!!.jsonPrimitive.content)
        assertNull(events[1].jsonObject["startup_ms"])
    }

    @Test fun clientWithoutTokenStillAsksAndReturnsTheStatus() = runBlocking {
        server.enqueue(MockResponse.Builder().code(401).build())
        val status = PlaybackEventsClient(server.url("/").toString(), { "" }).send(listOf(event("evento-1")))
        assertEquals(401, status)
        assertNull(server.takeRequest().headers["Authorization"])
    }

    @Test fun unreachableOrInvalidServerGivesZero() = runBlocking {
        assertEquals(0, PlaybackEventsClient("não é url", { "" }).send(listOf(event("evento-1"))))
        assertEquals(0, PlaybackEventsClient(server.url("/").toString(), { "inválido\n" }).send(emptyList()))
    }

    @Test fun reporterSendsTheQueueAndKeepsItWhenTheServerFails() = runBlocking {
        server.enqueue(MockResponse.Builder().code(503).build())
        server.enqueue(MockResponse.Builder().code(200).body("""{"ok":true}""").build())
        val files = folder.newFolder("app")
        val base = server.url("/").toString()
        PlaybackReporter.configure(files, { base }, { "swd_token" }, television = true)
        // O envio da abertura acha a fila vazia e não chega ao servidor.
        PlaybackReporter.awaitPendingWritesForTests()
        PlaybackReporter.started("live", 900)
        PlaybackReporter.failed("vod", "timeout")
        PlaybackReporter.ended("live", WatchSummary(60_000, 1_500, 2, 1))
        PlaybackReporter.awaitPendingWritesForTests()
        val queue = PlaybackEventQueue(files.resolve("playback-events.json"))
        assertEquals(List(3) { "android-tv" }, queue.all().map { it.client })
        val ended = queue.all().last()
        assertEquals("ended", ended.outcome)
        assertEquals(listOf(60_000L, 1_500L), listOf(ended.watched_ms, ended.stalled_ms))
        assertEquals(listOf(2, 1), listOf(ended.stalls, ended.switches))
        assertNull(ended.startup_ms)

        PlaybackReporter.flush()
        assertEquals(3, queue.all().size)
        PlaybackReporter.flush()
        assertTrue(queue.all().isEmpty())
        assertEquals(2, server.requestCount)
    }

    @Test fun theTokenIsAskedForTheServerOfTheRequest() = runBlocking {
        server.enqueue(MockResponse.Builder().code(200).body("""{"ok":true}""").build())
        val old = server.url("/").toString()
        var current = old
        val asked = mutableListOf<String>()
        // A troca de servidor entra entre a escolha do endereço e a leitura do token.
        PlaybackReporter.configure(folder.newFolder("troca"), { current.also { current = "http://novo.invalid" } }, { asked += it; "" }, television = false)
        PlaybackReporter.awaitPendingWritesForTests()
        current = old
        PlaybackReporter.started("live", 10)
        PlaybackReporter.awaitPendingWritesForTests()
        current = old
        PlaybackReporter.flush()
        assertEquals(listOf(old), asked)
    }

    @Test fun standaloneModeKeepsNothing() {
        val files = folder.newFolder("standalone")
        PlaybackReporter.configure(files, { "" }, { "" }, television = false)
        PlaybackReporter.started("live", 10)
        runBlocking { PlaybackReporter.awaitPendingWritesForTests() }
        assertTrue(PlaybackEventQueue(files.resolve("playback-events.json")).all().isEmpty())
    }
}
