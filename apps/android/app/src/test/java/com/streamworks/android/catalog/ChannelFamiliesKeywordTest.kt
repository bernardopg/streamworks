package com.streamworks.android.catalog

import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ChannelFamiliesKeywordTest {
    /** Mesmos casos de `tests/test_channel_families.py`: as duas pontas precisam concordar. */
    @Test fun followsTheServerRule() {
        assertTrue(ChannelFamilies.keywordMatches("sport", "fox sports 2"))
        assertFalse(ChannelFamilies.keywordMatches("sport", "esportes"))
        assertTrue(ChannelFamilies.keywordMatches("esporte", "esportes"))
        assertTrue(ChannelFamilies.keywordMatches("rt", "rt documentary"))
        assertFalse(ChannelFamilies.keywordMatches("rt", "rtp 1"))
        assertTrue(ChannelFamilies.keywordMatches("premiere", "premiere 4", "premiere"))
        assertFalse(ChannelFamilies.keywordMatches("premiere", "golden premiere", ""))
        assertFalse(ChannelFamilies.keywordMatches("espn", "espn radio", ""))
        assertFalse(ChannelFamilies.keywordMatches("", "qualquer"))
    }

    /** A busca direta substituiu esta regex; o alfabeto curto força bordas e repetições. */
    @Test fun agreesWithTheRegexItReplaced() {
        val random = Random(27)
        val letters = "ab1 é-"
        fun text(max: Int) = String(CharArray(random.nextInt(1, max + 1)) { letters.random(random) })
        repeat(50_000) {
            val word = text(4)
            val text = text(12)
            val end = if (word.length <= 2) "(?![a-z])" else ""
            val expected = Regex("(?<![a-z0-9])" + Regex.escape(word) + end).containsMatchIn(text)
            assertEquals("'$word' em '$text'", expected, ChannelFamilies.keywordMatches(word, text))
        }
    }
}
