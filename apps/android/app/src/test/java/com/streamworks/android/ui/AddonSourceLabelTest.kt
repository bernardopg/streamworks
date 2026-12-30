package com.streamworks.android.ui

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import com.streamworks.android.data.AddonStream
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.toPlaybackGroup
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class AddonSourceLabelTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun namesOnlyRealMetadataAndSelectsTheRightSource() {
        val group = listOf(
            AddonStream(quality = "FHD", audio = "dub", addon_name = "Cinema"),
            AddonStream(audio = "pt-BR", addon_name = "Veja https://privado.invalid"),
            AddonStream(quality = "4K"),
            AddonStream(),
        ).mapIndexed { i, stream -> stream.copy(playable = true, url = "https://video.invalid/$i") }
            .toPlaybackGroup(VodTitle(id = "addon:movie:um", title = "Um"), "Um")!!
        val sources = SourceChoice.playable(group)
        assertEquals(listOf("FHD · Dublado · Cinema", "pt-BR", "4K", "Fonte 4"),
            sources.map { SourceChoice.rowLabel(sources, it) })
        var selected = ""
        compose.setContent {
            androidx.compose.foundation.layout.Column {
                sources.forEach { source ->
                    SourceRow(SourceChoice.rowParts(sources, source)) { selected = source.url }
                }
            }
        }
        compose.onNodeWithText("pt-BR").performClick()
        compose.runOnIdle { assertEquals("https://video.invalid/1", selected) }
    }

    @Test fun repeatedNamesAreNumbered() {
        val group = listOf("Cinema", "Outro", "Cinema").mapIndexed { i, name ->
            AddonStream(addon_name = name, playable = true, url = "https://video.invalid/$i")
        }.toPlaybackGroup(VodTitle(id = "addon:movie:um", title = "Um"), "Um")!!
        val sources = SourceChoice.playable(group)
        assertEquals(listOf("Cinema (1)", "Outro", "Cinema (2)"), sources.map { SourceChoice.rowLabel(sources, it) })
    }

    @Test
    fun expiredTicketIsRenewedAgainOnlyAfterTheVideoAdvanced() {
        assertTrue(renewsTicket(null, 0, advanced = false))
        assertFalse("a fonte ruim não reconecta sem fim", renewsTicket(0, 3_600_000, advanced = false))
        assertFalse(renewsTicket(0, 59_999, advanced = true))
        assertTrue(renewsTicket(0, 60_000, advanced = true))
    }
}
