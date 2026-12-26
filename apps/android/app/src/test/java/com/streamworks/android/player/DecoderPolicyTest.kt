package com.streamworks.android.player

import org.junit.Assert.assertEquals
import org.junit.Test

class DecoderPolicyTest {
    @Test fun hardwareBeforeSoftwareExceptGoldfish() {
        val codecs = listOf("c2.goldfish.avc", "soft", "hw2", "hw1")
        assertEquals(listOf("hw2", "hw1", "soft", "c2.goldfish.avc"),
            codecs.sortedBy { decoderPriority(it, it != "soft", true) })
        assertEquals(1, decoderPriority("hw", true, false))
    }

    @Test fun landscapeBoundDoesNotDependOnLaunchOrientation() {
        assertEquals(1280 to 720, videoBounds(1280, 720))
        assertEquals(1920 to 1080, videoBounds(1080, 1920))
    }

    @Test fun onlyLowReducesStreamingWindow() {
        assertEquals(15_000 to 30_000, streamingWindow(true))
        assertEquals(null, streamingWindow(false))
    }
}
