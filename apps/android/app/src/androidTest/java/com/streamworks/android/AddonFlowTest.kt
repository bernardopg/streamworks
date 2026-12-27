package com.streamworks.android

import android.view.KeyEvent.*
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.addons.*
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.data.AddonItem
import com.streamworks.android.data.toVodTitle
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.player.StreamPlayer
import com.streamworks.android.player.rememberPlaybackController
import com.streamworks.android.ui.*
import java.util.concurrent.ConcurrentLinkedQueue
import kotlinx.coroutines.*
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import okio.Buffer
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

/** ADD-14: a TV usa o teclado da tela e o controle até para digitar o endereço. */
class AddonFlowTest {
    // Media3 instala e remove os listeners na main, inclusive ao desmontar a tela.
    @Suppress("DEPRECATION")
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val tv by lazy { isTelevision(compose.activity) }

    private fun key(code: Int) {
        instrumentation.sendKeyDownUpSync(code)
        compose.waitForIdle()
    }

    private fun exists(matcher: SemanticsMatcher) = compose.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty()

    private fun downTo(target: SemanticsMatcher) {
        repeat(6) {
            if (exists(target and isFocused())) return
            key(KEYCODE_DPAD_DOWN)
        }
        compose.onNode(target).assertIsFocused()
    }

    private fun activate(text: String) {
        compose.waitUntil(10_000) { exists(hasText(text)) }
        if (tv) {
            downTo(hasText(text))
            key(KEYCODE_DPAD_CENTER)
        } else compose.onNodeWithText(text).performScrollTo().performClick()
    }

    // As linhas têm larguras diferentes e a página de símbolos tem uma linha a menos.
    private fun typeKey(label: String) {
        val target = compose.onNodeWithContentDescription(label)
        repeat(16) {
            if (exists(hasContentDescription(label) and isFocused())) {
                key(KEYCODE_DPAD_CENTER)
                return
            }
            val here = compose.onNode(isFocused() and hasAnyAncestor(hasTestTag("tv-keyboard")))
                .fetchSemanticsNode().boundsInRoot.center
            val there = target.fetchSemanticsNode().boundsInRoot.center
            key(when {
                here.y < there.y -> KEYCODE_DPAD_DOWN
                here.y > there.y -> KEYCODE_DPAD_UP
                here.x < there.x -> KEYCODE_DPAD_RIGHT
                else -> KEYCODE_DPAD_LEFT
            })
        }
        fail("Não chegou à tecla $label")
    }

    private fun install(url: String) {
        val field = hasText("URL do addon", substring = true)
        compose.waitUntil(10_000) { exists(field) }
        if (tv) {
            if (exists(hasText("Instalar") and isFocused())) key(KEYCODE_DPAD_UP)
            downTo(field)
            key(KEYCODE_DPAD_CENTER)
            compose.waitUntil(5_000) { exists(hasContentDescription("1") and isFocused()) }
            for (char in url) {
                if (!exists(hasContentDescription(char.toString()))) typeKey(if (char.isLetter()) "Letras" else "Símbolos")
                typeKey(char.toString())
            }
            key(KEYCODE_BACK)
            compose.waitUntil(5_000) { exists(hasText(url, substring = true) and isFocused()) }
        } else compose.onNode(field).performTextInput(url)
        activate("Instalar")
    }

    @Test fun posterAnnouncesOnlyKnownSourcesAndStillOpensDetails() {
        val items = listOf(
            "Sem sinal" to "none", "Horizonte" to "own", "Travessia" to "addon",
            "Futuro" to "future", "Clássico" to null,
        ).map { (name, source) ->
            AddonItem(name, "movie", name, source = source).toVodTitle()
        }
        val vm = RemoteHubViewModel(compose.activity.application)
        val factor = resolveFormFactor(compose.activity)
        compose.setContent {
            CompositionLocalProvider(LocalFormFactor provides factor) {
                StreamworksTheme {
                    Box(Modifier.fillMaxSize().appBackground()) {
                        CinemaScreen(RemoteHubState(kind = "addons", hasAddons = true, items = items, total = items.size), vm, {}, {})
                    }
                }
            }
        }
        // Em tela pequena a grade só compõe os cartões visíveis.
        val card = items.map { hasText(it.title) }.reduce(SemanticsMatcher::or)
        fun poster(title: String): SemanticsNodeInteraction {
            if (!exists(hasText(title))) {
                compose.onNode(hasScrollToNodeAction() and hasAnyDescendant(card)).performScrollToNode(hasText(title))
            }
            return compose.onNodeWithText(title)
        }
        poster("Sem sinal").assert(hasStateDescription("Sem fonte"))
        poster("Horizonte").assert(hasStateDescription("No catálogo"))
        items.drop(2).forEach {
            poster(it.title).assert(SemanticsMatcher.keyNotDefined(SemanticsProperties.StateDescription))
        }
        poster("Sem sinal")
        if (tv) {
            // A aba Addons pode ficar sobre outra coluna. Desça pela primeira.
            compose.waitUntil(5_000) { exists(hasText("Addons") and isFocused()) }
            repeat(3) { key(KEYCODE_DPAD_LEFT) }
            compose.onNodeWithText("Filmes").assertIsFocused()
        }
        activate("Sem sinal")
        compose.onNodeWithText("Assistir").assertExists()
    }

