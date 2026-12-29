package com.streamworks.android.ui

import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** ATV-26: a ordem de "Esportes a seguir" muda com o guia, e a fileira não pode ir junto. */
@RunWith(AndroidJUnit4::class)
@org.robolectric.annotation.Config(qualifiers = "w960dp-h540dp-mdpi")
class RowStartTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private var channels by mutableStateOf(listOf("Um", "Dois", "Três", "Quatro", "Cinco", "Seis", "Sete", "Oito", "Nove"))

    @Before fun dpad() {
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().setInTouchMode(false)
        compose.runOnUiThread { compose.activity.window.decorView.requestFocusFromTouch() }
    }

    private fun group(name: String): ChannelGroup {
        val variant = ChannelVariant(name, name, "https://fixture.invalid/$name")
        return ChannelGroup(name, name, "TV", primary = variant, variants = listOf(variant))
    }

    private fun open() = compose.setContent {
        StreamworksTheme {
            CompositionLocalProvider(LocalFormFactor provides FormFactor.TV) {
                CategoryRail("Esportes a seguir", channels.map(::group), { false }, {}, {})
            }
        }
    }

    /** O programa do primeiro canal começou: ele vai para o fim da fileira. */
    private fun firstGoesLast() {
        compose.runOnIdle { channels = channels.drop(1) + channels.first() }
        compose.waitForIdle()
    }

    private fun left(name: String) = compose.onNodeWithText(name).assertIsDisplayed().getUnclippedBoundsInRoot().left

    @Test fun rowAtTheStartStaysAtTheStart() {
        open()
        val start = left("Um")
        firstGoesLast()
        assertEquals(start, left("Dois"))
    }

    @Test fun rowThePersonScrolledDoesNotMove() {
        open()
        compose.onNode(hasScrollToIndexAction()).performScrollToIndex(3)
        val before = left("Quatro")
        firstGoesLast()
        assertEquals(before, left("Quatro"))
    }

    @Test fun focusedCardKeepsTheFocusWhenTheOrderChanges() {
        open()
        val card = hasText("Um") and SemanticsMatcher.keyIsDefined(SemanticsActions.RequestFocus)
        compose.onNode(card).performSemanticsAction(SemanticsActions.RequestFocus)
        compose.onNode(card).assertIsFocused()
        firstGoesLast()
        compose.onNode(card).assertIsFocused().assertIsDisplayed()
    }
}
