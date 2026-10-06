package com.streamworks.android

import android.app.Application
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.rememberDrawerState
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.*
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.Category
import com.streamworks.android.data.VodTitle
import com.streamworks.android.ui.*
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class NativeUiTest {
    @get:Rule val compose = createComposeRule()

    @Test
    fun drawerExposesNativeCinemaAndOperations() {
        var selected = ""
        compose.setContent {
            StreamworksTheme {
                ModalNavigationDrawer(drawerState = rememberDrawerState(DrawerValue.Open), drawerContent = {
                    CatalogDrawer(listOf(Category("sports", "Esportes", 4)), null, null,
                        onHome = {}, onCategory = {}, onFavorites = {}, onRecents = {}, onConnection = {},
                        onSync = {}, onDiagnostics = {}, onCinema = { selected = "cinema" }, onOperations = { selected = "operations" })
                }) { }
            }
        }
        compose.onNodeWithText("Cinema").performScrollTo().performClick()
        compose.runOnIdle { assertEquals("cinema", selected) }
        compose.onNodeWithText("Operações e validações").performScrollTo().performClick()
        compose.runOnIdle { assertEquals("operations", selected) }
    }

    @Test
    fun cinemaOpensDetailsAndPlaysSelectedVod() {
        val app = ApplicationProvider.getApplicationContext<Application>()
        val vm = RemoteHubViewModel(app)
        var played = ""
        val item = VodTitle("fixture", "Filme fixture", "https://media/fixture.mp4")
        compose.setContent {
            StreamworksTheme { Column { CinemaContent(RemoteHubState(items = listOf(item), total = 1), vm) { played = it.primary.id } } }
        }
        compose.onNodeWithText("Filme fixture").performClick()
        compose.onNodeWithText("Assistir").assertIsEnabled().performClick()
        compose.runOnIdle { assertEquals("vod:fixture", played) }
    }

    @Test
    fun remoteOperationRequiresConfirmationAndCanBeDismissed() {
        val vm = RemoteHubViewModel(ApplicationProvider.getApplicationContext())
        compose.setContent {
            StreamworksTheme { Column { OperationsContent(RemoteHubState(tokenConfigured = true), vm) } }
        }
        compose.onNodeWithText("Validação rápida").performScrollTo().performClick()
        compose.onNodeWithText("Confirmar operação remota").assertIsDisplayed()
        compose.onNodeWithText("Não executar").performClick()
        compose.onNodeWithText("Confirmar operação remota").assertDoesNotExist()
        assertTrue(vm.state.value.status == null)
    }
}
