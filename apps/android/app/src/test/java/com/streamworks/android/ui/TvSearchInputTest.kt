package com.streamworks.android.ui

import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.*
import com.streamworks.android.pressKey
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
@org.robolectric.annotation.Config(qualifiers = "w960dp-h540dp-mdpi")
class TvSearchInputTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @org.junit.Before fun dpad() {
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().setInTouchMode(false)
        compose.runOnUiThread { compose.activity.window.decorView.requestFocusFromTouch() }
    }
    private val variant = ChannelVariant("a", "Arena", "https://fixture.invalid/a")
    private val group = ChannelGroup("a", "Arena", "TV", primary = variant, variants = listOf(variant))
    private var response by mutableStateOf(SearchResults("", null, emptyList()))
    private var matches by mutableStateOf<CinemaMatches?>(null)
    private val categories = listOf(Category("sport", "Esporte", 1))
    private lateinit var vm: CatalogViewModel

    private fun open() {
        vm = CatalogViewModel(compose.activity.application, CatalogSnapshot(1, 1, 1, categories, emptyMap(), emptyMap()))
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) {
                    val query by vm.query.collectAsState()
                    val list = rememberLazyListState()
                    val targets = remember { SearchScopeFocus() }
                    val focus = remember { SearchScreenFocus() }
                    focus.Follow(query, null, response, matches, list, targets)
                    CatalogList(true, Modifier.tvSearchKeys({ vm.query.value }, { focus.cancel(); vm.setQuery(it) }, { focus.confirm(query) }), list) {
                        item { Spacer(Modifier.height(56.dp)) }
                        searchContent(vm, query, null, emptyList(), response, categories, matches, true, scopeFocus = targets, tvSearch = focus)
                    }
                }
            }
        }
        compose.mainClock.advanceTimeBy(160)
        compose.onNodeWithContentDescription("1").assertIsFocused()
    }

    private fun key(code: Int) {
        pressKey(code)
        compose.mainClock.advanceTimeBy(80)
        compose.waitForIdle()
    }

    private fun activate(label: String) {
        compose.onNodeWithText(label).performSemanticsAction(SemanticsActions.RequestFocus)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
    }

    @Test fun suggestionWaitsForTheMatchingResultAndNeedsNoArrow() {
        open()
        activate("Esporte")
        assertEquals("Esporte", vm.query.value)
        response = SearchResults("Esp", null, listOf(group))
        compose.mainClock.advanceTimeBy(160)
        compose.onNodeWithText("Arena").assertDoesNotExist()
        response = SearchResults("Esporte", null, listOf(group))
        compose.mainClock.advanceTimeBy(240)
        compose.onNodeWithText("Arena").assertIsFocused()
    }

    @Test fun aFilmCanArriveAfterTheEmptyChannelList() {
        matches = CinemaMatches()
        open()
        activate("Esporte")
        response = SearchResults("Esporte", null, emptyList())
        compose.mainClock.advanceTimeBy(160)
        compose.onNodeWithText("Nenhum resultado").assertDoesNotExist()
        matches = CinemaMatches("Esporte", movies = listOf(com.streamworks.android.data.VodTitle("a", "O Jogo")))
        compose.mainClock.advanceTimeBy(240)
        compose.onNodeWithText("O Jogo").assertIsFocused()
    }

    @Test fun emptySearchKeepsKeyboardAndExplainsWhatHappened() {
        open()
        activate("Esporte")
        response = SearchResults("Esporte", null, emptyList())
        compose.mainClock.advanceTimeBy(240)
        compose.onNodeWithContentDescription("1").assertIsFocused()
        compose.onNodeWithText("Nenhum resultado").assertIsDisplayed()
    }

    @Test fun cinemaConfirmationWaitsForTheFirstPoster() {
        val cinema = RemoteHubViewModel(compose.activity.application)
        var state by mutableStateOf(RemoteHubState())
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) {
                    CinemaScreen(state, cinema, {}, {})
                }
            }
        }
        compose.onNodeWithContentDescription("Buscar").performSemanticsAction(SemanticsActions.RequestFocus)
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        compose.mainClock.advanceTimeBy(160)
        compose.onNodeWithContentDescription("1").assertIsFocused()
        key(KeyEvent.KEYCODE_A)
        compose.onAllNodesWithText("a").assertCountEquals(2)
        activate("Buscar")
        state = RemoteHubState(query = "a", loading = true)
        compose.mainClock.advanceTimeBy(120)
        state = RemoteHubState(query = "a", items = listOf(com.streamworks.android.data.VodTitle("a", "Arena")))
        compose.mainClock.advanceTimeBy(240)
        compose.onNodeWithText("Arena").assertIsFocused()
    }

    @Test fun retriedAddonSendsTheFocusToItsFirstPoster() {
        val cinema = RemoteHubViewModel(compose.activity.application)
        val missing = listOf(com.streamworks.android.data.AddonCatalogRow("a", "movie", "1", "Lento"))
        var state by mutableStateOf(RemoteHubState(kind = "addons", hasAddons = true, missingRows = missing))
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) { CinemaScreen(state, cinema, {}, {}) }
            }
        }
        compose.mainClock.advanceTimeBy(160)
        activate("Tentar de novo")
        compose.runOnIdle { state = state.copy(loading = true) }
        compose.waitForIdle()
        compose.runOnIdle {
            state = state.copy(loading = false, missingRows = emptyList(), items = listOf(com.streamworks.android.data.VodTitle("a", "Arena")))
        }
        compose.mainClock.advanceTimeBy(240)
        compose.onNodeWithText("Arena").assertIsFocused()
    }

    @Test fun orderSharesTheLineOfTheTabs() {
        val cinema = RemoteHubViewModel(compose.activity.application)
        val state = RemoteHubState(canSort = true, items = listOf(com.streamworks.android.data.VodTitle("a", "Arena")))
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) { CinemaScreen(state, cinema, {}, {}) }
            }
        }
        val tab = compose.onNodeWithText("Filmes").getBoundsInRoot()
        val order = compose.onNodeWithText("Destaques").getBoundsInRoot()
        assertEquals(tab.top.value, order.top.value, 1f)
    }

    @Test fun physicalKeysAndRemoteShareTheQueryUntilConfirmation() {
        open()
        compose.onNodeWithContentDescription("1").assertIsFocused()
        key(KeyEvent.KEYCODE_A)
        key(KeyEvent.KEYCODE_SPACE)
        key(KeyEvent.KEYCODE_7)
        assertEquals("a 7", vm.query.value)
        key(KeyEvent.KEYCODE_DEL)
        assertEquals("a ", vm.query.value)
        key(KeyEvent.KEYCODE_DPAD_RIGHT)
        compose.onNodeWithContentDescription("2").assertIsFocused()
        key(KeyEvent.KEYCODE_DPAD_CENTER)
        assertEquals("a 2", vm.query.value)
        response = SearchResults("a 2", null, listOf(group))
        compose.mainClock.advanceTimeBy(160)
        compose.onNodeWithContentDescription("2").assertIsFocused()
        activate("Buscar")
        compose.onNodeWithText("Arena").assertIsFocused()
    }
}
