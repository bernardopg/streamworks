package com.streamworks.android.ui

import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.GuideProgramme
import com.streamworks.android.data.LiveRow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneHomeTest {
    private fun cards(vararg ids: String) = ids.map {
        val source = ChannelVariant(it, it, "")
        ChannelGroup(it, it, "", primary = source, variants = listOf(source))
    }

    private val categories = listOf(Category("a", "A", 3), Category("b", "B", 2), Category("c", "C", 2))

    @Test fun personalRowsWinAndEmptyRowsDoNotSeparateNeighbours() {
        val rails = mapOf("a" to cards("r", "x"), "b" to cards("x"), "c" to cards("x", "y"))
        val home = phoneHome(cards("f", "r", "h"), categories, rails, cards("r"), cards("r", "f"), emptyList())
        assertEquals(cards("h"), home.hero)
        assertEquals(listOf(cards("r"), cards("f"), cards("r", "x"), cards("y")), home.rows.map { it.groups })
    }

    @Test fun heroExcludesFirstTwoVisibleRailsAndOnlyCurrentProgrammesAppear() {
        val now = GuideEntry(now = GuideProgramme("Jornal"))
        val next = GuideEntry(next = GuideProgramme("Filme"))
        val live = LiveRow("a-false", "A", cards("h", "x", "y"), mapOf("h" to now, "x" to now, "y" to next), 1, "a")
        val home = phoneHome(cards("h"), categories,
            mapOf("a" to cards("h", "x"), "b" to cards("h", "z"), "c" to cards("z", "y")),
            emptyList(), emptyList(), listOf(live))
        assertEquals(listOf(cards("x"), cards("z"), cards("y")), home.rows.map { it.groups })
        assertEquals("a", home.rows.first().category)
        assertTrue(home.rows.first().live)
        assertEquals(mapOf("h" to now, "x" to now), home.guide)
    }

    @Test fun fallbackPrefersAnotherCategoryBeforeRepeatingAPersonalChoice() {
        val one = cards("a")
        fun home(rails: Map<String, List<ChannelGroup>>) =
            phoneHome(one, categories, rails, one, emptyList(), emptyList())
        assertEquals(cards("b"), home(mapOf("a" to one, "b" to cards("b"))).hero)
        assertEquals(one, home(mapOf("a" to one)).hero)
        assertEquals(one, home(mapOf("a" to one)).rows.single().groups)
        assertTrue(phoneHome(emptyList(), categories, emptyMap(), one, one, emptyList()).hero.isEmpty())
    }
}
