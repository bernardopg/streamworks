package com.streamworks.android

import android.view.KeyEvent
import androidx.compose.ui.test.assertIsFocused
import com.streamworks.android.data.AddonSource
import com.streamworks.android.data.AddonStream
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.toPlaybackGroup
import com.streamworks.android.player.PlaybackProgress
import java.util.concurrent.LinkedBlockingQueue
import androidx.activity.ComponentActivity
import androidx.compose.foundation.LocalIndication
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.test.ComposeTimeoutException
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.media3.common.Player
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.ui.CHANNEL_NUMBER_DELAY_MS
import com.streamworks.android.ui.VOD_ID_PREFIX
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.GuideInfo
import com.streamworks.android.data.GuideProgramme
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.ui.FormFactor
import com.streamworks.android.ui.LocalFormFactor
import com.streamworks.android.ui.PlayerOverlay
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.TvFocusIndication
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.ConcurrentHashMap

/**
 * COV-10: a tela do player inteira, com o ExoPlayer de verdade e um servidor
 * HTTP local. O "canal" é um WAV mudo, que toca sem depender de codec de vídeo.
 */
@RunWith(AndroidJUnit4::class)
class PlayerOverlayTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val server = MockWebServer()

    /** Caminhos no ar; os outros respondem 404. */
    private val onAir = ConcurrentHashMap.newKeySet<String>()

    private var url by mutableStateOf("")
    private var token by mutableStateOf(0L)
    private var controller: PlaybackController? = null
    private var shown by mutableStateOf(true)
    private val picks = mutableListOf<String>()
    private val reports = mutableListOf<String>()
    private val played = mutableListOf<String>()
    private val zaps = mutableListOf<Int>()
    private var retries = 0
    private var closed = 0

    private val events = LinkedBlockingQueue<RecordedRequest>()
    private var slowResolve = false
    private var resolvedPath = "/api/addons/acestream/sessao/audio.wav"

    @Before
    fun setUp() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse =
                if (request.url.encodedPath.endsWith("/resolve")) {
                    events.add(request)
                    MockResponse.Builder().body("""{"ok":true,"url":"$resolvedPath"}""").apply {
                        if (slowResolve) headersDelay(4, java.util.concurrent.TimeUnit.SECONDS)
                    }.build()
                } else if (request.url.encodedPath.endsWith("/stop")) {
                    events.add(request)
                    MockResponse.Builder().body("""{"ok":true,"stopped":true}""").build()
                } else if (request.url.encodedPath in onAir) MockResponse.Builder().code(200).body(wav(60)).build()
                else if (request.url.encodedPath == "/lenta") MockResponse.Builder().code(200).body(wav(60))
                    .headersDelay(4, java.util.concurrent.TimeUnit.SECONDS).build()
                else MockResponse.Builder().code(404).build()
        }
        server.start()
    }

    @After
    fun tearDown() {
        compose.runOnUiThread { controller?.stopAndClear(); shown = false }
        compose.waitForIdle()
        server.close()
    }

    /** WAV mudo, 8 kHz, mono, 8 bits: um byte por amostra. */
    private fun wav(seconds: Int): Buffer {
        val size = seconds * 8_000
        return Buffer().writeUtf8("RIFF").writeIntLe(36 + size).writeUtf8("WAVEfmt ").writeIntLe(16)
            .writeShortLe(1).writeShortLe(1).writeIntLe(8_000).writeIntLe(8_000).writeShortLe(1).writeShortLe(8)
            .writeUtf8("data").writeIntLe(size).write(ByteArray(size) { 0x80.toByte() })
    }

    private fun address(path: String) = server.url(path).toString()

    private fun source(path: String, quality: String, country: String = "BR", label: String = "", prefix: String = "") = ChannelVariant(
        id = "$prefix$path", title = "Canal Fixture", url = address(path), source = "fonte", quality = quality, country = country, label = label,
    )

    private fun card(vararg variants: ChannelVariant, key: String = "canal", name: String = "Canal Fixture") = ChannelGroup(
        key = key, display_name = name, brand = "Canal", group = "Esportes", country = variants.first().country,
        variant_count = variants.size, primary = variants.first(), variants = variants.toList(),
    )

    private fun open(
        group: ChannelGroup,
        tv: Boolean = false,
        related: List<ChannelGroup> = emptyList(),
        channels: List<ChannelGroup> = emptyList(),
        guide: GuideInfo? = null,
    ) {
        url = group.primary.url
        compose.setContent {
            // Com Google Play Services o botão de Cast aparece e exige as cores do tema do app.
            LocalContext.current.setTheme(R.style.AppTheme)
            StreamworksTheme { Remote(tv) { if (shown) Overlay(group, related, channels, guide) } }
        }
        compose.waitForIdle()
    }

    @Composable
    private fun Remote(tv: Boolean, content: @Composable () -> Unit) {
        if (!tv) return content()
        CompositionLocalProvider(LocalFormFactor provides FormFactor.TV, LocalIndication provides TvFocusIndication) { content() }
    }

    @Composable
    private fun Overlay(group: ChannelGroup, related: List<ChannelGroup>, channels: List<ChannelGroup>, guide: GuideInfo?) {
        val active = rememberPlaybackController().require()
        controller = active
        PlayerOverlay(
            controller = active, group = group, currentUrl = url, reloadToken = token,
            onPickVariant = { picks += it; url = it; token++ },
            onRetry = { retries++; token++ },
            onReportBadSource = { reports += it },
            onClose = { closed++ },
            relatedGroups = related,
            onPlayRelated = { played += it.key },
            onZap = if (channels.isEmpty()) null else ({ zaps += it }),
            zapPosition = if (channels.isEmpty()) null else (0 to channels.size),
            loadGuide = guide?.let { info -> { _ -> info } },
            channels = channels,
        )
    }

    private fun shows(text: String) = compose.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty()

    /**
     * No Robolectric o relógio do app só anda quando o teste pede, e a rede é de
     * verdade. Sem dormir também em tempo real, os 18 s de prazo da fonte
     * passavam antes da primeira resposta e o player trocava de fonte.
     */
    private fun waitForPlayer(timeoutMillis: Long, condition: () -> Boolean) = compose.waitForApp(timeoutMillis) {
        Thread.sleep(10)
        condition()
    }

    private fun awaitText(text: String) = waitForPlayer(15_000) { shows(text) }
    /**
     * A fonte abriu e tocou. O fim também vale: no Robolectric a saída de áudio
     * falsa consome o WAV de um filme inteiro de uma vez, antes de a espera olhar.
     */
    private fun awaitPlaying(path: String) = try {
        waitForPlayer(15_000) {
            compose.runOnUiThread {
                val player = controller?.localPlayer
                controller?.openUrl == address(path) && player?.playerError == null &&
                    (player?.isPlaying == true || player?.playbackState == Player.STATE_ENDED)
            }
        }
    } catch (timeout: ComposeTimeoutException) {
        val state = compose.runOnUiThread {
            val player = controller?.localPlayer
            "aberta=${controller?.openUrl} estado=${player?.playbackState} pronto=${player?.playWhenReady} " +
                "posição=${player?.currentPosition} erro=${player?.playerError} escolhas=$picks pedidos=${server.requestCount}"
        }
        throw AssertionError("$path não tocou: $state", timeout)
    }

    /**
     * Vence o prazo do número digitado. Ele corre no relógio do Compose, que no
     * aparelho só anda um quadro (16 ms) por volta da espera: num emulador
     * lento, os 1,8 s passavam dos 5 s de relógio real.
     */
    private fun passNumberDelay() = compose.mainClock.advanceTimeBy(CHANNEL_NUMBER_DELAY_MS)

    private fun key(code: Int) {
        pressKey(code)
        compose.waitForIdle()
    }

    @Test
    fun deadSourceMovesToTheNextOneWithoutAnyTap() {
        onAir += "/reserva"
        open(card(source("/caida", "HD"), source("/reserva", "HD")))
        awaitPlaying("/reserva")
        compose.runOnIdle { assertEquals(listOf(address("/reserva")), picks) }
        compose.onNodeWithText("Não foi possível reproduzir").assertDoesNotExist()
    }

    @Test
    fun onlySourceDownExplainsAndRetryBringsItBack() {
        open(card(source("/unica", "HD")))
        awaitText("Não foi possível reproduzir")
        // Sem outra fonte, a tela não oferece uma troca que não existe.
        compose.onNodeWithText("Próxima fonte").assertDoesNotExist()
        compose.onNodeWithText("Fechar").performClick()
        compose.runOnIdle { assertEquals(1, closed) }

        onAir += "/unica"
        compose.onNodeWithText("Tentar de novo").performClick()
        awaitPlaying("/unica")
        compose.onNodeWithText("Não foi possível reproduzir").assertDoesNotExist()
        compose.runOnIdle { assertEquals(1, retries); assertTrue(picks.isEmpty()) }
    }

    @Test
    fun movieStopsAfterThreeSwitchesAndLeavesTheChoice() {
        val sources = (1..5).map { source("/filme$it", "HD", label = "Dublado", prefix = VOD_ID_PREFIX) }
        open(card(*sources.toTypedArray(), key = "${VOD_ID_PREFIX}filme", name = "Filme Fixture"))
        waitForPlayer(40_000) { picks.size == 3 && shows("Próxima fonte") }
        compose.runOnIdle { assertEquals((2..4).map { address("/filme$it") }, picks) }

        onAir += "/filme5"
        compose.onNodeWithText("Próxima fonte").performClick()
        awaitPlaying("/filme5")
        compose.runOnIdle { assertEquals(address("/filme5"), picks.last()) }
    }

    @Test
    fun portraitPanelSwitchesQualityAndEditionReportsAndOpensRelated() {
        onAir += listOf("/fhd", "/hd", "/us")
        val related = card(source("/outro", "HD"), key = "outro", name = "Canal Parecido")
        open(card(source("/fhd", "FHD"), source("/hd", "HD"), source("/us", "HD", country = "US")), related = listOf(related))
        awaitPlaying("/fhd")
        compose.onNodeWithText("Esportes  ·  Brasil · FHD").assertIsDisplayed()

        compose.onNodeWithText("HD").performClick()
        awaitPlaying("/hd")
        compose.onNodeWithText("EUA").performClick()
        awaitPlaying("/us")
        compose.onNodeWithText("Esportes  ·  EUA · HD").assertIsDisplayed()

        compose.onNodeWithText("Brasil").performClick()
        awaitPlaying("/hd")
        // Denunciar troca sozinho para a fonte seguinte.
        compose.onNodeWithContentDescription("Reportar fonte ruim").performClick()
        awaitPlaying("/us")
        compose.runOnIdle { assertEquals(listOf(address("/hd")), reports) }

        compose.onNodeWithText("Mais de Esportes").performScrollTo().assertIsDisplayed()
        compose.onNode(hasText("Canal Parecido")).performScrollTo().performClick()
        compose.runOnIdle { assertEquals(listOf("outro"), played) }
    }

    @Test
    fun gearSheetPicksTheSourceOfAMovieByLanguage() {
        onAir += listOf("/dublado", "/legendado")
        open(
            card(
                source("/dublado", "HD", label = "Dublado", prefix = VOD_ID_PREFIX),
                source("/legendado", "HD", label = "Legendado", prefix = VOD_ID_PREFIX),
                key = "${VOD_ID_PREFIX}filme", name = "Filme Fixture",
            ),
        )
        awaitPlaying("/dublado")
        // Em pé, as fontes ficam também abaixo do vídeo, com o nome por extenso.
        compose.onNodeWithText("BR · Legendado · HD · Fonte 2").assertExists()
        compose.onNodeWithContentDescription("Configurações do player").performClick()
        awaitText("Reportar fonte ruim e trocar")
        compose.onNodeWithText("Legendado").performClick()
        awaitPlaying("/legendado")
        waitForPlayer(5_000) { !shows("Reportar fonte ruim e trocar") }
    }

    @Test
    fun remoteZapsShowsTheGuideAndOpensTheChannelList() {
        onAir += "/canal"
        val current = card(source("/canal", "HD"))
        val second = card(source("/segundo", "HD"), key = "segundo", name = "Canal Segundo")
        val now = System.currentTimeMillis() / 1000
        val entry = GuideEntry(
            now = GuideProgramme("Jornal Fixture", now - 600, now + 600, "Notícias do dia"),
            next = GuideProgramme("Filme da Noite", now + 600, now + 4_200),
        )
        open(current, tv = true, channels = listOf(current, second), guide = GuideInfo.Found(entry))
        awaitPlaying("/canal")

        key(KeyEvent.KEYCODE_CHANNEL_UP)
        compose.runOnIdle { assertEquals(1, zaps.size) }
        compose.onNodeWithText("Brasil  ·  Esportes  ·  1 de 2").assertExists()

        key(KeyEvent.KEYCODE_INFO)
        waitForPlayer(5_000) { shows("Jornal Fixture") }
        compose.onNodeWithText("Filme da Noite").assertExists()
        compose.onNodeWithText("Notícias do dia").assertExists()
        // A mesma tecla fecha o painel, e o player continua com o controle.
        key(KeyEvent.KEYCODE_INFO)
        compose.onNodeWithTag("channel-info-panel").assertDoesNotExist()

        key(KeyEvent.KEYCODE_BACK)
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        waitForPlayer(5_000) { compose.onAllNodesWithTag("channel-list").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("Canal Segundo").performClick()
        compose.runOnIdle { assertEquals(listOf("segundo"), played) }
        waitForPlayer(5_000) { compose.onAllNodesWithTag("channel-list").fetchSemanticsNodes().isEmpty() }
    }

    @Test
    fun remoteDigitsGoToThatPositionOfTheList() {
        onAir += "/canal"
        val channels = listOf(card(source("/canal", "HD"))) +
            (2..12).map { card(source("/c$it", "HD"), key = "c$it", name = "Canal $it") }
        open(channels.first(), tv = true, channels = channels)
        awaitPlaying("/canal")

        key(KeyEvent.KEYCODE_1)
        key(KeyEvent.KEYCODE_NUMPAD_2)
        compose.onNodeWithText("Canal 12").assertExists()
        passNumberDelay()
        waitForPlayer(5_000) { played == listOf("c12") }

        // Fora da lista: diz até onde ela vai e não troca.
        key(KeyEvent.KEYCODE_9)
        key(KeyEvent.KEYCODE_9)
        compose.onNodeWithText("Esta lista vai até o 12").assertExists()
        passNumberDelay()
        waitForPlayer(5_000) { !shows("Esta lista vai até o 12") }
        compose.runOnIdle { assertEquals(listOf("c12"), played) }
    }

    @Test
    fun slowSourceSaysWhichOneIsOpening() {
        open(card(source("/caida", "HD"), source("/lenta", "HD")), tv = true)
        awaitText("Abrindo a fonte 2 de 2…")
        // Com os controles na tela, o texto fica abaixo do botão, não atrás dele.
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        waitForPlayer(5_000) { compose.onAllNodesWithContentDescription("Pausar").fetchSemanticsNodes().isNotEmpty() }
        val pause = compose.onNodeWithContentDescription("Pausar").fetchSemanticsNode().boundsInRoot
        val label = compose.onNodeWithText("Abrindo a fonte 2 de 2…").fetchSemanticsNode().boundsInRoot
        assertTrue("texto em $label sob o botão em $pause", label.top >= pause.bottom)
        awaitPlaying("/lenta")
        waitForPlayer(5_000) { !shows("Abrindo a fonte 2 de 2…") }
    }

    @Test
    fun soundWithoutImageShowsTheStationInsteadOfABlackScreen() {
        onAir += "/radio"
        open(card(source("/radio", "SD"), name = "Rádio Fixture"), tv = true)
        waitForPlayer(15_000) { compose.onAllNodesWithTag("audio-only").fetchSemanticsNodes().isNotEmpty() }
    }

    private fun resolvedGroup(ace: Boolean = true): ChannelGroup {
        val api = RemoteHubClient(address("/catalog/")) { "teste" }
        val stream = AddonStream(kind = if (ace) "acestream" else "nzb", ace_id = "a", nzb_id = "b", notice = "P2P: IP visível")
        val prepared = stream.copy(preparation = AddonSource(api, stream, "movie", "lua"))
        onAir += "/catalog$resolvedPath"
        return listOf(prepared, AddonStream(playable = true, url = address("/reserva")))
            .toPlaybackGroup(VodTitle("addon:movie:lua", "Lua"), "Lua")!!
    }

    @Test fun aceCancelHasFocusAndMakesNoRequest() {
        open(resolvedGroup(), tv = true)
        compose.onNodeWithText("P2P: IP visível").assertIsDisplayed()
        compose.onNodeWithText("Cancelar").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals(1, closed) }
        assertEquals(0, server.requestCount)
    }

    @Test fun preparingCanBeCancelledFromTv() {
        slowResolve = true
        open(resolvedGroup(false), tv = true)
        awaitText("Preparando fonte…")
        waitForPlayer(5000) { events.isNotEmpty() }
        compose.onNodeWithText("Cancelar").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals(1, closed); shown = false }
        compose.waitForIdle()
        assertEquals(1, server.requestCount)
    }

    private fun startAce(): ChannelGroup {
        val group = resolvedGroup()
        open(group, tv = true)
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Abrir AceStream").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        waitForPlayer(15000) { compose.runOnUiThread { controller?.openUrl == group.primary.url } }
        assertEquals("/catalog/api/addons/resolve", events.remove().url.encodedPath)
        return group
    }

    private fun awaitStop() {
        waitForPlayer(5000) { events.isNotEmpty() }
        val request = events.remove()
        assertEquals("/catalog/api/addons/acestream/stop", request.url.encodedPath)
        assertEquals("""{"url":"$resolvedPath"}""", request.body!!.utf8())
    }

    @Test fun aceStopsWhenScreenLeaves() {
        startAce()
        compose.runOnIdle { shown = false }
        awaitStop()
    }

    @Test fun aceStopsWhenSelectingAnotherSource() {
        val group = startAce()
        onAir += "/reserva"
        compose.runOnIdle { url = group.variants.last().url }
        awaitStop()
        awaitPlaying("/reserva")
    }

    @Test fun aceStopsOnCloseAndRetryRequiresNewConsent() {
        startAce()
        compose.runOnIdle { controller!!.stopAndClear(); token++ }
        awaitStop()
        awaitText("Abrir AceStream?")
        assertTrue(events.isEmpty())
    }

    @Test fun retryUsesFreshMediaAndTitlePosition() {
        resolvedPath = "/api/addons/remote/primeiro.wav"
        val group = resolvedGroup(false)
        val progress = PlaybackProgress(compose.activity)
        progress.save(listOf(group.key), 25000, 120000)
        open(group)
        waitForPlayer(15000) { compose.runOnUiThread { controller?.openUrl == group.primary.url } }
        assertEquals("/catalog/api/addons/resolve", events.remove().url.encodedPath)
        compose.runOnIdle {
            controller!!.activePlayer.pause()
            assertTrue(controller!!.activePlayer.currentPosition >= 25000)
            resolvedPath = "/api/addons/remote/segundo.wav"
            onAir += "/catalog$resolvedPath"
            token++
        }
        waitForPlayer(15000) { compose.runOnUiThread {
            controller?.activePlayer?.currentMediaItem?.localConfiguration?.uri?.path == "/catalog$resolvedPath"
        } }
        assertEquals("/catalog/api/addons/resolve", events.remove().url.encodedPath)
        assertEquals(0L, progress.read(address("/catalog/api/addons/remote/primeiro.wav")))
    }

    @Test fun failedLinkRenewsOnceThenMovesToTheBackup() {
        val group = resolvedGroup(false)
        onAir.clear()
        onAir += "/reserva"
        open(group)
        awaitPlaying("/reserva")
        assertEquals(1, retries)
        assertEquals(listOf(group.variants.last().url), picks)
        assertEquals(2, events.size)
    }
}
