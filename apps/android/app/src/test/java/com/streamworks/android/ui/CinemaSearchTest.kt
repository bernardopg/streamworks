package com.streamworks.android.ui

import com.streamworks.android.data.VodPage
import com.streamworks.android.data.VodTitle
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.last
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import java.io.IOException
import java.util.concurrent.ConcurrentLinkedQueue

class CinemaSearchTest {
    @Test fun onlyLatestTermReachesBothSections() = runBlocking {
        val calls = ConcurrentLinkedQueue<String>()
        val caller = Thread.currentThread()
        val result = flowOf("local" to "a", "local" to "arena").cinemaSearch { _, kind, query ->
            assertNotSame(caller, Thread.currentThread())
            calls.add("$kind/$query")
            val title = VodTitle(kind, "Arena")
            VodPage(available = true, items = listOf(title, title))
        }.last()
        assertEquals(listOf("movies/arena", "series/arena"), calls.sorted())
        assertEquals("movies", result.movies.single().id)
        assertEquals("series", result.series.single().id)
        assertFalse(result.failed)
    }

    @Test fun failurePreservesOtherSectionAndStandaloneSkipsHttp() = runBlocking {
        val result = flowOf("local" to "arena").cinemaSearch { _, kind, _ ->
            if (kind == "series") throw IOException()
            VodPage(available = true, items = listOf(VodTitle("1", "Arena")))
        }.last()
        assertTrue(result.failed)
        assertEquals("Arena", result.movies.single().title)
        assertTrue(result.series.isEmpty())
        assertEquals(CinemaMatches("abc"), flowOf("" to "abc").cinemaSearch { _, _, _ ->
            throw AssertionError("consulta sem servidor")
        }.last())
    }
}
