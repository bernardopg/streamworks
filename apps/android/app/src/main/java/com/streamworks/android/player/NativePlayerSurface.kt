package com.streamworks.android.player

import android.graphics.Rect
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalView
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.Tracks
import androidx.media3.ui.compose.ContentFrame

/**
 * SurfaceView gerida pelo Media3 Compose, sem reconstruir PlayerView no PiP.
 * Os controles ficam em [com.streamworks.android.ui.PlayerControls], por cima.
 */
@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun NativePlayerSurface(player: Player, modifier: Modifier) {
    var playing by remember(player) { mutableStateOf(player.isPlaying) }
    var tracks by remember(player) { mutableStateOf(player.currentTracks) }
    val view = LocalView.current
    val keepAwake = playing && player.isCommandAvailable(Player.COMMAND_SET_VIDEO_SURFACE) &&
        tracks.groups.any { group -> group.type == C.TRACK_TYPE_VIDEO &&
            (0 until group.length).any { group.isTrackSelected(it) } }

    DisposableEffect(view, keepAwake) {
        val previous = view.keepScreenOn
        view.keepScreenOn = keepAwake
        onDispose { view.keepScreenOn = previous }
    }
    DisposableEffect(player) {
        val listener = object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) { playing = isPlaying }
            override fun onTracksChanged(value: Tracks) { tracks = value }
        }
        player.addListener(listener)
        playing = player.isPlaying
        tracks = player.currentTracks
        onDispose { player.removeListener(listener) }
    }
    Box(modifier.background(Color.Black).onGloballyPositioned {
        val bounds = it.boundsInWindow()
        PipState.sourceRect = Rect(
            bounds.left.toInt(), bounds.top.toInt(), bounds.right.toInt(), bounds.bottom.toInt(),
        )
    }) {
        if (player.isCommandAvailable(Player.COMMAND_SET_VIDEO_SURFACE)) {
            ContentFrame(player = player, modifier = Modifier.fillMaxSize())
        }
    }
}

internal fun playbackTime(milliseconds: Long): String {
    val seconds = milliseconds.coerceAtLeast(0) / 1000
    return if (seconds >= 3600) "%d:%02d:%02d".format(seconds / 3600, seconds / 60 % 60, seconds % 60)
    else "%d:%02d".format(seconds / 60, seconds % 60)
}
