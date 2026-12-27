package com.streamworks.android.player

import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import java.lang.reflect.Proxy
import org.junit.Assert.*
import org.junit.Test

class PlaybackControllerTest {
    private val actions = mutableListOf<String>()

    private fun player(name: String): Player =
        Proxy.newProxyInstance(Player::class.java.classLoader, arrayOf(Player::class.java)) { _, method, _ ->
            when (method.name) {
                "prepare", "seekToDefaultPosition", "release" -> actions.add("$name ${method.name}")
                else -> error(method.name)
            }
        } as Player

    @Test fun releasesBothPlayers() {
        releasePlayers(player("cast"), player("local"))
        assertEquals(listOf("cast release", "local release"), actions)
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
