package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Motion
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush

/**
 * Brilho diagonal animado — placeholder de carregamento (sem spinner cru).
 *
 * No tier `LOW` (caixa de 1 GB, GPU GLES 2) o placeholder é uma cor sólida: o
 * gradiente animado redesenhava cada cartão a cada quadro justamente enquanto
 * o catálogo carregava, o momento em que a CPU está mais ocupada (ATV-09).
 */
fun Modifier.shimmer(): Modifier = composed {
    if (!LocalDeviceProfile.current.richBackdrop) return@composed background(SW.Elevated)
    val transition = rememberInfiniteTransition(label = "shimmer")
    val x by transition.animateFloat(
        initialValue = -700f,
        targetValue = 1400f,
        animationSpec = infiniteRepeatable(
            animation = tween(Motion.ShimmerMs, easing = Motion.ShimmerEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerX",
    )
    val base = SW.Elevated
    val highlight = SW.ShimmerHighlight
    background(
        Brush.linearGradient(
            colors = listOf(base, highlight, base),
            start = Offset(x, 0f),
            end = Offset(x + 350f, 350f),
        ),
    )
}
