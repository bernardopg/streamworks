package com.streamworks.android

import androidx.compose.runtime.*
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.player.PlayerState
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.ui.RemoteHubScreen
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.catalog.ChannelGroup
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

class NativePlaybackTest {
    // A superfície do Media3 precisa compor e remover listeners na main.
    @Suppress("DEPRECATION")
    @get:Rule val compose = createComposeRule()
    @Test
    fun nativeApiReadsPublishedServerWithoutTriggeringOperations() = kotlinx.coroutines.runBlocking {
        val base = InstrumentationRegistry.getArguments().getString("serverUrl").orEmpty()
        assumeTrue("Execute com serverUrl para a integração de leitura", base.isNotBlank())
        val client = com.streamworks.android.data.RemoteHubClient(base)
        val movies = client.titles("movies", "", 0)
        assertTrue(movies.available && movies.total > 0 && movies.items.isNotEmpty())
        assertTrue("filmes sem URL de reprodução", movies.items.any { it.url.isNotBlank() })
        val series = client.titles("series", "", 0)
        assertTrue(series.available && series.items.isNotEmpty())
        val episodes = client.episodes(series.items.first().id)
        assertTrue(episodes.available && episodes.items.isNotEmpty())
        assertTrue("episódios sem URL de reprodução", episodes.items.any { it.url.isNotBlank() })
    }

    @Test
    fun nativeCinemaPlaysProtectedVideoAndServiceRetainsPlayback() {
        val base = InstrumentationRegistry.getArguments().getString("fixtureUrl").orEmpty()
        assumeTrue("Execute com fixtureUrl para o smoke de rede/reprodução", base.isNotBlank())
        var state = PlayerState.BUFFERING
        var captured: PlaybackController? = null
        var failure: String? = null
        var show by mutableStateOf(true)
        compose.setContent {
            StreamworksTheme {
                if (show) {
                    val playback = rememberPlaybackController()
                    var selected by remember { mutableStateOf<ChannelGroup?>(null) }
                    if (selected == null) RemoteHubScreen(base, "cinema", {}, { selected = it })
                    else {
                        val group = selected!!
                        val controller = playback.require()
                        captured = controller
                        StreamPlayer(controller, group.primary.url, group.display_name, "Fixture", { state = it }, { failure = it },
                            headers = group.primary.headers, resumePlayback = true)
                    }
                }
            }
        }
        try {
            compose.waitUntil(20000) { compose.onAllNodesWithText("Filme Fixture").fetchSemanticsNodes().isNotEmpty() }
            compose.onNodeWithText("Filme Fixture").performClick()
            compose.onNodeWithText("Assistir").performClick()
            compose.waitUntil(20000) { state == PlayerState.PLAYING || failure != null }
            compose.runOnIdle {
                assertTrue("falha de playback: $failure", failure == null)
                assertTrue(captured?.localPlayer?.isPlaying == true)
            }
            compose.waitUntil(10000) {
                var rendered = false
                compose.runOnIdle { rendered = captured?.localPlayer?.videoSize?.width == 320 }
                rendered
            }
            compose.runOnIdle { show = false }
            compose.waitForIdle()
            compose.runOnIdle { assertTrue("serviço não conservou reprodução", captured?.localPlayer?.isPlaying == true) }
        } finally {
            compose.runOnIdle { captured?.stopAndClear() }
        }
    }
}
