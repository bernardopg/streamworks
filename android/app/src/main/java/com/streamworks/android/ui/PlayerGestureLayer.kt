package com.streamworks.android.ui

import android.app.Activity
import android.app.PictureInPictureParams
import android.content.Context
import android.media.AudioManager
import android.os.Build
import android.util.Rational
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Brightness6
import androidx.compose.material.icons.filled.Forward10
import androidx.compose.material.icons.filled.PictureInPictureAlt
import androidx.compose.material.icons.filled.Report
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.media3.exoplayer.ExoPlayer
import com.streamworks.android.player.PipState
import kotlinx.coroutines.delay
import kotlin.math.abs
import kotlin.math.roundToInt

@Composable
fun PlayerGestureLayer(
    player: ExoPlayer?,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val activity = context as? Activity
    val audio = remember(context) { context.getSystemService(Context.AUDIO_SERVICE) as AudioManager }
    val maxVolume = remember(audio) { audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1) }
    var hint by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(hint) {
        if (hint != null) {
            delay(900)
            hint = null
        }
    }

    Box(
        modifier
            .fillMaxSize()
            .pointerInput(player) {
                detectDragGestures { change, dragAmount ->
                    val p = player ?: return@detectDragGestures
                    val w = size.width.coerceAtLeast(1)
                    val h = size.height.coerceAtLeast(1)
                    val horizontal = abs(dragAmount.x) > abs(dragAmount.y)
                    if (horizontal) {
                        val deltaMs = (dragAmount.x / w * 90_000).toLong()
                        val next = (p.currentPosition + deltaMs).coerceAtLeast(0)
                        p.seekTo(next)
                        hint = if (deltaMs >= 0) "+${deltaMs / 1000}s" else "${deltaMs / 1000}s"
                    } else if (change.position.x > w / 2f) {
                        val current = audio.getStreamVolume(AudioManager.STREAM_MUSIC)
                        val delta = (-dragAmount.y / h * maxVolume).roundToInt()
                        val next = (current + delta).coerceIn(0, maxVolume)
                        audio.setStreamVolume(AudioManager.STREAM_MUSIC, next, 0)
                        hint = "Volume ${(next * 100 / maxVolume)}%"
                    } else {
                        val lp = activity?.window?.attributes ?: return@detectDragGestures
                        val current = if (lp.screenBrightness >= 0f) lp.screenBrightness else 0.5f
                        val next = (current + (-dragAmount.y / h)).coerceIn(0.05f, 1f)
                        lp.screenBrightness = next
                        activity.window.attributes = lp
                        hint = "Brilho ${(next * 100).roundToInt()}%"
                    }
                    change.consume()
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        hint?.let {
            Box(
                Modifier
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0xCC06060B), RoundedCornerShape(16.dp))
                    .padding(horizontal = 18.dp, vertical = 12.dp),
            ) {
                Text(it, color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge)
            }
        }
    }
}

fun createPipParams(autoEnter: Boolean = false): PictureInPictureParams {
    val builder = PictureInPictureParams.Builder()
        .setAspectRatio(Rational(16, 9))
    PipState.sourceRect?.let { builder.setSourceRectHint(it) }
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        builder.setAutoEnterEnabled(autoEnter)
    }
    return builder.build()
}

fun updatePipEligibility(activity: Activity?, eligible: Boolean) {
    if (activity == null) return
    activity.setPictureInPictureParams(createPipParams(autoEnter = eligible))
}

fun enterPip(activity: Activity?) {
    if (activity == null) return
    runCatching { activity.enterPictureInPictureMode(createPipParams()) }
}

@Composable
fun PlayerActionPill(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    tint: androidx.compose.ui.graphics.Color = SW.TextSecondary,
    onClick: () -> Unit,
) {
    val haptic = rememberHaptics()
    androidx.compose.foundation.layout.Box(
        Modifier
            .size(42.dp)
            .clip(androidx.compose.foundation.shape.CircleShape)
            .glassSurface(21)
            .clickable { haptic(); onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = label, tint = tint, modifier = Modifier.size(19.dp))
    }
}

object PlayerActionIcons {
    val pip = Icons.Filled.PictureInPictureAlt
    val report = Icons.Filled.Report
    val brightness = Icons.Filled.Brightness6
    val seek = Icons.Filled.Forward10
}