    @Test fun installBrowseAndPlayDespiteBrokenCatalog() {
        val requests = ConcurrentLinkedQueue<String>()
        // testsrc do ffmpeg, 160x90, 15 fps, 5 s, H.264 baseline, faststart.
        // A instalação não depende de suporte a DRM (ADD-18 tem teste próprio).
        val video = instrumentation.context.assets.open("addon.mp4").use { it.readBytes() }
        val server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.url.encodedPath
                requests.add(path)
                val body = when (path) {
                    "/manifest.json", "/b/manifest.json" -> {
                        val id = if (path.startsWith("/b/")) "ruim" else "bom"
                        """{"id":"org.invalid.$id","name":"Cinema $id","version":"1.0.0","description":"Teste",
                            "types":["movie"],"resources":["catalog","stream"],"catalogs":[{"type":"movie","id":"filmes","name":"Filmes"}]}"""
                    }
                    "/x/manifest.json", "/b/catalog/movie/filmes.json" -> "<html>lixo</html>"
                    "/catalog/movie/filmes.json" -> """{"metas":[{"id":"sx1","type":"movie","name":"O Farol","description":"Vídeo de teste"}]}"""
                    "/stream/movie/sx1.json" -> """{"streams":[{"url":"${server.url("/addon.mp4")}"}]}"""
                    "/addon.mp4" -> return MockResponse.Builder().addHeader("Content-Type", "video/mp4")
                        .body(Buffer().write(video)).build()
                    else -> return MockResponse.Builder().code(404).build()
                }
                return MockResponse.Builder().body(body).build()
            }
        }
        server.start()
        val app = compose.activity.application
        val factor = resolveFormFactor(app)
        val prefs = app.getSharedPreferences("addon-flow-test", 0)
        prefs.edit().clear().commit()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        // A liberação do loopback e o registro ficam isolados das preferências do app.
        val backend = LocalAddonBackend(
            LocalAddonRegistry(prefs), LocalListStore(app.cacheDir),
            AddonNet({ true }), { true }, app.cacheDir, scope,
        )
        val vm = RemoteHubViewModel(app) { backend }
        var cinema by mutableStateOf(false)
        var playing by mutableStateOf<ChannelGroup?>(null)
        var controller: PlaybackController? = null
        var failure: String? = null
        try {
            runBlocking { backend.addonInstall(server.url("/b").toString()) }
            compose.setContent {
                CompositionLocalProvider(LocalFormFactor provides factor) {
                    StreamworksTheme {
                        val state by vm.state.collectAsState()
                        LaunchedEffect(cinema) { vm.connect("", if (cinema) "cinema" else "addons") }
                        val group = playing
                        if (group != null) {
                            val player = rememberPlaybackController().require()
                            controller = player
                            StreamPlayer(player, group.primary.url, group.display_name, "Teste", {}, { failure = it })
                        } else FocusTrap(Modifier.fillMaxSize().appBackground()) {
                            if (cinema) CinemaScreen(state, vm, {}, { playing = it })
                            else AddonsScreen(state, vm, { cinema = true })
                        }
                    }
                }
            }
            val base = server.url("/").toString().trimEnd('/')
            install("$base/x")
            compose.waitUntil(10_000) { exists(hasText("resposta do addon não é", substring = true)) }
            assertEquals(listOf("org.invalid.ruim"), vm.state.value.addons.map { it.id })
            install(base)
            compose.waitUntil(10_000) { exists(hasText("Addon instalado.")) }
            assertTrue(vm.state.value.addons.any { it.id == "org.invalid.bom" })
            if (tv) {
                repeat(6) {
                    if (!exists(hasContentDescription("Voltar") and isFocused())) key(KEYCODE_DPAD_UP)
                }
                compose.onNodeWithContentDescription("Voltar").assertIsFocused()
                key(KEYCODE_DPAD_CENTER)
            } else compose.onNodeWithContentDescription("Voltar").performClick()
            activate("O Farol")
            assertTrue(requests.contains("/b/catalog/movie/filmes.json"))
            compose.onNodeWithText("Vídeo de teste").assertExists()
            activate("Assistir")
            compose.waitUntil(30_000) {
                compose.runOnUiThread {
                    failure != null || controller?.localPlayer?.let {
                        it.isPlaying && it.videoSize.width == 160 && it.currentPosition > 500
                    } == true
                }
            }
            assertNull("Erro do player", failure)
            assertTrue(requests.contains("/stream/movie/sx1.json"))
            assertTrue(requests.contains("/addon.mp4"))
        } finally {
            compose.runOnUiThread { controller?.stopAndClear(); vm.disconnect() }
            scope.cancel()
            server.close()
            prefs.edit().clear().commit()
        }
    }
}
