package com.streamworks.android.player

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.awaitMain
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.ControlRoomEndpoint
import com.streamworks.android.data.ExternalSubtitle
import kotlinx.coroutines.runBlocking
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.shadows.ShadowNetworkCapabilities
import java.util.concurrent.CopyOnWriteArrayList

/**
 * COV-09: o controlador com o ExoPlayer de verdade e um servidor HTTP local. O
 * Robolectric não tem decoder, então nenhuma faixa toca, mas abertura, relógio,
 * fim, erro e reabertura seguem o caminho do aparelho. O "canal" é um WAV curto:
 * terminar é a queda mais comum de um painel, que fecha a transmissão sem erro.
 */
@RunWith(AndroidJUnit4::class)
class PlaybackControllerPlaybackTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    private val server = MockWebServer()
    private val asked = CopyOnWriteArrayList<RecordedRequest>()
    private val answers = java.util.concurrent.ConcurrentHashMap<String, () -> MockResponse>()
    private lateinit var playback: PlaybackController

    @Before
    fun setUp() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                asked += request
                return answers[request.url.encodedPath]?.invoke() ?: status(404)
            }
        }
        server.start()
        playback = PlaybackController(context)
    }

    @After
    fun tearDown() {
        playback.release()
        server.close()
    }

    private fun status(code: Int) = MockResponse.Builder().code(code).build()
    private fun url(path: String) = server.url(path).toString()
    private fun count(path: String) = asked.count { it.url.encodedPath == path }
    private val player get() = playback.localPlayer

    /** WAV mudo, 8 kHz, mono, 8 bits: um byte por amostra. */
    private fun wav(seconds: Int): Buffer {
        val size = seconds * 8_000
        return Buffer().writeUtf8("RIFF").writeIntLe(36 + size).writeUtf8("WAVEfmt ").writeIntLe(16)
            .writeShortLe(1).writeShortLe(1).writeIntLe(8_000).writeIntLe(8_000).writeShortLe(1).writeShortLe(8)
            .writeUtf8("data").writeIntLe(size).write(ByteArray(size) { 0x80.toByte() })
    }

    private fun serve(path: String, seconds: Int) {
        val body = wav(seconds).readByteString()
        answers[path] = { MockResponse.Builder().code(200).body(Buffer().write(body)).build() }
    }

    private fun open(path: String, token: Long = 0, headers: Map<String, String> = emptyMap()) =
        playback.setMedia(url(path), "Canal", "Categoria", reloadToken = token, headers = headers)

    private fun awaitPlaying() = awaitMain("tocando") { player.isPlaying }

    @Test
    fun closedBroadcastReopensTheSameSource() {
        serve("/canal", 2)
        open("/canal")
        awaitPlaying()
        assertTrue(playback.liveHasPlayed)
        assertFalse(playback.isRecording)
        assertEquals("Canal", player.mediaMetadata.title.toString())

        awaitMain("segunda abertura") { count("/canal") >= 2 && player.isPlaying && !playback.isRecovering }
        assertNull("queda que voltou não é erro", player.playerError)
        assertEquals(url("/canal"), playback.openUrl)

        // O mesmo pedido não recomeça o canal; um pedido novo, sim.
        val item = player.currentMediaItem
        open("/canal")
        assertTrue(item === player.currentMediaItem)
        open("/canal", token = 1)
        assertFalse(item === player.currentMediaItem)

        playback.stopAndClear()
        assertNull(playback.openUrl)
        assertEquals(0, player.mediaItemCount)
    }

    @Test
    fun sourceThatNeverOpenedShowsItsError() {
        answers["/canal"] = { status(403) }
        open("/canal")
        awaitMain("erro na tela") { player.playerError != null }
        val error = player.playerError!!
        assertEquals(PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS, error.errorCode)
        assertFalse(playback.isRecovered(error))
        assertFalse(playback.isRecovering)
        assertFalse(playback.liveHasPlayed)
    }

    @Test
    fun deadSourceIsHandedOverOnceThereIsAnother() {
        serve("/canal", 2)
        val drops = mutableListOf<LiveDrop>()
        playback.hasAlternativeSource = { true }
        playback.hasFreshSource = { true }
        playback.onLiveDropped = { drops += it }
        open("/canal")
        awaitPlaying()
        answers["/canal"] = { status(503) }

        awaitMain("queda") { playback.isRecovering }
        // A última recusa chega à tela como erro: é ela que abre a outra fonte.
        awaitMain("desistência") { !playback.isRecovering && player.playerError != null }
        assertFalse(playback.isRecovered(player.playerError!!))
        assertEquals("uma queda, um aviso", 1, drops.size)
        assertEquals(Player.STATE_IDLE, player.playbackState)
    }

    @Test
    fun panelWithoutHlsFallsBackToThePublishedTransportStream() {
        answers["/live/teste/senha/7.m3u8"] = { status(404) }
        open("/live/teste/senha/7.ts")
        awaitMain("TS da mesma fonte") { count("/live/teste/senha/7.ts") > 0 }
        assertTrue(count("/live/teste/senha/7.m3u8") > 0)
        assertEquals("a tela só conhece a URL publicada", url("/live/teste/senha/7.ts"), playback.openUrl)
        assertEquals("video/mp2t", player.currentMediaItem?.localConfiguration?.mimeType)

        // Cabeçalho privado pode não valer no caminho HLS: vai direto ao TS.
        val before = asked.size
        open("/live/teste/senha/8.ts", headers = mapOf("Referer" to "https://fixture.invalid/"))
        awaitMain("TS direto") { count("/live/teste/senha/8.ts") > 0 }
        assertTrue(asked.drop(before).none { it.url.encodedPath.endsWith(".m3u8") })
    }

    @Test
    fun hlsAddressThatServesSomethingElseIsReadByItsBytes() {
        answers["/canal.m3u8"] = { MockResponse.Builder().code(200).body("isto não é um manifesto").build() }
        open("/canal.m3u8")
        awaitMain("nova leitura como TS") {
            player.currentMediaItem?.localConfiguration?.mimeType == "video/mp2t" && count("/canal.m3u8") >= 2
        }
        assertEquals(url("/canal.m3u8"), playback.openUrl)
    }

    @Test
    fun dropWhilePausedWaitsForPlay() {
        serve("/canal", 3)
        open("/canal")
        awaitPlaying()
        answers["/canal"] = { status(503) }
        awaitMain("queda") { playback.isRecovering }
        player.pause()
        awaitMain("espera o play") { playback.isWaitingForPlay }
        assertFalse(playback.isRecovering)
        val held = playback.liveNow()
        serve("/canal", 60)
        val requests = count("/canal")
        awaitMain("tempo passando") { android.os.SystemClock.elapsedRealtime() - held > 2_000 }
        assertEquals("o relógio da recuperação fica parado", held, playback.liveNow())
        assertEquals("pausado não pede nada", requests, count("/canal"))

        player.play()
        assertTrue(playback.isRecovering)
        awaitPlaying()
        assertFalse(playback.isWaitingForPlay)
        assertFalse(playback.isRecovering)
    }

    @Test
    fun withoutNetworkItWaitsInsteadOfSpendingAttempts() {
        serve("/canal", 2)
        open("/canal")
        awaitPlaying()
        val network = connectivity.activeNetwork!!
        @Suppress("DEPRECATION") val info = connectivity.activeNetworkInfo
        shadowOf(connectivity).setActiveNetworkInfo(null)
        awaitMain("espera pela rede") { shadowOf(connectivity).networkCallbacks.isNotEmpty() }
        val requests = count("/canal")
        assertTrue(playback.isRecovering)
        assertFalse(playback.canAssessVodSource())

        serve("/canal", 60)
        shadowOf(connectivity).setActiveNetworkInfo(info)
        shadowOf(connectivity).networkCallbacks.forEach { it.onAvailable(network) }
        awaitMain("de volta com a rede") { count("/canal") > requests && player.isPlaying && !playback.isRecovering }
        assertTrue("a escuta da rede acabou", shadowOf(connectivity).networkCallbacks.isEmpty())
    }

    @Test
    fun vodSourceIsOnlyJudgedOnAValidatedNetwork() {
        val capabilities = ShadowNetworkCapabilities.newInstance()
        shadowOf(connectivity).setNetworkCapabilities(connectivity.activeNetwork, capabilities)
        assertFalse(playback.canAssessVodSource())
        shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        assertTrue(playback.canAssessVodSource())
    }

    @Test
    fun liveDoesNotWriteAndExitingAPausedMovieDoesNotReviveDeletedProgress() {
        val store = PlaybackProgress(context)
        serve("/canal", 120)
        open("/canal")
        awaitPlaying()
        playback.stopAndClear()
        assertTrue(store.shared.pending().isEmpty())

        val key = "vod:vod_film"
        serve("/filme", 120)
        store.shared.merge(kotlinx.serialization.json.Json.parseToJsonElement(
            """{"vod_film":{"updated_at":100,"position":42.1,"duration":120}}""",
        ) as kotlinx.serialization.json.JsonObject)
        playback.setMedia(url("/filme"), "Filme", "", resumePlayback = true, progressKey = key)
        assertEquals(42100L, player.currentPosition)
        awaitPlaying()
        player.pause()
        playback.saveProgress()
        store.shared.merge(kotlinx.serialization.json.Json.parseToJsonElement(
            """{"vod_film":{"updated_at":99999999999999,"deleted":true}}""",
        ) as kotlinx.serialization.json.JsonObject)
        playback.stopAndClear()
        assertEquals(0L, store.read(key))
        assertTrue(store.shared.pending().isEmpty())
    }

    @Test
    fun movieResumesFromThePointSavedByTheTitle() {
        serve("/filme-a", 120)
        serve("/filme-b", 120)
        playback.setMedia(url("/filme-a"), "Filme", "", resumePlayback = true, progressKey = "vod:1")
        awaitPlaying()
        assertFalse("filme não é canal", playback.liveHasPlayed)
        // Pausado: a saída de áudio falsa consome o filme inteiro de uma vez.
        player.pause()
        player.seekTo(42_000)
        awaitMain("salto feito") { player.playbackState == Player.STATE_READY && player.currentPosition == 42_000L }
        playback.stopAndClear()

        // Outra fonte do mesmo título retoma do mesmo ponto.
        playback.setMedia(url("/filme-b"), "Filme", "", resumePlayback = true, progressKey = "vod:1")
        // Antes de tocar, pelo mesmo motivo: depois a posição já pode ser a do fim.
        assertEquals(42_000L, player.currentPosition)
        awaitPlaying()

        // Quem termina o filme recomeça do início.
        player.seekTo(119_500)
        awaitMain("fim do filme") { player.playbackState == Player.STATE_ENDED }
        assertFalse(playback.isRecovering)
        assertEquals(0, PlaybackProgress(context).read("vod:1"))
    }

    @Test
    fun privateHeadersStayWithTheSource() {
        MockWebServer().use { other ->
            val elsewhere = CopyOnWriteArrayList<RecordedRequest>()
            val body = wav(60).readByteString()
            other.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse {
                    elsewhere += request
                    return MockResponse.Builder().code(200).body(Buffer().write(body)).build()
                }
            }
            other.start()
            answers["/canal"] = { MockResponse.Builder().code(302).addHeader("Location", other.url("/destino")).build() }
            open("/canal", headers = mapOf("cookie" to "sessao=1", "user-agent" to "Player/1", "X-Outro" to "não passa"))
            awaitPlaying()

            val first = asked.first { it.url.encodedPath == "/canal" }
            assertEquals("sessao=1", first.headers["Cookie"])
            assertEquals("Player/1", first.headers["User-Agent"])
            assertNull(first.headers["X-Outro"])
            assertNull("o cookie não segue para outra origem", elsewhere.first().headers["Cookie"])
            assertEquals("Player/1", elsewhere.first().headers["User-Agent"])
        }
    }

    @Test
    fun subtitlesComeOnlyFromTheOwnServerWithItsCredential() = runBlocking<Unit> {
        val token = "swd_" + "b".repeat(43)
        ControlRoomEndpoint(context).save(url("/"), allowCleartext = true)
        CatalogCredentialStore(context).save(token)
        serve("/filme", 60)
        answers["/legenda"] = { MockResponse.Builder().code(200).body("WEBVTT\n\n00:01.000 --> 00:02.000\nOi\n").build() }
        playback.setMedia(
            url("/filme"), "Filme", "", resumePlayback = true,
            subtitles = listOf(
                ExternalSubtitle(url("/legenda"), "pt", "Português"),
                ExternalSubtitle("https://fixture.invalid/legenda", "en", "Inglês"),
            ),
        )
        awaitPlaying()

        val texts = player.currentTracks.groups.map { it.getTrackFormat(0) }.filter { it.label != null }
        assertEquals(listOf("Português"), texts.map { it.label })
        assertEquals("Bearer $token", asked.first { it.url.encodedPath == "/legenda" }.headers["Authorization"])
        assertNull("a credencial é do servidor, não da fonte", asked.first { it.url.encodedPath == "/filme" }.headers["Authorization"])
    }

    @Test
    fun sourceOpenedInTheBackgroundIsAdoptedByTheScreen() {
        serve("/a", 60)
        serve("/b", 60)
        open("/a")
        awaitPlaying()
        playback.switchingTo(url("/b"))
        playback.openBehindScreen(url("/b"), "Canal", "Categoria", emptyMap())
        awaitMain("reserva tocando") { player.isPlaying && count("/b") > 0 }
        val item = player.currentMediaItem

        playback.screenReturned()
        open("/b", token = 5)
        assertTrue("a tela adota o que já toca", item === player.currentMediaItem)
    }

    @Test
    fun silentReserveInTheBackgroundIsGivenUp() {
        serve("/a", 60)
        // Aceita a conexão e não manda nada.
        answers["/b"] = { MockResponse.Builder().code(200).body(wav(60)).headersDelay(30, java.util.concurrent.TimeUnit.SECONDS).build() }
        var lost = 0
        playback.onLiveLost = { lost++ }
        open("/a")
        awaitPlaying()
        playback.openBehindScreen(url("/b"), "Canal", "", emptyMap())
        awaitMain("prazo vencido") { lost == 1 }
        assertEquals(Player.STATE_IDLE, player.playbackState)
        assertEquals("o item fica para tentar de novo", 1, player.mediaItemCount)
    }

    @Test
    fun changingThePlayerKeepsTheItemThePointAndThePause() {
        serve("/filme", 120)
        playback.setMedia(url("/filme"), "Filme", "", resumePlayback = true, progressKey = "vod:2")
        awaitPlaying()
        player.seekTo(30_000)
        awaitMain("salto feito") { player.playbackState == Player.STATE_READY && player.currentPosition >= 30_000 }
        val other = ExoPlayer.Builder(context).build()
        try {
            playback.switchTo(other)
            assertTrue(playback.activePlayer === other)
            assertFalse("dois players não tocam juntos", player.playWhenReady)
            assertTrue(other.playWhenReady)
            assertEquals(url("/filme"), other.currentMediaItem?.localConfiguration?.uri.toString())
            assertTrue(other.currentPosition in 30_000..32_000)
            other.pause()

            playback.switchTo(player)
            assertNotNull(player.currentMediaItem)
            assertTrue(player.currentPosition in 30_000..32_000)
            assertFalse(player.playWhenReady)
        } finally {
            other.release()
        }
    }

    @Test
    fun liveChannelEntersTheOtherPlayerAtItsStart() {
        serve("/canal", 60)
        open("/canal")
        awaitPlaying()
        awaitMain("canal andando") { player.currentPosition > 5_000 }
        val other = ExoPlayer.Builder(context).build()
        try {
            playback.switchTo(other)
            assertTrue("a posição da outra janela não vale", other.currentPosition < 1_000)
            assertTrue(other.playWhenReady)
            // O receptor cuida da própria recuperação: nada reabre por aqui.
            other.stop()
            assertFalse(playback.isRecovering)
        } finally {
            playback.switchTo(player)
            other.release()
        }
    }
}
