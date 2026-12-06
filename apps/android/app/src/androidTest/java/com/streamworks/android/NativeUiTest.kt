package com.streamworks.android

import android.app.Application
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.rememberDrawerState
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.*
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.Category
import com.streamworks.android.data.PipelineStats
import com.streamworks.android.data.StatsMetrics
import com.streamworks.android.data.StatsRun
import com.streamworks.android.data.VodTitle
import com.streamworks.android.ui.*
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class NativeUiTest {
    @get:Rule val compose = createComposeRule()

    @Test
    fun drawerExposesCinemaAndStatsButNoOperations() {
        var selected = ""
        compose.setContent {
            StreamworksTheme {
                ModalNavigationDrawer(drawerState = rememberDrawerState(DrawerValue.Open), drawerContent = {
                    CatalogDrawer(listOf(Category("sports", "Esportes", 4)), null, null,
                        onHome = {}, onCategory = {}, onFavorites = {}, onRecents = {}, onConnection = {},
                        onSync = {}, onDiagnostics = {}, onCinema = { selected = "cinema" }, onStats = { selected = "stats" })
                }) { }
            }
        }
        compose.onNodeWithText("Cinema").performScrollTo().performClick()
        compose.runOnIdle { assertEquals("cinema", selected) }
        compose.onNodeWithText("Estatísticas").performScrollTo().performClick()
        compose.runOnIdle { assertEquals("stats", selected) }
        // O app não dispara operações do pipeline.
        compose.onNodeWithText("Operações").assertDoesNotExist()
    }

    @Test
    fun cinemaOpensDetailsAndPlaysSelectedVod() {
        val app = ApplicationProvider.getApplicationContext<Application>()
        val vm = RemoteHubViewModel(app)
        var played = ""
        val item = VodTitle("fixture", "Filme fixture", "https://media/fixture.mp4")
        compose.setContent {
            StreamworksTheme { CinemaScreen(RemoteHubState(items = listOf(item), total = 1), vm, {}) { played = it.primary.id } }
        }
        compose.onNodeWithText("Filme fixture").performClick()
        compose.onNodeWithText("Assistir").assertIsDisplayed().performClick()
        compose.runOnIdle { assertEquals("vod:fixture", played) }
    }

    @Test
    fun statsShowsLastRunAndHistoryReadOnly() {
        val stats = PipelineStats(
            today = "2026-12-05",
            metrics = StatsMetrics(published_entries = 134518, validated_entries = 133781),
            history = listOf(StatsRun(date = "2026-12-05", valid = 133781, success_rate = 32.5)),
        )
        compose.setContent {
            StreamworksTheme { StatsScreen(RemoteHubState(stats = stats), onRetry = {}, onClose = {}) }
        }
        compose.onNodeWithText("134.518").assertIsDisplayed()
        compose.onNodeWithText("Últimos runs").assertIsDisplayed()
        compose.onNodeWithText("Validação rápida").assertDoesNotExist()
    }
}
