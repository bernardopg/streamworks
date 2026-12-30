package com.streamworks.android.ui

import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.data.VodTitle
import com.streamworks.android.player.PlaybackProgress
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ResumePointTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun openTvDetailsFollowRemotePauseAndRemoval() {
        val store = PlaybackProgress(compose.activity)
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) {
                    VodDetail(VodTitle("addon:series:ep1", "Teste", episode = 1), {}, {}, null, addon = true)
                }
            }
        }
        val label = "Continuar de 1:12"
        compose.onNodeWithText(label).assertDoesNotExist()
        store.shared.merge(Json.parseToJsonElement(
            """{"addon:episode:ep1":{"updated_at":5,"position":72.1,"duration":240}}""",
        ).jsonObject)
        compose.waitUntil(5000) { compose.onAllNodes(hasText(label)).fetchSemanticsNodes().size == 1 }
        store.shared.merge(Json.parseToJsonElement(
            """{"addon:episode:ep1":{"updated_at":6,"deleted":true}}""",
        ).jsonObject)
        compose.waitUntil(5000) { compose.onAllNodes(hasText(label)).fetchSemanticsNodes().isEmpty() }
    }
}
