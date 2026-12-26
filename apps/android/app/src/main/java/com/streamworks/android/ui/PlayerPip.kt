package com.streamworks.android.ui

import android.app.Activity
import android.app.PictureInPictureParams
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.util.Rational
import androidx.annotation.RequiresApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Report
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import com.streamworks.android.player.PipState

// PiP com parâmetros só existe a partir do Android 8 (API 26). No Android 7.x
// (minSdk 24) o player apenas pausa ao sair; as funções abaixo viram no-op.
@RequiresApi(Build.VERSION_CODES.O)
fun createPipParams(autoEnter: Boolean = false): PictureInPictureParams {
    val builder = PictureInPictureParams.Builder()
        .setAspectRatio(Rational(16, 9))
    PipState.sourceRect?.let { builder.setSourceRectHint(it) }
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        builder.setAutoEnterEnabled(autoEnter)
    }
    return builder.build()
}

/**
 * PiP existe a partir do Android 8 (API 26) e só onde o aparelho declara
 * `FEATURE_PICTURE_IN_PICTURE` (várias TVs e caixas não declaram). Fora disso
 * o botão de PiP não aparece: no Android 7 ele não fazia nada.
 */
fun isPipSupported(sdkInt: Int, hasPipFeature: Boolean): Boolean =
    sdkInt >= Build.VERSION_CODES.O && hasPipFeature

fun isPipSupported(context: Context): Boolean =
    isPipSupported(
        Build.VERSION.SDK_INT,
        context.packageManager.hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE),
    )

fun updatePipEligibility(activity: Activity?, eligible: Boolean) {
    if (activity == null || Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    activity.setPictureInPictureParams(createPipParams(autoEnter = eligible))
}

fun enterPip(activity: Activity?) {
    if (activity == null || Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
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
            .size(48.dp)
            .clip(androidx.compose.foundation.shape.CircleShape)
            .glassSurface(24).tvFocusHalo(24)
            .clickable { haptic(); onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = label, tint = tint, modifier = Modifier.size(19.dp))
    }
}

object PlayerActionIcons {
    val report = Icons.Filled.Report
}
