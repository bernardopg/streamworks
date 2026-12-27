package com.streamworks.android

import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertHasNoClickAction
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelectable
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.ScopeFallback
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.CATALOG_SCOPE_ALL
import com.streamworks.android.data.CATALOG_SCOPE_BRAZIL
import com.streamworks.android.data.ScopeSync
import com.streamworks.android.ui.CatalogScopePanel
import com.streamworks.android.ui.SearchAllCountriesAction
import com.streamworks.android.ui.StreamworksTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** ATV-14: a tela diz o catálogo em uso, não o escolhido, até a troca terminar. */
@RunWith(AndroidJUnit4::class)
class CatalogScopePanelTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun option(label: String) =
        compose.onNode(isSelectable().and(hasText(label).or(hasAnyDescendant(hasText(label)))))

    @Test
    fun chosenCatalogOnlyCountsAsInUseAfterItArrives() {
        var preference by mutableStateOf(CATALOG_SCOPE_BRAZIL)
        var delivered by mutableStateOf(CATALOG_SCOPE_BRAZIL)
        var sync by mutableStateOf(ScopeSync.NONE)
        var progress by mutableStateOf(SyncProgress(SyncPhase.IDLE))
        compose.setContent {
            StreamworksTheme {
                CatalogScopePanel(preference, delivered, ScopeFallback.NONE, sync, progress) {
                    preference = it
                    sync = ScopeSync.RUNNING
                }
            }
        }
        option("Brasil").assertIsSelected()
        compose.onNodeWithText("Em uso: Brasil. Menos canais, abertura mais rápida e menos memória.").assertExists()

        option("Todos os países").performClick()
        compose.runOnIdle { assertEquals(CATALOG_SCOPE_ALL, preference) }
        option("Todos os países").assertIsSelected()
        option("Brasil").assertIsNotSelected()
        compose.onNodeWithText("Atualizando o catálogo…").assertExists()
        compose.onNodeWithText("Em uso: Brasil. Menos canais, abertura mais rápida e menos memória.").assertExists()

        compose.runOnIdle { progress = SyncProgress(SyncPhase.FETCHING, total = 16, done = 4) }
        compose.onNodeWithText("Atualizando o catálogo: 4 de 16").assertExists()
        compose.runOnIdle { progress = SyncProgress(SyncPhase.BUILDING) }
        compose.onNodeWithText("Organizando o catálogo…").assertExists()

        compose.runOnIdle { sync = ScopeSync.FAILED }
        compose.onNodeWithText("A última atualização falhou", substring = true).assertExists()
        compose.runOnIdle { sync = ScopeSync.NONE; delivered = CATALOG_SCOPE_ALL }
        compose.onNodeWithText("A última atualização falhou", substring = true).assertDoesNotExist()
        compose.onNodeWithText("Em uso: Todos os países. Todos os canais do servidor. Abre mais devagar e usa mais memória.").assertExists()
    }

    @Test
    fun searchActionStopsAcceptingTapsWhileItUpdates() {
        var updating by mutableStateOf(false)
        var taps = 0
        compose.setContent { StreamworksTheme { SearchAllCountriesAction(updating, onClick = { taps++; updating = true }) } }
        compose.onNodeWithText("Buscar em todos os países").assertHasClickAction().performClick()
        compose.onNodeWithText("Atualizando o catálogo…").assertHasNoClickAction()
        compose.runOnIdle { assertEquals(1, taps) }
    }
}
