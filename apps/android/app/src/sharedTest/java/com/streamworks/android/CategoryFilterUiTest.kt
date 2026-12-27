package com.streamworks.android

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import com.streamworks.android.catalog.*
import com.streamworks.android.ui.CategoryFilterBar
import com.streamworks.android.ui.StreamworksTheme
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CategoryFilterUiTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun countryMenuUsesServerCountAndChangesOnlyCountry() {
        val filters = categoryFilters("esportes", "BR")
        val pages = CategoryPages("esportes", filters = filters, facets = mapOf(
            "country" to listOf(IndexFacetValue("PT", "PT", 8))))
        var applied: IndexFilters? = null
        compose.setContent { StreamworksTheme { CategoryFilterBar(pages, { applied = it }, {}) } }
        compose.onNodeWithText("País · Brasil").performClick()
        compose.onNodeWithText("Portugal · 8").performClick()
        compose.runOnIdle { assertEquals(filters.copy(countries = setOf("PT")), applied) }
    }
}
