package com.streamworks.android.data

import com.streamworks.android.catalog.Channel
import org.junit.Assert.*
import org.junit.Test

class UserPrefsTest {
    private val store = MemoryPreferences()
    private fun channel(id: Int) = Channel("$id", "Canal $id", "https://example.invalid/$id")

    @Test fun remoteDeduplicationAndLocalChangesSurviveRestart() {
        val prefs = UserPrefs(store)
        val future = System.currentTimeMillis() + 100_000
        val a = channel(1)
        prefs.adoptRemote(listOf(a, a), listOf(a, a) + (2..24).map(::channel), future)
        assertEquals(listOf(a), UserPrefs(store).favorites.value)
        assertEquals((1..20).map(::channel), UserPrefs(store).history.value)
        assertEquals(future, UserPrefs(store).updatedAt.value)
        prefs.toggleFavorite(a)
        assertFalse(UserPrefs(store).isFavorite(a.id))
        prefs.toggleFavorite(channel(2))
        prefs.pushHistory(channel(3), setOf(a.id))
        val next = UserPrefs(store)
        assertTrue(next.isFavorite("2"))
        assertEquals(listOf(channel(3), channel(2)) + (4..20).map(::channel), next.history.value)
        assertEquals(future + 3, next.updatedAt.value)
        next.clearHistory()
        assertTrue(UserPrefs(store).history.value.isEmpty())
    }

    @Test fun corruptPreferencesSearchLimitsAndBadSources() {
        store.values["favorites_v1"] = "{"
        store.values["search_v1"] = "?"
        val prefs = UserPrefs(store)
        assertTrue(prefs.favorites.value.isEmpty())
        assertTrue(prefs.searchHistory.value.isEmpty())
        repeat(15) { prefs.pushSearch("busca $it") }
        prefs.pushSearch(" Busca 10 ")
        prefs.pushSearch(" ")
        prefs.reportBadSource("")
        prefs.reportBadSource(channel(1).url)
        val next = UserPrefs(store)
        assertEquals(12, next.searchHistory.value.size)
        assertEquals("Busca 10", next.searchHistory.value.first())
        assertFalse("busca 10" in next.searchHistory.value)
        assertTrue(next.isReported(channel(1).url))
        assertEquals(setOf(channel(1).url), next.reportedUrls.value)
        next.clearSearchHistory()
        assertTrue(UserPrefs(store).searchHistory.value.isEmpty())
    }
}
