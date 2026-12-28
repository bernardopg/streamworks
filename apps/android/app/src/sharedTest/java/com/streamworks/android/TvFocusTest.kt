package com.streamworks.android

import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.text.input.KeyboardType
import com.streamworks.android.ui.AddonField
import com.streamworks.android.ui.ControlRoomPanel
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.BringIntoViewSpec
import androidx.compose.foundation.gestures.LocalBringIntoViewSpec
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.DeviceConfigurationOverride
import androidx.compose.ui.test.ForcedSize
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.foundation.focusGroup
import com.streamworks.android.ui.CatalogList
import com.streamworks.android.ui.CategoryRail
import com.streamworks.android.ui.TvFocusMargin
import androidx.compose.ui.test.getBoundsInRoot
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.GuideProgramme
import com.streamworks.android.data.UserPrefs
import com.streamworks.android.ui.CatalogScreen
import com.streamworks.android.ui.CatalogViewModel
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.CatalogSnapshot
import androidx.compose.ui.test.click
import androidx.compose.ui.test.assertIsNotFocused
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isFocused
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.VodTitle
import com.streamworks.android.ui.CinemaScreen
import com.streamworks.android.ui.tvBackToHandlers
import com.streamworks.android.ui.RemoteHubState
import com.streamworks.android.ui.RemoteHubViewModel
import com.streamworks.android.ui.ChannelDetailsPage
import com.streamworks.android.ui.FocusTrap
import com.streamworks.android.ui.FormFactor
import com.streamworks.android.ui.HeroCarousel
import com.streamworks.android.ui.LocalFormFactor
import com.streamworks.android.ui.OverlayFocusHost
import com.streamworks.android.ui.PosterCard
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.TvFocusIndication
import com.streamworks.android.ui.focusHalo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Uso real com controle remoto: as teclas entram pela janela da Activity
 * (`Instrumentation.sendKeyDownUpSync`), como as do D-pad, e não por um atalho
 * do Compose. Roda em qualquer emulador ou aparelho; o modo TV é forçado pelos
 * mesmos CompositionLocals que o app usa na TV.
 */
