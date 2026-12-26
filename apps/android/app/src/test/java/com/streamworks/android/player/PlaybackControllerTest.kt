package com.streamworks.android.player

import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import java.lang.reflect.Proxy
import org.junit.Assert.*
import org.junit.Test

class PlaybackControllerTest {
    private val actions = mutableListOf<String>()

    private fun player(name: String, seek: Boolean = true): Player =
        Proxy.newProxyInstance(Player::class.java.classLoader, arrayOf(Player::class.java)) { _, method, args ->
            when (method.name) {
                "isCommandAvailable" -> seek && args!![0] == Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM
                "seekTo", "setPlayWhenReady" -> actions.add("$name ${method.name} ${args!!.single()}")
                "prepare", "seekToDefaultPosition", "release" -> actions.add("$name ${method.name}")
                else -> error(method.name)
            }
        } as Player

    @Test fun resumesOnlyOnSeekableTargetAndKeepsPause() {
        val local = player("local")
        val cast = player("cast", seek = false)
        resumeOnTarget(cast, 1800, false)
        resumeOnTarget(local, 1800, true)
        releasePlayers(cast, local)
        assertEquals(listOf(
            "cast prepare", "cast setPlayWhenReady false",
            "local prepare", "local seekTo 1800", "local setPlayWhenReady true",
            "cast release", "local release",
        ), actions)
    }

    @Test fun fallsBackToLiveEdgeOnlyForExpiredWindow() {
        val local = player("local")
        assertFalse(recoverLiveWindow(local, PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED))
        assertTrue(actions.isEmpty())
        assertTrue(recoverLiveWindow(local, PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW))
        releasePlayers(null, local)
        assertEquals(listOf("local seekToDefaultPosition", "local prepare", "local release"), actions)
    }
}
