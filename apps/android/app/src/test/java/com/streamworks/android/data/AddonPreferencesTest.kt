package com.streamworks.android.data

import android.content.SharedPreferences
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** SharedPreferences em memória: o teste de JVM não tem o do Android. */
private class MemoryPreferences : SharedPreferences {
    val values = linkedMapOf<String, Any?>()
    override fun getAll(): MutableMap<String, *> = values.toMutableMap()
    override fun getString(key: String, defValue: String?) = values[key] as? String ?: defValue
    override fun getStringSet(key: String, defValues: MutableSet<String>?) = defValues
    override fun getInt(key: String, defValue: Int) = values[key] as? Int ?: defValue
    override fun getLong(key: String, defValue: Long) = values[key] as? Long ?: defValue
    override fun getFloat(key: String, defValue: Float) = values[key] as? Float ?: defValue
    override fun getBoolean(key: String, defValue: Boolean) = values[key] as? Boolean ?: defValue
    override fun contains(key: String) = key in values
    override fun registerOnSharedPreferenceChangeListener(listener: SharedPreferences.OnSharedPreferenceChangeListener?) = Unit
    override fun unregisterOnSharedPreferenceChangeListener(listener: SharedPreferences.OnSharedPreferenceChangeListener?) = Unit
    override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor {
        val pending = linkedMapOf<String, Any?>()
        val removed = mutableSetOf<String>()
        override fun putString(key: String, value: String?) = apply { pending[key] = value }
        override fun putStringSet(key: String, values: MutableSet<String>?) = apply { pending[key] = values }
        override fun putInt(key: String, value: Int) = apply { pending[key] = value }
        override fun putLong(key: String, value: Long) = apply { pending[key] = value }
        override fun putFloat(key: String, value: Float) = apply { pending[key] = value }
        override fun putBoolean(key: String, value: Boolean) = apply { pending[key] = value }
        override fun remove(key: String) = apply { removed += key }
        override fun clear() = apply { removed += values.keys }
        override fun commit(): Boolean { apply(); return true }
        override fun apply() { removed.forEach(values::remove); values.putAll(pending) }
    }
}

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
