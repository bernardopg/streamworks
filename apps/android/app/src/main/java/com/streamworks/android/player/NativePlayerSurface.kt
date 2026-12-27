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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.media3.common.Tracks
import androidx.media3.common.text.CueGroup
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
    // Falas da legenda ativa. A superfície do Media3 Compose não as desenha;
    // sem isto o botão de legendas ligava a faixa e nada aparecia.
    var cues by remember(player) { mutableStateOf(emptyList<String>()) }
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
            override fun onCues(cueGroup: CueGroup) { cues = cueLines(cueGroup) }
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
        if (cues.isNotEmpty()) SubtitleLines(cues, Modifier.align(Alignment.BottomCenter))
    }
}

/** Texto das falas, sem estilo: legenda de imagem (DVB, PGS) não tem texto e fica de fora. */
@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
internal fun cueLines(group: CueGroup): List<String> =
    group.cues.mapNotNull { cue -> cue.text?.toString()?.trim()?.takeIf { it.isNotEmpty() } }

@Composable
private fun SubtitleLines(lines: List<String>, modifier: Modifier) {
    // Proporcional à tela: legível a três metros na TV e sem tomar o celular.
    val height = LocalConfiguration.current.screenHeightDp
    val size = (height * 0.05f).coerceIn(15f, 34f) * CaptionSize.current(LocalContext.current).scale
    Text(
        lines.joinToString("\n"),
        color = Color.White,
        fontSize = size.sp,
        lineHeight = (size * 1.3f).sp,
        fontWeight = FontWeight.SemiBold,
        textAlign = TextAlign.Center,
        modifier = modifier
            .padding(start = 24.dp, end = 24.dp, bottom = (height * 0.1f).dp)
            .background(Color.Black.copy(alpha = 0.6f), RoundedCornerShape(8.dp))
            .padding(horizontal = 12.dp, vertical = 4.dp),
    )
}

internal fun playbackTime(milliseconds: Long): String {
    val seconds = milliseconds.coerceAtLeast(0) / 1000
    return if (seconds >= 3600) "%d:%02d:%02d".format(seconds / 3600, seconds / 60 % 60, seconds % 60)
    else "%d:%02d".format(seconds / 60, seconds % 60)
}
