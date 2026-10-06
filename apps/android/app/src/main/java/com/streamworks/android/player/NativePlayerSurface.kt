package com.streamworks.android.player

import android.graphics.Rect
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.unit.dp
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.ui.compose.ContentFrame
import kotlinx.coroutines.delay
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner

/** SurfaceView gerida pelo Media3 Compose, sem reconstruir PlayerView no PiP. */
@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun NativePlayerSurface(player: Player, modifier: Modifier, showController: Boolean) {
    var playing by remember(player) { mutableStateOf(player.isPlaying) }
    var position by remember(player) { mutableLongStateOf(0) }
    var duration by remember(player) { mutableLongStateOf(0) }
    var seeking by remember(player) { mutableStateOf(false) }
    var seekValue by remember(player) { mutableFloatStateOf(0f) }
    var tracks by remember(player) { mutableStateOf(player.currentTracks) }
    val view = LocalView.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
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
    LaunchedEffect(player, showController, lifecycle) {
        // Sem polling da posição no PiP ou enquanto a atividade está parada.
        if (showController) lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                position = player.currentPosition.coerceAtLeast(0)
                duration = player.duration.coerceAtLeast(0)
                delay(500)
            }
        }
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
        if (showController) Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                .background(Color.Black.copy(alpha = 0.70f))
                .padding(horizontal = 12.dp, vertical = 6.dp),
        ) {
            if (duration > 0 && player.isCommandAvailable(Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM)) {
                Slider(
                    value = if (seeking) seekValue else (position.toFloat() / duration).coerceIn(0f, 1f),
                    onValueChange = { seeking = true; seekValue = it },
                    onValueChangeFinished = {
                        player.seekTo((seekValue * duration).toLong())
                        seeking = false
                    },
                )
            }
            // Quebra de linha evita recortar comandos com fonte ampliada em telefone.
            FlowRow(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Button(
                    onClick = {
                        if (playing) player.pause() else {
                            if (player.playbackState == Player.STATE_ENDED &&
                                player.isCommandAvailable(Player.COMMAND_SEEK_TO_DEFAULT_POSITION)) {
                                player.seekToDefaultPosition()
                            }
                            if (player.playbackState == Player.STATE_IDLE &&
                                player.isCommandAvailable(Player.COMMAND_PREPARE)) player.prepare()
                            player.play()
                        }
                    },
                    enabled = player.isCommandAvailable(Player.COMMAND_PLAY_PAUSE),
                ) { Text(if (playing) "Pausar" else "Reproduzir") }
                NativeTrackMenu(player, tracks)
                Text(
                    if (duration > 0) "${playbackTime(position)} / ${playbackTime(duration)}" else "Ao vivo",
                    modifier = Modifier.padding(vertical = 12.dp), color = Color.White,
                )
            }
        }
    }
}

@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
private fun NativeTrackMenu(player: Player, tracks: Tracks) {
    val selectable = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO || it.type == C.TRACK_TYPE_TEXT }
    var expanded by remember(player) { mutableStateOf(false) }
    if (selectable.isEmpty() || !player.isCommandAvailable(Player.COMMAND_SET_TRACK_SELECTION_PARAMETERS)) return
    Box {
        Button(onClick = { expanded = true }) { Text("Faixas") }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            selectable.forEach { group ->
                (0 until group.length).filter { group.isTrackSupported(it) }.forEach { index ->
                    val format = group.getTrackFormat(index)
                    val kind = if (group.type == C.TRACK_TYPE_AUDIO) "Áudio" else "Legenda"
                    DropdownMenuItem(
                        text = { Text("$kind: ${format.label ?: format.language ?: "Faixa ${index + 1}"}") },
                        onClick = {
                            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                .setTrackTypeDisabled(group.type, false)
                                .setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, listOf(index)))
                                .build()
                            expanded = false
                        },
                    )
                }
            }
            DropdownMenuItem(text = { Text("Sem legendas") }, onClick = {
                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
                expanded = false
            })
        }
    }
}

internal fun playbackTime(milliseconds: Long): String {
    val seconds = milliseconds.coerceAtLeast(0) / 1000
    return if (seconds >= 3600) "%d:%02d:%02d".format(seconds / 3600, seconds / 60 % 60, seconds % 60)
    else "%d:%02d".format(seconds / 60, seconds % 60)
}
