package com.streamworks.android.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AddonPreferencesTest {
    @Test
    fun audioPreferenceKeepsOnlyKnownValues() {
        val prefs = AddonPreferences(MemoryPreferences())
        assertEquals("", prefs.audio)
        prefs.audio = "dub"
        assertEquals("dub", prefs.audio)
        prefs.audio = "xx"
        assertEquals("", prefs.audio)
        assertEquals(listOf("Indiferente", "Dublado", "Legendado"), AddonPreferences.AUDIO_CHOICES.map(::audioPreferenceLabel))
    }

    @Test
    fun bingeGroupIsRememberedPerSeriesWithALimit() {
        val memory = MemoryPreferences()
        val prefs = AddonPreferences(memory)
        assertEquals("", prefs.bingeGroup("sx1"))
        prefs.rememberBingeGroup("sx1", "rel-a", now = 1)
        prefs.rememberBingeGroup("sx1", "rel-b", now = 2)
        prefs.rememberBingeGroup("", "x", now = 3)
        prefs.rememberBingeGroup("sx2", "", now = 3)
        assertEquals("rel-b", prefs.bingeGroup("sx1"))
        assertEquals("", prefs.bingeGroup("sx2"))
        for (index in 0 until 120) prefs.rememberBingeGroup("s$index", "g", now = 10L + index)
        assertEquals("", prefs.bingeGroup("sx1"))
        assertEquals("g", prefs.bingeGroup("s119"))
        assertEquals(AddonPreferences.MAX_SERIES, memory.values.keys.count { it.startsWith("binge:") })
    }

    @Test
    fun captionButtonCyclesFromThePreferredLanguageAndTurnsOff() {
        val languages = listOf("pt", "en", "es")
        val prefs = AddonPreferences(MemoryPreferences())
        prefs.subtitleLanguage = "en"
        val start = captionStart(languages, prefs.subtitleLanguage)
        assertEquals(1, start)
        val seen = mutableListOf<Int?>()
        var current: Int? = null
        repeat(5) { current = nextCaption(languages.size, current, start); seen += current }
        // en, es, pt e desliga; depois recomeça.
        assertEquals(listOf(1, 2, 0, null, 1), seen)
        assertEquals(0, captionStart(languages, "fr"))
        assertEquals(0, captionStart(languages, ""))
        assertEquals(listOf<Int?>(0, null), listOf(nextCaption(1, null, 0), nextCaption(1, 0, 0)))
        assertNull(nextCaption(0, null, 0))
    }
}
