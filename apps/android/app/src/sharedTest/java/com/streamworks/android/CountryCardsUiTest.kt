package com.streamworks.android

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Row
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.ui.PosterCard
import com.streamworks.android.ui.StreamworksTheme
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CountryCardsUiTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun sameTitleShowsTwoEditions() {
        val groups = ChannelGrouping.buildChannelGroups(listOf("BR", "US").map { country ->
            Channel(country, "ESPN", "https://example.invalid/$country", country = country, tvg_id = "espn")
        })
        assertEquals(setOf("ESPN", "ESPN@US"), groups.map { it.key }.toSet())
        compose.setContent {
            StreamworksTheme {
                Row {
                    groups.forEach { PosterCard(it, false, {}, {}) }
                }
            }
        }
        compose.onNodeWithText("BR", useUnmergedTree = true).assertIsDisplayed()
        compose.onNodeWithText("US", useUnmergedTree = true).assertIsDisplayed()
    }
}
