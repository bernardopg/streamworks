package com.streamworks.android

import android.os.Looper
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isFocused
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.SimpleBasePlayer
import androidx.media3.common.TrackGroup
import androidx.media3.common.TrackSelectionParameters
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.ui.ChannelListPanel
import com.streamworks.android.ui.FormFactor
import com.streamworks.android.ui.LocalFormFactor
import com.streamworks.android.ui.PlayerControls
import com.streamworks.android.ui.PlayerSettingsSheet
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.TvFocusIndication
import com.streamworks.android.ui.UpNext
import com.streamworks.android.ui.UpNextPrompt
import com.streamworks.android.ui.isAudioOnly
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** UX-08: lista de canais e próximo episódio só com as teclas do controle. */
@androidx.annotation.OptIn(UnstableApi::class)
@RunWith(AndroidJUnit4::class)
class PlayerPanelsTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    /** Player parado num ponto escolhido: o teste não depende de rede nem de codec. */
    private class FixedPlayer(private val live: Boolean, private val captions: Int = 0) : SimpleBasePlayer(Looper.getMainLooper()) {
        var positionMs = 0L
        var ended = false
        var loading = false
        private var wanted = true
        private var parameters = TrackSelectionParameters.DEFAULT
        private val texts = (1..captions).map { TrackGroup("t$it", Format.Builder().setSampleMimeType("text/vtt").setLanguage("l$it").setLabel("Língua $it").build()) }

        /** Como no ExoPlayer: a faixa escolhida é a do override, se legendas não estão desligadas. */
        private fun tracks() = Tracks(
            texts.map { group ->
                val on = C.TRACK_TYPE_TEXT !in parameters.disabledTrackTypes && group in parameters.overrides
                Tracks.Group(group, false, intArrayOf(C.FORMAT_HANDLED), booleanArrayOf(on))
            },
        )
        val selected: String? get() = tracks().groups.firstOrNull { it.isSelected }?.getTrackFormat(0)?.label
        override fun getState(): State = State.Builder()
            .setAvailableCommands(Player.Commands.Builder().addAllCommands().build())
            .setPlayWhenReady(wanted, Player.PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST)
            .setPlaybackState(if (ended) Player.STATE_ENDED else if (loading) Player.STATE_BUFFERING else Player.STATE_READY)
            .setTrackSelectionParameters(parameters)
            .setPlaylist(
                listOf(
                    MediaItemData.Builder("item").setMediaItem(MediaItem.EMPTY).setTracks(tracks())
                        .setLiveConfiguration(if (live) MediaItem.LiveConfiguration.UNSET else null)
                        .setDurationUs(if (live) androidx.media3.common.C.TIME_UNSET else 1_800_000_000L).build(),
                ),
            )
            .setContentPositionMs(positionMs)
            .build()
        override fun handleSetPlayWhenReady(playWhenReady: Boolean): ListenableFuture<*> {
            wanted = playWhenReady
            return Futures.immediateVoidFuture()
        }
        override fun handleSetTrackSelectionParameters(trackSelectionParameters: TrackSelectionParameters): ListenableFuture<*> {
            parameters = trackSelectionParameters
            return Futures.immediateVoidFuture()
        }
        fun moveTo(position: Long, atEnd: Boolean = false) { positionMs = position; ended = atEnd; invalidateState() }
    }

    private fun key(code: Int, times: Int = 1) = repeat(times) {
        pressKey(code)
        compose.waitForIdle()
    }

    private val channels = (1..40).map { number ->
        val variant = ChannelVariant(id = "c$number", title = "Canal $number", url = "https://fixture.invalid/$number.m3u8", source = "fonte", quality = "HD")
        ChannelGroup(key = "c$number", display_name = "Canal $number", brand = "", group = "Esportes", primary = variant, variants = listOf(variant))
    }

    private fun awaitFocusOn(text: String) = compose.waitUntil(5_000) {
        compose.onAllNodes(isFocused().and(hasText(text).or(hasAnyDescendant(hasText(text))))).fetchSemanticsNodes().isNotEmpty()
    }

    @Test
    fun leftOpensTheListOnTheCurrentChannelAndOkSwitches() {
        var current by mutableIntStateOf(20)
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV, LocalIndication provides TvFocusIndication) {
                    val player = remember { FixedPlayer(live = true) }
                    val video = remember { FocusRequester() }
                    var open by remember { mutableStateOf(false) }
                    Box(Modifier.fillMaxSize()) {
                        PlayerControls(
                            player, "Canal", "Esportes", landscape = true, casting = false, onClose = {}, onPip = null,
                            onRotate = {}, onSettings = {}, castButton = {}, onZap = {}, onChannels = { open = true }, rootFocus = video,
                        )
                        ChannelListPanel(
                            open, channels, current,
                            onPick = { current = channels.indexOf(it); open = false; video.requestFocus() },
                            onDismiss = { open = false; video.requestFocus() },
                        )
                    }
                }
            }
        }
        compose.waitForIdle()
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        awaitFocusOn("Canal 21")
        // As setas laterais não saem da lista para os controles de trás.
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        awaitFocusOn("Canal 21")
        key(KeyEvent.KEYCODE_DPAD_DOWN, times = 2)
        awaitFocusOn("Canal 23")
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.waitUntil(5_000) { compose.onAllNodesWithTag("channel-list").fetchSemanticsNodes().isEmpty() }
        compose.runOnIdle { assertEquals(22, current) }
        // O foco voltou ao vídeo: a mesma tecla abre a lista de novo, já no canal novo.
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        awaitFocusOn("Canal 23")
        key(KeyEvent.KEYCODE_BACK)
        compose.waitUntil(5_000) { compose.onAllNodesWithTag("channel-list").fetchSemanticsNodes().isEmpty() }
        compose.runOnIdle { assertEquals(22, current) }
    }

    /** O placar da transmissão ocupa o topo; o título em cima dele ficava ilegível. */
    @Test
    fun onTvTheTitleStaysBelowThePlayButton() {
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV, LocalIndication provides TvFocusIndication) {
                    val player = remember { FixedPlayer(live = true) }
                    PlayerControls(
                        player, "Canal do jogo", "Esportes", landscape = true, casting = false, onClose = {}, onPip = null,
                        onRotate = {}, onSettings = {}, castButton = {},
                    )
                }
            }
        }
        compose.waitForIdle()
        val play = compose.onNodeWithContentDescription("Pausar").getBoundsInRoot()
        val title = compose.onNodeWithText("Canal do jogo").getBoundsInRoot()
        val live = compose.onNodeWithText("AO VIVO").getBoundsInRoot()
        assertTrue("título em ${title.top}, botão até ${play.bottom}", title.top > play.bottom)
        assertTrue("título até ${title.bottom}, AO VIVO em ${live.top}", title.bottom <= live.top)
    }

    @Test
    fun nextEpisodeCountsDownCanBeRefusedAndPlaysAtTheEnd() {
        val player = arrayOfNulls<FixedPlayer>(1)
        var played = 0
        var after by mutableStateOf("e1")
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV, LocalIndication provides TvFocusIndication) {
                    val fixed = remember { FixedPlayer(live = false).also { player[0] = it } }
                    val video = remember { FocusRequester() }
                    Box(Modifier.fillMaxSize()) {
                        PlayerControls(
                            fixed, "Série", "", landscape = true, casting = false, onClose = {}, onPip = null,
                            onRotate = {}, onSettings = {}, castButton = {}, rootFocus = video,
                        )
                        UpNextPrompt(fixed, UpNext(after, "Temporada 1 · Episódio 2") { played++ }, video, Modifier.align(Alignment.BottomEnd))
                    }
                }
            }
        }
        compose.waitForIdle()
        // Sai do modo de toque do emulador (na TV ele não existe) e abre os controles.
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithText("Temporada 1 · Episódio 2").assertDoesNotExist()
        compose.runOnUiThread { player[0]!!.moveTo(1_785_000) }
        compose.waitUntil(5_000) { compose.onAllNodesWithTag("up-next").fetchSemanticsNodes().isNotEmpty() }
        awaitFocusOn("Assistir agora")
        // Os controles se escondem sozinhos por baixo do cartão e não levam o foco dele.
        compose.waitUntil(8_000) { compose.onAllNodesWithContentDescription("Fechar player").fetchSemanticsNodes().isEmpty() }
        awaitFocusOn("Assistir agora")
        // Voltar recusa o próximo sem fechar o player, e o fim do vídeo não o abre.
        key(KeyEvent.KEYCODE_BACK)
        compose.onNodeWithText("Assistir agora").assertDoesNotExist()
        compose.runOnUiThread { player[0]!!.moveTo(1_800_000, atEnd = true) }
        Thread.sleep(1_000)
        compose.runOnIdle { assertEquals(0, played) }
        // O foco voltou ao vídeo: OK mostra os controles.
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithContentDescription("Fechar player").assertExists()

        // Outro episódio, visto até o fim: troca sozinho, uma vez só.
        compose.runOnUiThread { player[0]!!.moveTo(1_790_000); after = "e2" }
        awaitFocusOn("Assistir agora")
        compose.runOnUiThread { player[0]!!.moveTo(1_800_000, atEnd = true) }
        compose.waitForApp(12_000) { played == 1 }
        // O episódio seguinte entra e o controle continua com o vídeo.
        compose.runOnUiThread { player[0]!!.moveTo(0); after = "e3" }
        compose.waitUntil(5_000) { compose.onAllNodesWithTag("up-next").fetchSemanticsNodes().isEmpty() }
        compose.waitUntil(8_000) { compose.onAllNodesWithContentDescription("Fechar player").fetchSemanticsNodes().isEmpty() }
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithContentDescription("Fechar player").assertExists()
        compose.runOnIdle { assertEquals(1, played) }
    }

    @Composable
    private fun Tv(content: @Composable () -> Unit) = StreamworksTheme {
        CompositionLocalProvider(LocalFormFactor provides FormFactor.TV, LocalIndication provides TvFocusIndication) { content() }
    }

    /** O pausar saía da tela ao carregar, e o foco pulava para "Voltar 10 segundos". */
    @Test
    fun loadingKeepsThePauseButtonFocusedAndUsable() {
        val player = FixedPlayer(live = false).apply { loading = true }
        compose.setContent {
            Tv {
                PlayerControls(
                    player, "Filme", "", landscape = true, casting = false, onClose = {}, onPip = null,
                    onRotate = {}, onSettings = {}, castButton = {},
                )
            }
        }
        compose.waitForIdle()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        val focused = { label: String ->
            compose.waitUntil(5_000) { compose.onAllNodes(isFocused().and(hasContentDescription(label).or(hasAnyDescendant(hasContentDescription(label))))).fetchSemanticsNodes().isNotEmpty() }
        }
        focused("Pausar")
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        focused("Reproduzir")
        compose.runOnIdle { assertEquals(false, player.playWhenReady) }
    }

    @Test
    fun captionButtonCyclesFewLanguagesButOnlyTogglesMany() {
        val few = FixedPlayer(live = false, captions = 2)
        val many = FixedPlayer(live = false, captions = 24)
        var player by mutableStateOf(few)
        compose.setContent {
            Tv {
                PlayerControls(
                    player, "Filme", "", landscape = true, casting = false, onClose = {}, onPip = null,
                    onRotate = {}, onSettings = {}, castButton = {},
                )
            }
        }
        fun press() {
            compose.onNode(hasContentDescription("Ativar legendas").or(hasContentDescription("Desativar legendas"))).performClick()
            compose.waitForIdle()
        }
        press()
        compose.runOnIdle { assertEquals("Língua 1", few.selected) }
        press()
        compose.runOnIdle { assertEquals("Língua 2", few.selected) }
        press()
        compose.runOnIdle { assertEquals(null, few.selected) }

        compose.runOnIdle { player = many }
        press()
        compose.runOnIdle { assertTrue(many.selected != null) }
        compose.onNodeWithText("Outras 23 em Configurações", substring = true).assertExists()
        press()
        compose.runOnIdle { assertEquals(null, many.selected) }
    }

    /** A folha abria pela metade e as linhas de baixo recebiam o foco fora da tela. */
    @Test
    fun settingsSheetReachesTheLastLanguageAndTheReportRowOnScreen() {
        val player = FixedPlayer(live = false, captions = 24)
        var dismissed = 0
        compose.setContent {
            Tv { PlayerSettingsSheet(player, channels.first(), channels.first().primary.url, {}, {}, { dismissed++ }) }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN, times = 40)
        awaitFocusOn("Reportar fonte ruim e trocar")
        compose.onNodeWithText("Reportar fonte ruim e trocar").assertIsDisplayed()
        // Acima dela ficam os três tamanhos de legenda.
        key(KeyEvent.KEYCODE_DPAD_UP, times = 4)
        awaitFocusOn("Língua 24")
        compose.onNodeWithText("Língua 24").assertIsDisplayed()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("Língua 24", player.selected); assertEquals(1, dismissed) }
    }

    @Test
    fun onlySoundWithoutImageCountsAsAudio() {
        fun tracks(vararg mimes: String) = Tracks(
            mimes.map { Tracks.Group(TrackGroup(Format.Builder().setSampleMimeType(it).build()), false, intArrayOf(C.FORMAT_HANDLED), booleanArrayOf(true)) },
        )
        assertTrue(isAudioOnly(tracks("audio/mp4a-latm")))
        assertTrue(!isAudioOnly(tracks("audio/mp4a-latm", "video/avc")))
        assertTrue(!isAudioOnly(Tracks.EMPTY))
    }
}
