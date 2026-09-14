package com.streamworks.android

import com.streamworks.android.ui.orderedLogoCandidates
import org.junit.Assert.assertEquals
import org.junit.Test

class ChannelLogoTest {
    @Test
    fun `logos alternativas sao filtradas e deduplicadas na ordem`() {
        assertEquals(
            listOf("https://cdn.test/primary.png", "http://cdn.test/fallback.png"),
            orderedLogoCandidates(
                "https://cdn.test/primary.png",
                listOf(
                    "",
                    "javascript:alert(1)",
                    "https://cdn.test/primary.png",
                    "http://cdn.test/fallback.png",
                ),
            ),
        )
    }
}
