package com.streamworks.android.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TouchNavigationTest {
    @Test fun overlaysAndShortcutsResolveToTheirSection() {
        assertEquals(TouchSection.HOME, touchSection(null, null, false, null))
        assertEquals(TouchSection.LIVE, touchSection("sports", null, false, null))
        assertEquals(TouchSection.LIVE, touchSection(null, HomeFocus.LIVE, false, null))
        for (focus in listOf(HomeFocus.RECENTS, HomeFocus.FAVORITES)) {
            assertEquals(TouchSection.LIBRARY, touchSection(null, focus, false, null))
            assertEquals(TouchSection.SEARCH, touchSection(null, focus, true, null))
        }
        for (remote in listOf("series", "cinema")) {
            assertEquals(TouchSection.CINEMA, touchSection("sports", null, true, remote))
        }
    }

    @Test fun backExitsOnlyAtHome() {
        assertNull(TouchSection.HOME.backDestination())
        for (section in TouchSection.entries - TouchSection.HOME) {
            assertEquals(TouchSection.HOME, section.backDestination())
        }
    }
}
