package com.streamworks.android.catalog

import org.junit.Assert.assertEquals
import org.junit.Test

class GroupNameTest {
    @Test fun publishedCodeBecomesTheNameTheServerShows() {
        assertEquals("Notícias", group("noticias").groupName)
        assertEquals("TV Aberta", group("abertos").groupName)
        assertEquals("Séries", groupName("series"))
    }

    @Test fun otherGroupsKeepTheirText() {
        assertEquals("Lutas ao vivo", group("Lutas ao vivo").groupName)
        assertEquals("", group("").groupName)
    }

    private fun group(name: String): ChannelGroup {
        val source = ChannelVariant(id = "a", title = "Canal", url = "https://a.example/live.m3u8")
        return ChannelGroup(key = "CANAL", display_name = "Canal", brand = "CANAL", group = name, primary = source, variants = listOf(source))
    }
}