@RunWith(AndroidJUnit4::class)
class TvFocusTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun awaitDpad() {
        val decor = compose.runOnUiThread { compose.activity.window.decorView }
        compose.waitUntil(timeoutMillis = 5_000) { decor.hasWindowFocus() }
        InstrumentationRegistry.getInstrumentation().setInTouchMode(false)
        // API 24: setInTouchMode altera o WindowManager, mas a ViewRoot da
        // janela já aberta ainda pode continuar em modo de toque.
        compose.runOnUiThread { if (decor.isInTouchMode) decor.requestFocusFromTouch() }
        compose.waitUntil(timeoutMillis = 5_000) { decor.hasWindowFocus() && !decor.isInTouchMode }
    }

    private fun key(code: Int, times: Int = 1) {
        // O diálogo do teclado tem janela própria. Aguarde a janela do alvo,
        // não a Activity que está atrás dela.
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        repeat(times) {
            instrumentation.setInTouchMode(false)
            compose.waitUntil(timeoutMillis = 5_000) {
                compose.onAllNodes(isRoot()).fetchSemanticsNodes().any { node ->
                    val view = node.root as? android.view.View
                    if (view != null && view.hasWindowFocus() && view.isInTouchMode) {
                        compose.runOnUiThread { view.requestFocusFromTouch() }
                    }
                    view != null && view.hasWindowFocus() && !view.isInTouchMode
                }
            }
            pressKey(code)
            compose.waitForIdle()
        }
    }

    private fun enterFromTop() {
        // No API 24, ao sair do toque a janela pode já focar o primeiro botão.
        awaitDpad()
        if (compose.onAllNodes(isFocused()).fetchSemanticsNodes().isEmpty()) key(KeyEvent.KEYCODE_DPAD_DOWN)
    }

    private fun variant(id: String, source: String) =
        ChannelVariant(id = id, title = "Canal $id", url = "https://fixture.invalid/$id.m3u8", source = source, quality = "HD")

    private fun group(key: String, name: String, vararg sources: String): ChannelGroup {
        val variants = sources.mapIndexed { i, s -> variant("$key-$i", s) }
        return ChannelGroup(
            key = key,
            display_name = name,
            brand = name,
            group = "Esportes",
            variant_count = variants.size,
            primary = variants.first(),
            variants = variants,
        )
    }

    @Composable
    private fun Tv(content: @Composable () -> Unit) {
        StreamworksTheme {
            CompositionLocalProvider(
                LocalFormFactor provides FormFactor.TV,
                LocalIndication provides TvFocusIndication,
            ) { content() }
        }
    }

    @Composable
    private fun FocusButton(label: String, onClick: () -> Unit = {}) {
        Text(label, Modifier.padding(8.dp).focusHalo(8).clickable(onClick = onClick).padding(8.dp))
    }

    private fun oneChannel(): CatalogSnapshot {
        val items = listOf(group("um", "Canal 1", "fixture"))
        return CatalogSnapshot(
            1, 1, 1, listOf(Category("destaque", "Destaque", 1)),
            mapOf("destaque" to items), emptyMap(),
        )
    }

    /** Categorias suficientes para a tela "Ao vivo" passar de uma altura de TV. */
    private fun manyCategories(): CatalogSnapshot {
        val names = listOf("Destaque", "Notícias", "Esportes", "Filmes", "Infantil", "Música", "Rádio", "Regionais")
        val slugs = listOf("destaque", "noticias", "esportes", "filmes", "infantil", "musica", "radio", "regionais")
        val sports = listOf("SporTV", "Premiere", "ESPN", "NBA TV", "Combate", "Band Sports")
        val groups = slugs.associateWith { slug ->
            if (slug == "esportes") sports.map { group("esp-$it", it, "fixture") }
            else List(4) { group("$slug-$it", "Canal $slug $it", "fixture") }
        }
        return CatalogSnapshot(
            1, 1, groups.values.sumOf { it.size },
            slugs.zip(names) { slug, name -> Category(slug, name, groups.getValue(slug).size) },
            groups, emptyMap(),
        )
    }

    private fun catalog(startInTouchMode: Boolean = false, snap: CatalogSnapshot = oneChannel()): CatalogViewModel {
        if (startInTouchMode) {
            val decor = compose.runOnUiThread { compose.activity.window.decorView }
            compose.waitUntil(5_000) { decor.hasWindowFocus() }
            InstrumentationRegistry.getInstrumentation().setInTouchMode(true)
        } else awaitDpad()
        // Outro teste do mesmo processo pode ter gravado um recente, e o Início
        // deixaria de estar vazio.
        UserPrefs(compose.activity).adoptRemote(emptyList(), emptyList(), 0)
        val vm = compose.runOnUiThread {
            CatalogViewModel(compose.activity.application, snap)
        }
        // A TV não tem barras de sistema; as do celular cortariam a trilha.
        compose.runOnUiThread {
            val window = compose.activity.window
            WindowCompat.getInsetsController(window, window.decorView).hide(WindowInsetsCompat.Type.systemBars())
        }
        compose.setContent {
            // A suíte também roda na AVD de celular (320 dp de largura), onde a
            // tela inteira da TV não cabe. O tamanho forçado reduz a densidade.
            DeviceConfigurationOverride(DeviceConfigurationOverride.ForcedSize(DpSize(960.dp, 540.dp))) {
                Tv {
                    Box(Modifier.tvBackToHandlers()) {
                        OverlayFocusHost(false) { CatalogScreen(vm, snap, "", false, null) }
                    }
                }
            }
        }
        compose.waitUntil(5_000) {
            compose.onAllNodes(hasText("Ao vivo") and isFocused()).fetchSemanticsNodes().size == 1
        }
        return vm
    }

    @Test fun guideShowsCurrentProgrammeAndProgressWithMonogram() {
        val channel = group("one", "Canal Um", "fixture")
        compose.setContent {
            Tv {
                CategoryRail(
                    title = "Esportes no ar", groups = listOf(channel), isFavorite = { false },
                    onClick = {}, onToggleFavorite = {},
                    programmes = mapOf("one" to GuideEntry(now = GuideProgramme("Final", 10, 30))),
                    guideTime = 20,
                )
            }
        }
        compose.onNodeWithText("CU", useUnmergedTree = true).assertIsDisplayed()
        compose.onNodeWithText("Agora · Final", useUnmergedTree = true).assertIsDisplayed()
        compose.onNode(androidx.compose.ui.test.SemanticsMatcher.expectValue(
            androidx.compose.ui.semantics.SemanticsProperties.ProgressBarRangeInfo,
            androidx.compose.ui.semantics.ProgressBarRangeInfo(.5f, 0f..1f),
        ), useUnmergedTree = true).assertIsDisplayed()
    }

    @Test fun scrollingRailShowsTheWholeFocusedCardWithItsGuide() {
        awaitDpad()
        val row = FocusRequester()
        val groups = (1..12).map { group("c$it", "Canal $it", "fixture") }
        compose.setContent {
            Tv {
                Box(Modifier.width(620.dp).focusRequester(row).focusGroup()) {
                    CategoryRail(
                        title = "Ao vivo", groups = groups, isFavorite = { false },
                        onClick = {}, onToggleFavorite = {},
                        loadGuide = { window ->
                            window.associate { channel ->
                                channel.key to GuideEntry(GuideProgramme("Jornal"), GuideProgramme("Filme"))
                            }
                        },
                    )
                }
            }
        }
        compose.runOnIdle { row.requestFocus() }
        key(KeyEvent.KEYCODE_DPAD_RIGHT, 7)
        compose.waitUntil(5_000) {
            compose.onAllNodes(isFocused() and hasText("Agora · Jornal")).fetchSemanticsNodes().size == 1
        }
        val card = compose.onNode(isFocused()).assert(hasText("Canal 8")).assert(hasText("A seguir · Filme"))
        val node = card.fetchSemanticsNode()
        assertEquals(node.size.width.toFloat(), node.boundsInRoot.width, 1f)
        assertEquals(node.size.height.toFloat(), node.boundsInRoot.height, 1f)
    }

    /** Na caixa, o título da fileira focada sumia e o cartão encostava no trilho lateral. */
    @OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
    @Test fun focusedRailKeepsItsTitleAndTheGapOfTheFirstCard() {
        val rails = List(4) { rail -> List(8) { group("r$rail-c$it", "Canal $rail-$it", "fixture") } }
        compose.setContent {
            DeviceConfigurationOverride(DeviceConfigurationOverride.ForcedSize(DpSize(960.dp, 540.dp))) {
                Tv {
                    // Só quem declara leanback ganha a rolagem de TV do Compose; a caixa
                    // de referência não declara e fica com a de celular, repetida aqui.
                    CompositionLocalProvider(LocalBringIntoViewSpec provides object : BringIntoViewSpec {}) {
                        TvFocusMargin(before = 52.dp, after = 18.dp) {
                            CatalogList(true, Modifier.fillMaxSize(), rememberLazyListState()) {
                                items(rails.size) { rail ->
                                    CategoryRail("Fileira $rail", rails[rail], { false }, {}, {})
                                }
                            }
                        }
                    }
                }
            }
        }
        enterFromTop()
        fun assertGap(rail: Int) {
            compose.onNodeWithText("Fileira $rail").assertIsDisplayed()
            val card = compose.onNode(isFocused()).assert(hasText("Canal $rail-0")).getBoundsInRoot()
            assertTrue("cartão em ${card.left}", card.left >= 17.dp)
        }
        assertGap(0)
        for (rail in 1..3) { key(KeyEvent.KEYCODE_DPAD_DOWN); assertGap(rail) }
        key(KeyEvent.KEYCODE_DPAD_RIGHT, 5)
        key(KeyEvent.KEYCODE_DPAD_LEFT, 5)
        assertGap(3)
        for (rail in 2 downTo 0) { key(KeyEvent.KEYCODE_DPAD_UP); assertGap(rail) }
    }

    @Test fun emptyHomeOffersCinemaAndLiveWithDpad() {
        val vm = catalog()
        key(KeyEvent.KEYCODE_DPAD_RIGHT)
        compose.onNodeWithText("Cinema").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("cinema", vm.remoteDestination.value) }
    }

    @Test fun emptyHomeOpensOfflineLiveAndPlaysTheDisplayedChannel() {
        val vm = catalog(startInTouchMode = true)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithText("Todos").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Assistir").assertIsFocused()
        compose.onAllNodes(hasText("Canal 1"))[0].assertIsDisplayed()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("um", vm.nowPlaying.value?.group?.key) }
    }

    /** A caixa voltava de "Esportes" com a lista no fim e nenhum item com foco. */
    @Test fun backFromAScrolledCategoryFocusesItsChipAtTheTop() {
        val vm = catalog(snap = manyCategories())
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNode(hasText("Todos")).assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_RIGHT, 3)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("esportes", vm.selectedCategory.value) }
        key(KeyEvent.KEYCODE_DPAD_DOWN, 5)
        compose.onNode(isFocused() and hasText("Esportes")).assertDoesNotExist()
        key(KeyEvent.KEYCODE_BACK)
        compose.runOnIdle { assertEquals(null, vm.selectedCategory.value) }
        compose.onNode(isFocused()).assertIsDisplayed().assert(hasText("Esportes"))
        // A próxima tecla parte dali, e não do começo da tela.
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        compose.onNode(isFocused()).assert(hasText("Notícias"))
    }

    @Test fun backFromAScrolledLiveScreenFocusesTheTopOfTheHome() {
        val vm = catalog(snap = manyCategories())
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        key(KeyEvent.KEYCODE_DPAD_DOWN, 6)
        key(KeyEvent.KEYCODE_BACK)
        compose.runOnIdle { assertEquals(null, vm.homeFocus.value) }
        compose.onNode(isFocused()).assertIsDisplayed().assert(hasText("Ao vivo"))
    }

    @Test fun leftRightSearchAndBackRestoreTheActivator() {
        val vm = catalog()
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        compose.onNodeWithTag("rail-HOME").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_RIGHT)
        compose.onNodeWithText("Ao vivo").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        key(KeyEvent.KEYCODE_DPAD_DOWN, 5)
        compose.onNodeWithTag("rail-SEARCH").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithContentDescription("1").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.waitForApp(5_000) { vm.searchResults.value.groups.singleOrNull()?.key == "um" }
        key(KeyEvent.KEYCODE_DPAD_DOWN, 6)
        compose.onNodeWithText("Canal 1").assertIsDisplayed()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("um", vm.details.value?.key) }
        key(KeyEvent.KEYCODE_BACK)
        compose.onNodeWithTag("rail-SEARCH").assertIsFocused()
    }

    @Test fun connectionsEditServerAndMaskedTokenAndReturnToSettings() {
        catalog()
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        key(KeyEvent.KEYCODE_DPAD_DOWN, 6)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithContentDescription("Fechar configurações").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN, 2)
        compose.onNodeWithText("Endereço do servidor").assertIsFocused()
        for (expected in listOf("Endereço do servidor · 1", "Código de acesso · •")) {
            key(KeyEvent.KEYCODE_DPAD_CENTER)
            compose.onNodeWithContentDescription("1").assertIsFocused()
            key(KeyEvent.KEYCODE_DPAD_CENTER)
            key(KeyEvent.KEYCODE_BACK)
            compose.onNodeWithText(expected).assertIsFocused()
            key(KeyEvent.KEYCODE_DPAD_DOWN)
        }
        val http = compose.onNodeWithText("Permitir conexão sem proteção só em uma rede de confiança")
        http.assertIsFocused().assertIsOff()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        http.assertIsOn()
        key(KeyEvent.KEYCODE_BACK)
        compose.onNodeWithTag("rail-SETTINGS").assertIsFocused()
    }

    @Test fun leavingTheServerKeepsFocusWhenItsButtonDisappears() {
        var url by mutableStateOf("http://127.0.0.1:1")
        compose.setContent {
            Tv { Column { ControlRoomPanel(url, false, null, { _, _, _ -> }, { url = "" }, initiallyExpanded = true) } }
        }
        awaitDpad()
        val standalone = compose.onNodeWithText("Usar sem servidor")
        standalone.performSemanticsAction(SemanticsActions.RequestFocus)
        standalone.assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        standalone.assertDoesNotExist()
        compose.onNodeWithText("Conectar").assertIsFocused()
        // A linha do http cabe inteira dentro do halo de foco.
        key(KeyEvent.KEYCODE_DPAD_UP)
        compose.onNodeWithText("Permitir conexão sem proteção só em uma rede de confiança").assertIsFocused().assertHeightIsAtLeast(32.dp)
    }

    @Test fun addonFieldsLetDpadPassAndOpenTheAppKeyboard() {
        var name by mutableStateOf("")
        compose.setContent {
            Tv { Column {
                AddonField("Endereço", "") { }
                AddonField("Nome", name) { name = it }
                AddonField("Senha", "", KeyboardType.Password) { }
            } }
        }
        enterFromTop()
        compose.onNodeWithText("Endereço").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Nome").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Senha").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_UP)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithContentDescription("1").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        key(KeyEvent.KEYCODE_BACK)
        compose.onNodeWithText("Nome · 1").assertIsFocused()
    }

    /** Só leitura, os cartões não têm botão: sem foco próprio a lista parava no quinto addon. */
    @Test fun readOnlyAddonListScrollsToTheLastOne() {
        val addons = (1..18).map { com.streamworks.android.data.InstalledAddon(id = "a$it", name = "Addon $it", description = "Descrição $it", version = "1.0.0") }
        val vm = RemoteHubViewModel(compose.activity.application)
        compose.setContent { Tv { com.streamworks.android.ui.AddonsScreen(RemoteHubState(addons = addons), vm, {}) } }
        enterFromTop()
        key(KeyEvent.KEYCODE_DPAD_DOWN, times = 24)
        compose.onNodeWithText("Addon 18").assertIsDisplayed()
        compose.onNode(isFocused() and hasAnyDescendant(hasText("Addon 18"))).assertExists()
    }

    @Test fun trappedScreenRecoversFocusWhenTheFocusedItemDisappears() {
        var shown by mutableStateOf(true)
        compose.setContent {
            Tv { FocusTrap { Column {
                FocusButton("primeiro")
                if (shown) FocusButton("some") { shown = false }
                FocusButton("último")
            } } }
        }
        awaitDpad()
        compose.waitUntil(5_000) { compose.onAllNodes(isFocused()).fetchSemanticsNodes().isNotEmpty() }
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("some").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithText("some").assertDoesNotExist()
        compose.waitUntil(5_000) { compose.onAllNodes(isFocused()).fetchSemanticsNodes().isNotEmpty() }
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("último").assertIsFocused()
    }

    // ---- Herói --------------------------------------------------------------

    @Test
    fun dpadFromAboveLandsOnHeroPlayButtonNotOnAnInvisibleContainer() {
        var played = ""
        val items = listOf(group("um", "Canal Um", "a"), group("dois", "Canal Dois", "b"))
        compose.setContent {
            Tv {
                Column {
                    FocusButton("Topo")
                    HeroCarousel(items, isFavorite = { false }, onPlay = { played = it.key }, onToggleFavorite = {}, modifier = Modifier.width(360.dp))
                }
            }
        }
        enterFromTop()
        compose.onNodeWithText("Topo").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        // Regressão: antes o foco parava no contêiner do herói (clickable vazio),
        // sem destaque e sem ação no OK.
        compose.onNode(isFocused()).assert(hasText("Assistir"))
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("um", played) }
    }

    @Test
    fun heroCarouselStopsRotatingWhileFocusIsInside() {
        val items = listOf(group("um", "Canal Um", "a"), group("dois", "Canal Dois", "b"))
        var played = ""
        compose.setContent {
            Tv {
                Column {
                    FocusButton("Topo")
                    HeroCarousel(items, isFavorite = { false }, onPlay = { played = it.key }, onToggleFavorite = {}, modifier = Modifier.width(360.dp))
                }
            }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN, times = 2)
        compose.onNode(isFocused()).assert(hasText("Assistir"))
        compose.mainClock.autoAdvance = false
        compose.mainClock.advanceTimeBy(12_000)
        compose.mainClock.autoAdvance = true
        compose.waitForIdle()
        // Regressão: o carrossel trocava de canal sob o foco e o OK abria outro.
        compose.onNodeWithText("Canal Um").assertExists()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("um", played) }
    }

    @Test
    fun heroCarouselStillRotatesWithoutFocus() {
        val items = listOf(group("um", "Canal Um", "a"), group("dois", "Canal Dois", "b"))
        compose.setContent {
            Tv { HeroCarousel(items, isFavorite = { false }, onPlay = {}, onToggleFavorite = {}, modifier = Modifier.width(360.dp)) }
        }
        compose.onNodeWithText("Canal Um").assertExists()
        compose.mainClock.autoAdvance = false
        compose.mainClock.advanceTimeBy(6_000)
        compose.mainClock.advanceTimeBy(1_000)
        compose.mainClock.autoAdvance = true
        compose.waitForIdle()
        compose.onNodeWithText("Canal Dois").assertExists()
    }


    @Test
    fun holdingFingerOnHeroPausesRotationOnPhone() {
        // Celular: dedo parado sobre o herói segura o carrossel (pressTracking,
        // que substituiu o clickable vazio sem virar alvo de foco).
        val items = listOf(group("um", "Canal Um", "a"), group("dois", "Canal Dois", "b"))
        compose.setContent {
            StreamworksTheme {
                HeroCarousel(items, isFavorite = { false }, onPlay = {}, onToggleFavorite = {}, modifier = Modifier.width(360.dp))
            }
        }
        compose.onNodeWithText("Canal Um").assertExists()
        compose.onRoot().performTouchInput { down(androidx.compose.ui.geometry.Offset(centerX, 20f)) }
        compose.mainClock.autoAdvance = false
        compose.mainClock.advanceTimeBy(12_000)
        compose.mainClock.autoAdvance = true
        compose.waitForIdle()
        compose.onNodeWithText("Canal Um").assertExists()
        compose.onRoot().performTouchInput { up() }
        compose.mainClock.autoAdvance = false
        compose.mainClock.advanceTimeBy(7_000)
        compose.mainClock.autoAdvance = true
        compose.waitForIdle()
        compose.onNodeWithText("Canal Dois").assertExists()
    }

    // ---- Ficha do canal -----------------------------------------------------

    @Test
    fun detailSheetTakesFocusTrapsDpadAndBackRestoresFocusToCard() {
        val g = group("espn", "ESPN Fixture", "fonte-a", "fonte-b")
        var open by mutableStateOf(false)
        var closed = 0
        compose.setContent {
            Tv {
                Box(Modifier.fillMaxSize()) {
                    OverlayFocusHost(overlayOpen = open) {
                        Column {
                            FocusButton("Cartão A")
                            FocusButton("Cartão B") { open = true }
                        }
                    }
                    if (open) {
                        ChannelDetailsPage(
                            group = g,
                            isFavorite = false,
                            onPlay = {},
                            onPlayVariant = {},
                            onToggleFavorite = {},
                            onClose = { closed++; open = false },
                        )
                    }
                }
            }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN, times = 2)
        compose.onNodeWithText("Cartão B").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertTrue(open) }
        // Regressão ATV-04: o foco ficava no cartão de trás.
        compose.onNodeWithText("Assistir").assertIsFocused()

        // Nenhuma seta tira o foco da ficha.
        for (code in listOf(
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_LEFT,
            KeyEvent.KEYCODE_DPAD_RIGHT, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_DOWN,
            KeyEvent.KEYCODE_DPAD_RIGHT, KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_UP,
        )) {
            key(code)
            compose.onNodeWithText("Cartão A").assertIsNotFocused()
            compose.onNodeWithText("Cartão B").assertIsNotFocused()
            compose.onNode(isFocused()).assertExists()
        }

        // Voltar fecha a ficha e o foco volta ao cartão que a abriu.
        key(KeyEvent.KEYCODE_BACK)
        compose.runOnIdle {
            assertFalse(open)
            assertEquals(1, closed)
        }
        compose.onNodeWithText("Cartão B").assertIsFocused()
    }

    @Test
    fun detailSheetPlayFavoriteAndAlternativeSourceWorkWithRemote() {
        val g = group("espn", "ESPN Fixture", "fonte-a", "fonte-b")
        var played = 0
        var favorite = 0
        var variantUrl = ""
        compose.setContent {
            Tv {
                ChannelDetailsPage(
                    group = g,
                    isFavorite = false,
                    onPlay = { played++ },
                    onPlayVariant = { variantUrl = it },
                    onToggleFavorite = { favorite++ },
                    onClose = {},
                )
            }
        }
        // Abriu já em modo toque (sem tecla): a primeira seta entra na ficha.
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNode(isFocused()).assertExists()
        // Volta para "Assistir" e aciona.
        compose.onNodeWithText("Assistir").let { node ->
            var guard = 0
            while (runCatching { node.assertIsFocused() }.isFailure && guard++ < 6) key(KeyEvent.KEYCODE_DPAD_UP)
            node.assertIsFocused()
        }
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals(1, played) }

        key(KeyEvent.KEYCODE_DPAD_RIGHT)
        compose.onNodeWithContentDescription("Favorito").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals(1, favorite) }

        key(KeyEvent.KEYCODE_DPAD_DOWN)
        // Cada fonte tem a própria linha (ATV-16): código do país, qualidade e
        // "Fonte N". O id da fonte do pipeline continua fora da tela.
        compose.onNode(isFocused()).assert(hasText("Fonte 1"))
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("https://fixture.invalid/espn-0.m3u8", variantUrl) }
    }

    @Test
    fun detailSheetListsEverySourceOfTheCardAndEachOneIsFocusable() {
        // ATV-16 (caixa, 2026-12-13): o cartão dizia "4 fontes" e a ficha
        // mostrava um chip de qualidade só. Duas fontes da mesma qualidade
        // têm de virar dois itens, alcançáveis pelo controle.
        val variants = listOf(
            ChannelVariant(id = "duas-0", title = "Canal Duas Fontes", url = "https://fixture.invalid/duas-0.m3u8", source = "fonte-a", quality = "HD", country = "BR", indexHealth = "instavel"),
            ChannelVariant(id = "duas-1", title = "Canal Duas Fontes", url = "https://fixture.invalid/duas-1.m3u8", source = "fonte-b", quality = "HD"),
        )
        val g = ChannelGroup(
            key = "duas", display_name = "Canal Duas Fontes", brand = "Canal", group = "Esportes",
            variant_count = variants.size, primary = variants.first(), variants = variants,
        )
        var played = 0
        var variantUrl = ""
        compose.setContent {
            Tv {
                ChannelDetailsPage(
                    group = g,
                    isFavorite = false,
                    onPlay = { played++ },
                    onPlayVariant = { variantUrl = it },
                    onToggleFavorite = {},
                    onClose = {},
                )
            }
        }
        // O número do cabeçalho é o número de itens da lista.
        compose.onNodeWithText("Esportes  ·  2 fontes").assertExists()
        // A ROM sem o glifo combinado mantém só o código da edição.
        val edition = if (android.graphics.Paint().hasGlyph("🇧🇷")) "🇧🇷 BR" else "BR"
        compose.onNodeWithTag("detail-source-0").assertExists().assertHasClickAction()
            .assert(hasText("$edition · HD · Instável")).assert(hasText("Fonte 1"))
        compose.onNodeWithTag("detail-source-1").assertExists().assertHasClickAction()
            .assert(hasText("HD")).assert(hasText("Fonte 2"))
        compose.onNodeWithTag("detail-source-2").assertDoesNotExist()

        // Pelo controle: "Assistir" segue sendo o começo da ficha.
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Assistir").let { node ->
            var guard = 0
            while (runCatching { node.assertIsFocused() }.isFailure && guard++ < 6) key(KeyEvent.KEYCODE_DPAD_UP)
            node.assertIsFocused()
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithTag("detail-source-0").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_RIGHT)
        compose.onNodeWithTag("detail-source-1").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle {
            assertEquals("https://fixture.invalid/duas-1.m3u8", variantUrl)
            assertEquals(0, played)
        }
        // A lista não solta o foco da ficha.
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        key(KeyEvent.KEYCODE_DPAD_RIGHT)
        compose.onNodeWithTag("detail-source-1").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_LEFT)
        compose.onNodeWithTag("detail-source-0").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("https://fixture.invalid/duas-0.m3u8", variantUrl) }
    }

    @Test
    fun backFromSheetReturnsFocusToSameCardInsideLazyRow() {
        // Igual ao catálogo: PosterCard reais numa LazyRow. O foco tem que
        // voltar ao cartão que abriu a ficha, não ao primeiro item da tela.
        val groups = (1..6).map { group("c$it", "Canal $it", "fonte-$it") }
        var opened by mutableStateOf<ChannelGroup?>(null)
        compose.setContent {
            Tv {
                Box(Modifier.fillMaxSize()) {
                    OverlayFocusHost(overlayOpen = opened != null) {
                        Column {
                            FocusButton("Menu")
                            LazyRow {
                                items(groups, key = { it.key }) { g ->
                                    PosterCard(g, isFavorite = false, onClick = { opened = it }, onToggleFavorite = {})
                                }
                            }
                        }
                    }
                    opened?.let { g ->
                        ChannelDetailsPage(g, false, {}, {}, {}, onClose = { opened = null })
                    }
                }
            }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN) // Menu
        key(KeyEvent.KEYCODE_DPAD_DOWN) // primeiro cartão
        key(KeyEvent.KEYCODE_DPAD_RIGHT, times = 2) // terceiro cartão
        compose.onNode(isFocused()).assert(hasText("Canal 3"))
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("c3", opened?.key) }
        compose.onNodeWithText("Assistir").assertIsFocused()
        key(KeyEvent.KEYCODE_BACK)
        compose.runOnIdle { assertEquals(null, opened) }
        // Regressão: o foco ia para o "Menu" (primeiro item da tela).
        compose.onNode(isFocused()).assert(hasText("Canal 3"))
        compose.onNodeWithText("Menu").assertIsNotFocused()
    }


    @Test
    fun closingOverlayWithoutRememberedItemFocusesTheAreaInsteadOfNothing() {
        // Overlay aberto de fora da área (ex.: atalho do lançador): não há
        // cartão lembrado, e o foco não pode sumir; vai para a área.
        var open by mutableStateOf(false)
        compose.setContent {
            Tv {
                Column {
                    FocusButton("Fora") { open = true }
                    OverlayFocusHost(overlayOpen = open) {
                        Column { FocusButton("Primeiro"); FocusButton("Segundo") }
                    }
                    if (open) FocusButton("Fechar overlay") { open = false }
                }
            }
        }
        enterFromTop()
        compose.onNodeWithText("Fora").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertTrue(open) }
        compose.onNodeWithText("Fechar overlay").performSemanticsAction(SemanticsActions.RequestFocus)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertFalse(open) }
        compose.onNode(isFocused()).assert(hasText("Primeiro"))
    }

    @Test
    fun detailsPageShowsGuideAndOpensSimilarChannelWithFocusOnPlay() {
        // UX-06: programação, canais parecidos e nenhum id técnico na tela.
        val first = group("um", "Canal Um", "fonte-tecnica-a", "fonte-tecnica-b")
        val second = group("dois", "Canal Dois", "fonte-tecnica-c")
        var shown by mutableStateOf(first)
        val now = System.currentTimeMillis() / 1000
        compose.setContent {
            Tv {
                ChannelDetailsPage(
                    shown, false, {}, {}, {}, {},
                    loadGuide = {
                        com.streamworks.android.data.GuideInfo.Found(
                            com.streamworks.android.data.GuideEntry(
                                now = com.streamworks.android.data.GuideProgramme(title = "Jornal da Tarde", start = now - 600, stop = now + 600),
                                next = com.streamworks.android.data.GuideProgramme(title = "Filme da Noite", start = now + 600, stop = now + 6000),
                            ),
                        )
                    },
                    similar = listOf(if (shown === first) second else first),
                    onOpenSimilar = { shown = it },
                )
            }
        }
        key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNodeWithText("Jornal da Tarde").assertExists()
        compose.onNodeWithText("Filme da Noite").assertExists()
        compose.onAllNodes(hasText("fonte-tecnica", substring = true)).assertCountEquals(0)
        var guard = 0
        while (runCatching { compose.onNode(isFocused()).assert(hasText("Canal Dois")) }.isFailure && guard++ < 5) key(KeyEvent.KEYCODE_DPAD_DOWN)
        compose.onNode(isFocused()).assert(hasText("Canal Dois"))
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.runOnIdle { assertEquals("dois", shown.key) }
        compose.waitUntil(5_000) { compose.onAllNodes(hasText("Assistir") and isFocused()).fetchSemanticsNodes().size == 1 }
    }

    @Test fun radioDetailsOfferToListenWithoutAVideoQuality() {
        val station = group("RADIOFIXTURE", "Rádio Fixture", "fonte").copy(brand = "RADIO", quality = "SD")
        compose.setContent { Tv { ChannelDetailsPage(station, false, {}, {}, {}, {}) } }
        compose.onNodeWithText("Ouvir").assertExists()
        compose.onNodeWithText("Assistir").assertDoesNotExist()
        compose.onNodeWithText("SD").assertDoesNotExist()
    }

    // ---- Toque (celular): a página tem o próprio voltar ----------------------

    @Test
    fun touchBackButtonClosesDetailsButTouchingTheContentDoesNot() {
        val g = group("espn", "ESPN Fixture", "fonte-a")
        var closed = 0
        compose.setContent {
            StreamworksTheme {
                ChannelDetailsPage(
                    group = g,
                    isFavorite = false,
                    onPlay = {},
                    onPlayVariant = {},
                    onToggleFavorite = {},
                    onClose = { closed++ },
                )
            }
        }
        compose.onNodeWithText("ESPN Fixture").performClick()
        compose.runOnIdle { assertEquals(0, closed) }
        compose.onNodeWithContentDescription("Voltar").performClick()
        compose.runOnIdle { assertEquals(1, closed) }
    }

    private fun openEpisodeList(vm: RemoteHubViewModel, state: () -> RemoteHubState) {
        // A Activity pode estar RESUMED antes de a janela receber o foco no emulador.
        awaitDpad()
        compose.setContent { Tv { Box(Modifier.tvBackToHandlers()) { CinemaScreen(state(), vm, {}, {}) } } }
        // A grade é lazy. Aguarde o efeito do app sem injetar foco ou teclas.
        compose.waitUntil(timeoutMillis = 5_000) {
            compose.onAllNodes(hasText("O mundo de Ana") and isFocused()).fetchSemanticsNodes().size == 1
        }
        compose.onNodeWithText("O mundo de Ana").assertIsFocused()
    }

    @Test fun cinemaResumesSavedTitleByItsOriginalKey() {
        val vm = RemoteHubViewModel(compose.activity.application)
        val recent = com.streamworks.android.ui.libraryCards(
            listOf(com.streamworks.android.catalog.Channel("vod:saved", "Filme salvo", "https://fixture.invalid/film")),
            null, null,
        )
        var played: String? = null
        compose.setContent {
            Tv {
                CinemaScreen(
                    RemoteHubState(items = listOf(VodTitle("new", "Novidade")), total = 1),
                    vm, {}, { played = it.key }, recent,
                )
            }
        }
        compose.onNodeWithText("Continue assistindo").assertIsDisplayed()
        compose.onNodeWithText("Filme salvo").assertIsDisplayed().performClick()
        compose.runOnIdle { assertEquals("vod:saved", played) }
    }

    @Test fun cinemaDetailWithoutPlayableUrlFocusesBack() {
        val series = VodTitle("series", "Ana")
        val episode = VodTitle("episode", "Ana S01E02 - O mundo de Ana", episode = 2)
        val state = RemoteHubState(kind = "series", series = series, items = listOf(episode), total = 1)
        val vm = RemoteHubViewModel(compose.activity.application)
        openEpisodeList(vm) { state }
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        // Sem URL tocável o botão principal não aceita foco: vai para "Voltar".
        compose.onNodeWithText("Indisponível").assertExists()
        compose.onNodeWithText("Voltar").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithText("Indisponível").assertDoesNotExist()
        compose.onNodeWithText("O mundo de Ana").assertIsFocused()
    }

    @Test fun cinemaReturnsFromEpisodeToSeriesAndThenItsPoster() {
        val series = VodTitle("series", "Ana")
        val episode = VodTitle("episode", "Ana S01E02 - O mundo de Ana", url = "https://fixture.invalid/ana-s01e02.mp4", episode = 2)
        val posters = RemoteHubState(kind = "series", items = listOf(series), total = 1)
        var state by mutableStateOf(posters.copy(series = series, items = listOf(episode)))
        val vm = RemoteHubViewModel(compose.activity.application)
        // No celular a janela começa em modo de toque, e nele o cartão não
        // aceita foco; o foco do 1º episódio só é pedido na abertura. Na TV
        // esse modo não existe. O BACK passa pelo mesmo roteamento da raiz do
        // app: sem ele o Compose gasta o primeiro voltar tirando o foco.
        openEpisodeList(vm) { state }
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.onNodeWithText("Temporada 1 · Episódio 2 · O mundo de Ana").assertExists()
        compose.onNodeWithText("Assistir").assertIsFocused()
        key(KeyEvent.KEYCODE_BACK)
        compose.onNodeWithText("O mundo de Ana").assertIsFocused()
        key(KeyEvent.KEYCODE_BACK)
        compose.runOnIdle { state = posters }
        compose.onNodeWithText("Ana").assertIsFocused()
    }
}
