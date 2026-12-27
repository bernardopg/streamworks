package com.streamworks.android

import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.*
import com.streamworks.android.ui.*
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class TouchNavigationTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun catalog(tablet: Boolean = false): CatalogViewModel {
        val categories = (1..30).map { Category("c$it", "Categoria $it", 1) }
        val groups = categories.associate { category ->
            val source = ChannelVariant(category.slug, "Canal ${category.slug}", "")
            category.slug to listOf(ChannelGroup(source.id, source.title, "", primary = source, variants = listOf(source)))
        }
        val snap = CatalogSnapshot(1, 1, 30, categories, groups, emptyMap())
        val vm = compose.runOnUiThread { CatalogViewModel(compose.activity.application, snap) }
        compose.setContent {
            val config = android.content.res.Configuration(androidx.compose.ui.platform.LocalConfiguration.current)
            if (tablet) config.smallestScreenWidthDp = 600
            CompositionLocalProvider(
                LocalFormFactor provides FormFactor.PHONE,
                androidx.activity.compose.LocalActivity provides null,
                androidx.compose.ui.platform.LocalConfiguration provides config,
            ) {
                StreamworksTheme { StreamworksRoot(vm) }
            }
        }
        return vm
    }

    /** Celular em pé: a categoria aberta é uma grade que rola para baixo, não uma fileira só. */
    @Test fun phoneCategoryIsATwoColumnGrid() {
        val cards = (1..9).map {
            val source = ChannelVariant("g$it", "Arena $it", "")
            ChannelGroup(source.id, source.title, "", primary = source, variants = listOf(source))
        }
        val snap = CatalogSnapshot(1, 1, 9, listOf(Category("esportes", "Esportes", 9)), mapOf("esportes" to cards), emptyMap())
        val vm = compose.runOnUiThread { CatalogViewModel(compose.activity.application, snap) }
        compose.setContent {
            CompositionLocalProvider(
                LocalFormFactor provides FormFactor.PHONE,
                LocalDeviceProfile provides resolveDeviceProfile(compose.activity, 411),
                androidx.activity.compose.LocalActivity provides null,
            ) {
                StreamworksTheme { StreamworksRoot(vm) }
            }
        }
        compose.runOnIdle { vm.selectCategory("esportes") }
        fun card(n: Int) = compose.onNodeWithText("Arena $n").fetchSemanticsNode().boundsInRoot
        val (first, second, third) = Triple(card(1), card(2), card(3))
        org.junit.Assert.assertEquals(first.top, second.top, 0.5f)
        org.junit.Assert.assertTrue(second.left > first.right)
        org.junit.Assert.assertEquals(first.left, third.left, 0.5f)
        org.junit.Assert.assertTrue(third.top > first.bottom)
        compose.onNodeWithText("Outros").assertDoesNotExist()
        compose.onNode(hasScrollToKeyAction() and SemanticsMatcher.keyIsDefined(androidx.compose.ui.semantics.SemanticsProperties.VerticalScrollAxisRange))
            .performScrollToNode(hasText("Arena 9"))
        compose.onNodeWithText("Arena 9").assertIsDisplayed()
    }

    /** O teclado segue o foco do campo: com a ficha aberta ou a busca enviada, ele tem de sair. */
    @Test fun searchFieldLosesFocusWhenSubmittedOrCovered() {
        val vm = catalog()
        tab("Buscar").performClick()
        val field = compose.onNode(hasSetTextAction())
        field.performClick().assertIsFocused()
        field.performTextInput("canal")
        field.performImeAction()
        field.assertIsNotFocused()
        field.performClick().assertIsFocused()
        compose.runOnIdle { vm.openDetails(vm.snapshot.value!!.groupsByCategory.getValue("c2").single()) }
        compose.onNodeWithTag("channel-details").assertIsDisplayed()
        back()
        compose.onNode(hasSetTextAction()).assertIsNotFocused().assertTextContains("canal")
    }

    private fun tab(label: String) = compose.onNodeWithTag("nav-$label")
    private fun back() = compose.runOnIdle { compose.activity.onBackPressedDispatcher.onBackPressed() }

    @Test fun homeWithoutGuideOpensWholeCategory() {
        val vm = catalog()
        compose.onNodeWithText("Assistir").assertIsDisplayed()
        compose.onNodeWithText("No ar agora", substring = true).assertDoesNotExist()
        compose.onAllNodesWithText("Ver tudo")[0].performClick()
        tab("Ao vivo").assertIsSelected()
        compose.runOnIdle { org.junit.Assert.assertEquals("c2", vm.selectedCategory.value) }
        compose.onNodeWithText("Canal c2").assertIsDisplayed()
        compose.onNodeWithText("Assistir").assertDoesNotExist()
    }

    @Test fun tabletShowsFixedVerticalRail() {
        catalog(tablet = true)
        val home = tab("Início").fetchSemanticsNode().boundsInRoot
        val live = tab("Ao vivo").performClick().assertIsSelected().fetchSemanticsNode().boundsInRoot
        org.junit.Assert.assertTrue(live.top >= home.bottom)
        org.junit.Assert.assertEquals(home.width, live.width, 0.1f)
    }

    @Test fun sectionsAndBack() {
        catalog()
        tab("Início").assertIsSelected()
        for (label in listOf("Ao vivo", "Cinema", "Minha lista", "Buscar")) {
            tab(label).assertWidthIsAtLeast(48.dp).assertHeightIsAtLeast(48.dp).performClick()
            tab(label).assertIsSelected()
            back()
            tab("Início").assertIsSelected()
        }
        tab("Buscar").performClick()
        tab("Minha lista").performClick()
        compose.onNode(hasSetTextAction()).assertDoesNotExist()
    }

    @Test fun cinemaKeepsItsFilterBetweenSections() {
        catalog()
        tab("Cinema").performClick()
        val cinema = compose.runOnIdle {
            androidx.lifecycle.ViewModelProvider(compose.activity)[RemoteHubViewModel::class.java]
        }
        compose.runOnIdle { cinema.selectSection("fixture") }
        tab("Minha lista").performClick()
        tab("Cinema").performClick()
        tab("Cinema").assertIsSelected()
        compose.runOnIdle { org.junit.Assert.assertEquals("fixture", cinema.state.value.section) }
    }

    @Test fun detailsCoverNavigationAndBackRestoresIt() {
        val vm = catalog()
        tab("Ao vivo").performClick()
        compose.runOnIdle { vm.openDetails(vm.snapshot.value!!.groupsByCategory.getValue("c2").single()) }
        compose.onNodeWithTag("channel-details").assertIsDisplayed()
        tab("Ao vivo").assertDoesNotExist()
        back()
        tab("Ao vivo").assertIsSelected()
    }

    @Test fun operationsRequireSettingsAndReturnThere() {
        catalog()
        val operations = listOf("Servidor", "Atualizar fontes", "Estatísticas", "Addons", "Compartilhar diagnóstico")
        for (section in listOf("Início", "Ao vivo", "Minha lista", "Buscar")) {
            tab(section).performClick()
            operations.forEach { compose.onNodeWithText(it).assertDoesNotExist() }
        }
        tab("Início").performClick()
        compose.onNodeWithContentDescription("Configurações").performClick()
        tab("Início").assertDoesNotExist()
        operations.forEach { compose.onNodeWithText(it).performScrollTo().assertIsDisplayed() }
        for (label in listOf("Estatísticas", "Addons")) {
            compose.onNodeWithText(label).performScrollTo().performClick()
            compose.onNodeWithContentDescription("Fechar configurações").assertDoesNotExist()
            back()
            compose.onNodeWithText(label).assertExists()
        }
        back()
        tab("Início").assertIsSelected()
    }

    @Test fun shortcutsReplaceSearchAndCinema() {
        val vm = catalog()
        fun shortcut(action: String) {
            val intent = android.content.Intent("com.streamworks.android.OPEN_$action").putExtra("category", "c2")
            compose.runOnIdle { vm.openShortcut(parseStartup(intent), FormFactor.PHONE) }
        }
        tab("Buscar").performClick()
        shortcut("CATEGORY")
        tab("Ao vivo").assertIsSelected()
        compose.onNodeWithText("Canal c2").assertIsDisplayed()
        tab("Cinema").performClick()
        shortcut("FAVORITES")
        tab("Minha lista").assertIsSelected()
        compose.runOnIdle { org.junit.Assert.assertEquals(HomeFocus.FAVORITES, vm.homeFocus.value) }
        tab("Início").performClick()
        shortcut("RECENTS")
        tab("Minha lista").assertIsSelected()
        compose.runOnIdle { org.junit.Assert.assertEquals(HomeFocus.RECENTS, vm.homeFocus.value) }
    }

    @Test fun liveRestoresScrollUntilReselected() {
        val vm = catalog()
        tab("Ao vivo").performClick()
        compose.onNode(hasScrollToIndexAction() and hasScrollAction() and
            SemanticsMatcher.keyIsDefined(androidx.compose.ui.semantics.SemanticsProperties.VerticalScrollAxisRange))
            .performScrollToIndex(12)
        compose.onNodeWithContentDescription("Configurações").assertIsNotDisplayed()
        val live = vm.touchNavigation.lists.getValue(TouchSection.LIVE)
        compose.runOnIdle { org.junit.Assert.assertEquals(12, live.firstVisibleItemIndex) }
        tab("Minha lista").performClick()
        tab("Ao vivo").performClick()
        compose.runOnIdle { org.junit.Assert.assertEquals(12, live.firstVisibleItemIndex) }
        compose.onNodeWithContentDescription("Configurações").assertIsNotDisplayed()
        tab("Ao vivo").performClick()
        compose.onNodeWithContentDescription("Configurações").assertIsDisplayed()
    }
}
