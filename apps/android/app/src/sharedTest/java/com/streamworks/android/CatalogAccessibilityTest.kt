package com.streamworks.android

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.VodTitle
import com.streamworks.android.ui.*
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CatalogAccessibilityTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()
    private val source = ChannelVariant("1", "Arena Central", "")
    private val card = ChannelGroup("1", source.title, "", primary = source, variants = listOf(source))

    private fun large(content: @androidx.compose.runtime.Composable () -> Unit) {
        compose.setContent {
            CompositionLocalProvider(
                LocalDensity provides Density(LocalDensity.current.density, 1.3f),
                LocalFormFactor provides FormFactor.PHONE,
            ) { StreamworksTheme { content() } }
        }
    }

    @Test fun cardTitleWrapsAndFavoriteHasStateAndTarget() {
        var clicked = false
        large { PosterCard(card, false, {}, { clicked = true }) }
        val layouts = mutableListOf<TextLayoutResult>()
        compose.onNodeWithText(source.title, useUnmergedTree = true)
            .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { assertTrue(it(layouts)) }
        assertFalse(layouts.single().hasVisualOverflow)
        compose.onNodeWithContentDescription("Favorito").assertWidthIsAtLeast(48.dp)
            .assertHeightIsAtLeast(48.dp).assert(hasStateDescription("Fora dos favoritos")).performClick()
        compose.runOnIdle { assertTrue(clicked) }
    }

    @Test fun heroHasHeadingAndPlayAction() {
        var played: ChannelGroup? = null
        large { HeroCarousel(listOf(card), { true }, { played = it }, {}) }
        compose.onNodeWithText(source.title).assert(SemanticsMatcher.keyIsDefined(SemanticsProperties.Heading))
        compose.onNodeWithText("Assistir").assertHeightIsAtLeast(48.dp).performClick()
        compose.runOnIdle { assertEquals(card, played) }
    }

    @Test fun navigationAndOfflineRetry() {
        var retries = 0
        large {
            Column {
                TopBar("Catálogo", null, {})
                SyncErrorBanner(SyncProgress(SyncPhase.ERROR, serverUnavailable = true), 1L) { retries++ }
            }
        }
        compose.onNodeWithContentDescription("Configurações").assertHasClickAction()
            .assertWidthIsAtLeast(48.dp).assertHeightIsAtLeast(48.dp)
        compose.onNodeWithText("Sem servidor", substring = true).assertIsDisplayed()
        compose.onNodeWithText("Tentar de novo").performClick()
        compose.runOnIdle { assertEquals(1, retries) }
    }

    @Test fun chipTextSitsInTheMiddleOfTheTarget() {
        large { Column { CategoryChip("Cinema", 0, false) {}; SelectChip("Animes", true, {}) } }
        for (label in listOf("Cinema", "Animes")) {
            val target = compose.onNode(hasText(label) and hasClickAction()).assertHeightIsAtLeast(48.dp).fetchSemanticsNode().boundsInRoot
            val text = compose.onNode(hasText(label) and hasClickAction().not(), useUnmergedTree = true).fetchSemanticsNode().boundsInRoot
            assertEquals(label, target.center.y, text.center.y, 2f)
        }
    }

    @Test fun screenBehindAnOverlayLeavesTheAccessibilityTree() {
        var covered by mutableStateOf(false)
        large { Box(Modifier.behindOverlay(covered)) { CategoryChip("Cinema", 0, false) {} } }
        compose.onNodeWithText("Cinema").assertIsDisplayed()
        compose.runOnIdle { covered = true }
        compose.onNodeWithText("Cinema").assertDoesNotExist()
    }

    @Test fun seekWithTalkBack() {
        var position = 0L
        large { Box(Modifier.padding(24.dp)) { SeekBar(1000L, 2000L, 4000L, Modifier) { position = it } } }
        val bar = compose.onNodeWithContentDescription("Posição da reprodução")
        bar.performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it(0.75f)) }
        compose.runOnIdle { assertEquals(3000L, position) }
        // A barra é baixa, mas o toque vale 10 dp acima e abaixo dela.
        bar.performTouchInput { click(Offset(width / 4f, height + 8.dp.toPx())) }
        compose.runOnIdle { assertEquals(1000f, position.toFloat(), 20f) }
    }

    @Test fun categoryAndCinemaRowsExposeSeparateActions() {
        val opened = mutableListOf<String>()
        large {
            LazyColumn {
                item { SearchSuggestions(listOf(Category("sport", "Esportes", 2))) { opened.add(it) } }
                cinemaRow("Filmes", listOf(VodTitle("f", "Arena filme"))) { opened.add(it.id) }
                cinemaRow("Séries", listOf(VodTitle("s", "Arena série"))) { opened.add(it.id) }
            }
        }
        for (label in listOf("Esportes", "Arena filme", "Arena série")) {
            compose.onNodeWithText(label).assertHeightIsAtLeast(48.dp).performClick()
        }
        compose.runOnIdle { assertEquals(listOf("Esportes", "f", "s"), opened) }
    }
}
