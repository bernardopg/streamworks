package com.streamworks.android

import android.content.SharedPreferences
import com.streamworks.android.player.PlaybackProgress
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** O ponto é do título e sobrevive à troca da fonte que dá id a ele. */
class PlaybackProgressTest {
    private val stored = LinkedHashMap<String, Any>()
    private var clock = 1_000L
    private val progress = PlaybackProgress(MemoryPreferences(stored)) { clock }
    private val hour = 3_600_000L

    private fun save(vararg keys: String, position: Long, duration: Long = hour) {
        clock += 1_000
        progress.save(keys.toList(), position, duration)
    }

    @Test
    fun titleWithANewIdKeepsThePointOfTheSourceThatPlayed() {
        save("vod:a", "https://b.test/1.mp4", position = 600_000)
        assertEquals(600_000, progress.claim("vod:b", listOf("vod:b", "https://b.test/1.mp4")))
        // Adotado: a duração veio junto e barra o vídeo de aviso.
        save("vod:b", "https://aviso.test/1.mp4", position = 30_000, duration = 60_000)
        assertEquals(600_000, progress.read("vod:b"))
        assertEquals(0, progress.claim("vod:outro", listOf("https://x.test/1.mp4")))
    }

    @Test
    fun homeReadsFractionWithoutClaimingThePoint() {
        save("vod:a", position = hour / 4)
        assertEquals(.25f, progress.fraction("vod:b", listOf("vod:a")))
        assertEquals(0L, progress.read("vod:b"))
        save("vod:b", position = hour)
        assertEquals(null, progress.fraction("vod:b", listOf("vod:a")))
        save("vod:b", position = 6000, duration = 0)
        assertEquals(null, progress.fraction("vod:b", emptyList()))
    }

    @Test
    fun aWrongSavedDurationDoesNotLockTheTitle() {
        // Uma lista que juntava os episódios salvou 20 horas; o filme tem uma.
        save("vod:a", position = 600_000, duration = 20 * hour)
        save("vod:a", position = 700_000)
        assertEquals(700_000, progress.read("vod:a"))
    }

    @Test
    fun theMostRecentRecordWinsEvenWhenItIsZero() {
        save("vod:a", "https://a.test/1.mp4", position = 0)
        save("vod:b", "https://b.test/1.mp4", position = 900_000)
        val sources = listOf("https://a.test/1.mp4", "https://b.test/1.mp4")
        assertEquals(900_000, progress.claim("vod:a", sources))
        // Terminou o filme: o ponto antigo da outra fonte não volta.
        save("vod:a", "https://a.test/1.mp4", position = hour - 1_000)
        assertEquals(0, progress.claim("vod:a", sources))
    }

    @Test
    fun recordsWithoutDateFromOlderVersionsStillCount() {
        save("https://b.test/1.mp4", position = 700_000)
        stored.keys.filter { ':' in it }.forEach(stored::remove)
        assertEquals(700_000, progress.claim("vod:a", listOf("https://a.test/1.mp4", "https://b.test/1.mp4")))
        assertEquals(700_000, progress.read("vod:a"))
    }

    @Test
    fun historyIsLimitedAndDropsTheOldest() {
        repeat(400) { save("vod:$it", "https://a.test/$it.mp4", position = 600_000) }
        assertEquals(512, stored.keys.count { ':' !in it })
        assertEquals(512 * 3, stored.size)
        assertEquals(0, progress.read("vod:0"))
        assertEquals(600_000, progress.read("vod:399"))
        assertTrue(stored.keys.none { "test" in it })
    }
}

private class MemoryPreferences(private val values: MutableMap<String, Any>) : SharedPreferences, SharedPreferences.Editor {
    override fun getAll(): MutableMap<String, *> = LinkedHashMap(values)
    override fun contains(key: String) = key in values
    override fun getLong(key: String, defValue: Long) = values[key] as? Long ?: defValue
    override fun edit() = this
    override fun putLong(key: String, value: Long) = apply { values[key] = value }
    override fun remove(key: String) = apply { values.remove(key) }
    override fun commit() = true
    override fun apply() = Unit
    override fun clear() = apply { values.clear() }
    override fun getString(key: String, defValue: String?) = defValue
    override fun getStringSet(key: String, defValues: MutableSet<String>?) = defValues
    override fun getInt(key: String, defValue: Int) = defValue
    override fun getFloat(key: String, defValue: Float) = defValue
    override fun getBoolean(key: String, defValue: Boolean) = defValue
    override fun putString(key: String, value: String?) = error("só Long")
    override fun putStringSet(key: String, values: MutableSet<String>?) = error("só Long")
    override fun putInt(key: String, value: Int) = error("só Long")
    override fun putFloat(key: String, value: Float) = error("só Long")
    override fun putBoolean(key: String, value: Boolean) = error("só Long")
    override fun registerOnSharedPreferenceChangeListener(listener: SharedPreferences.OnSharedPreferenceChangeListener?) = Unit
    override fun unregisterOnSharedPreferenceChangeListener(listener: SharedPreferences.OnSharedPreferenceChangeListener?) = Unit
}
