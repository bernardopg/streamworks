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

    private fun remote(updatedAt: Long, favorites: List<Int>, history: List<Int> = emptyList()) =
        RemotePreferences(updatedAt, favorites.map(::channel), history.map(::channel), kotlinx.serialization.json.JsonObject(emptyMap()))
    private fun UserPrefs.ids() = favorites.value.map { it.id.toInt() }

    @Test fun serverFavoritesJoinWhatChangedHere() {
        val prefs = UserPrefs(store)
        prefs.mergeRemote("a", remote(100, listOf(1, 2)))
        assertEquals("nada mudou aqui: adota sem publicar de volta", listOf(1, 2) to 100L, prefs.ids() to prefs.updatedAt.value)
        prefs.toggleFavorite(channel(2))
        prefs.toggleFavorite(channel(3))
        val stamp = prefs.updatedAt.value

        // 1 saiu e 4 entrou por outro aparelho. A lista lida sobrevive ao reinício.
        val next = UserPrefs(store)
        next.mergeRemote("a", remote(200, listOf(4, 2), listOf(9)))
        assertEquals(listOf(3, 4), next.ids())
        assertEquals("já à frente: a marca não anda a cada tentativa", stamp, next.updatedAt.value)
        assertTrue("os recentes daqui são os mais novos", next.history.value.isEmpty())

        // O envio guardou [3, 4]; o que muda depois é relativo a ele.
        next.favoritesSaved("a", next.favorites.value)
        next.mergeRemote("a", remote(stamp + 50, listOf(4), listOf(9)))
        assertEquals(listOf(4), UserPrefs(store).ids())
        assertEquals(listOf("9"), UserPrefs(store).history.value.map { it.id })
        assertEquals(stamp + 50, UserPrefs(store).updatedAt.value)
    }

    @Test fun nothingIsARemovalWithoutHavingReadThatServer() {
        val prefs = UserPrefs(store)
        prefs.mergeRemote("a", remote(100, listOf(1, 2)))
        val future = System.currentTimeMillis() + 100_000
        prefs.mergeRemote("b", remote(future, listOf(3)))
        assertEquals(listOf(1, 2, 3), prefs.ids())
        assertEquals("há o que enviar", future + 1, prefs.updatedAt.value)
        prefs.favoritesSaved("b", prefs.favorites.value)
        prefs.mergeRemote("b", remote(0, emptyList()))
        assertEquals("servidor sem documento não desmarca nada", listOf(1, 2, 3), prefs.ids())
        // A regra antiga troca a lista e esquece o que tinha sido lido.
        prefs.mergeRemote("b", remote(future + 1, listOf(1, 2, 3)))
        prefs.adoptRemote(listOf(channel(1)), emptyList(), future + 2)
        prefs.mergeRemote("b", remote(future + 2, listOf(2)))
        assertEquals(listOf(1, 2), prefs.ids())
    }

    @Test fun theLimitKeepsWhatTheServerAlreadyHas() {
        val prefs = UserPrefs(store)
        prefs.toggleFavorite(channel(9_999))
        val full = (1..PreferencesDocument.MAX_FAVORITES).toList()
        val future = System.currentTimeMillis() + 100_000
        prefs.mergeRemote("a", remote(future, full))
        assertEquals(full, prefs.ids())
        assertEquals("nada a enviar", future, prefs.updatedAt.value)

        // O que o app não lê também ocupa lugar: o novo não pode empurrar um já gravado.
        val almost = full.drop(1)
        val next = UserPrefs(MemoryPreferences()).apply { toggleFavorite(channel(9_999)) }
        next.mergeRemote("a", remote(future, almost).copy(unread = 1))
        assertEquals(almost, next.ids())
    }

    @Test fun aLostAnswerDoesNotBringBackWhatWasRemovedHere() {
        val prefs = UserPrefs(store)
        prefs.mergeRemote("a", remote(100, emptyList()))
        prefs.toggleFavorite(channel(1))
        prefs.toggleFavorite(channel(2))
        prefs.favoritesSending("a", prefs.favorites.value)
        // O servidor gravou e a resposta se perdeu; a pessoa desmarca o 1.
        prefs.toggleFavorite(channel(1))
        val next = UserPrefs(store)
        next.mergeRemote("a", remote(200, listOf(2, 1)))
        assertEquals(listOf(2), next.ids())
        // Se o envio não chegou, o que ele levava continua por enviar.
        next.favoritesSending("a", next.favorites.value)
        next.mergeRemote("a", remote(300, emptyList()))
        assertEquals("sem o 2 no servidor, a lista lida diz que ele saiu lá", emptyList<Int>(), next.ids())
        next.toggleFavorite(channel(3))
        next.favoritesSending("a", next.favorites.value)
        next.mergeRemote("a", remote(400, emptyList()))
        assertEquals(listOf(3), next.ids())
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
