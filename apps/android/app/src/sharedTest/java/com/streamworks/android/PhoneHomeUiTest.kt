package com.streamworks.android

import android.graphics.Bitmap
import androidx.activity.ComponentActivity
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.*
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.GuideProgramme
import com.streamworks.android.data.LiveRow
import com.streamworks.android.ui.*
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okio.Buffer
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneHomeUiTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun card(key: String): ChannelGroup {
        val source = ChannelVariant(key, key, "")
        return ChannelGroup(key, key, key.uppercase(), primary = source, variants = listOf(source))
    }

    @Test fun currentProgrammeAndCategoryAction() {
        val hero = card("Arena")
        val channel = card("Centro")
        val categories = listOf(Category("local", "Local", 2))
        val groups = mapOf("local" to listOf(hero, channel))
        val snap = CatalogSnapshot(1, 1, 2, categories, groups, emptyMap())
        val vm = compose.runOnUiThread { CatalogViewModel(compose.activity.application, snap) }
        val guide = mapOf("Arena" to GuideEntry(GuideProgramme("Final")), "Centro" to GuideEntry(GuideProgramme("Jornal")))
        val row = LiveRow("local-false", "Local", listOf(hero, channel), guide, 1, "local")
        val home = phoneHome(listOf(hero), categories, groups, emptyList(), emptyList(), listOf(row))
        compose.setContent {
            CompositionLocalProvider(LocalFormFactor provides FormFactor.PHONE) {
                StreamworksTheme {
                    LazyColumn {
                        homeContent(vm, snap, null, null, null, emptyList(), LibraryCards.EMPTY, LibraryCards.EMPTY,
                            null, false, 1, home, emptyMap(), vm::selectCategory, onLive = vm::showLive)
                    }
                }
            }
        }
        compose.onNodeWithText("Final").assertIsDisplayed()
        compose.onNodeWithText("No ar agora · Local").assertIsDisplayed()
        compose.onNodeWithText("Agora · Jornal").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Ver tudo").performScrollTo().assertHeightIsAtLeast(48.dp).performClick()
        compose.runOnIdle { assertEquals("local", vm.selectedCategory.value) }
    }

    @Test fun heroActionsWithLargeTextAndWideLogo() {
        MockWebServer().use { server ->
            val buffer = Buffer()
            val bitmap = Bitmap.createBitmap(240, 60, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(android.graphics.Color.CYAN)
            android.graphics.Canvas(bitmap).drawText("ARENA", 30f, 46f, android.graphics.Paint().apply { textSize = 48f })
            bitmap.compress(Bitmap.CompressFormat.PNG, 100, buffer.outputStream())
            server.enqueue(MockResponse.Builder().addHeader("Content-Type", "image/png").body(buffer).build())
            server.start()
            val hero = card("Arena Central").copy(logo = server.url("/arena.png").toString())
            val favorite = mutableStateOf(false)
            var played: ChannelGroup? = null
            compose.setContent {
                CompositionLocalProvider(
                    LocalFormFactor provides FormFactor.PHONE,
                    LocalDensity provides Density(LocalDensity.current.density, 1.3f),
                ) {
                    StreamworksTheme {
                        HeroCarousel(listOf(hero), { favorite.value }, { played = it }, { favorite.value = !favorite.value })
                    }
                }
            }
            compose.waitUntil(10_000) { server.requestCount > 0 }
            for (label in listOf("Arena Central", "Assistir", "Minha lista")) {
                val layouts = mutableListOf<TextLayoutResult>()
                compose.onNodeWithText(label, useUnmergedTree = true)
                    .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { assertTrue(it(layouts)) }
                val layout = layouts.single()
                // O parágrafo pode ocupar toda a largura oferecida pela Row, mesmo
                // quando o Text mede só os glifos. Confira as linhas efetivas.
                assertFalse(label, layout.didOverflowHeight)
                assertEquals(label.length, layout.getLineEnd(layout.lineCount - 1))
                repeat(layout.lineCount) { line ->
                    assertFalse(label, layout.isLineEllipsized(line))
                    assertTrue(label, layout.getLineLeft(line) >= 0f)
                    assertTrue(label, layout.getLineRight(line) <= layout.size.width + 1f)
                }
            }
            val list = compose.onNodeWithText("Minha lista").assertHeightIsAtLeast(48.dp)
            list.performClick().assert(hasStateDescription("Nos favoritos"))
            list.performClick().assert(hasStateDescription("Fora dos favoritos"))
            compose.onNodeWithText("Assistir").assertHeightIsAtLeast(48.dp).performClick()
            compose.runOnIdle { assertEquals(hero, played) }
        }
    }
}
