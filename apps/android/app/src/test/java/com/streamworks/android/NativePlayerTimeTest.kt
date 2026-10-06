package com.streamworks.android

import com.streamworks.android.player.playbackTime
import org.junit.Assert.assertEquals
import org.junit.Test

class NativePlayerTimeTest {
    @Test
    fun formatsLiveAndVodTimesWithoutNegativeCounters() {
        assertEquals("0:00", playbackTime(-1))
        assertEquals("0:00", playbackTime(0))
        assertEquals("2:05", playbackTime(125000))
        assertEquals("1:00:01", playbackTime(3601000))
    }
}
