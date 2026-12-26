package com.streamworks.android.ui

import android.app.ActivityManager
import android.content.Context
import android.os.Build
import android.view.HapticFeedbackConstants
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.scale
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalView

enum class DeviceTier { LOW, MID, HIGH }

data class DeviceProfile(
    val tier: DeviceTier,
    val posterColumns: Int,
    val heroBlurRadius: Int,
    val richBackdrop: Boolean,
    val animationsScale: Float,
)

val LocalDeviceProfile = staticCompositionLocalOf {
    DeviceProfile(DeviceTier.MID, 1, 22, true, 1f)
}

fun resolveDeviceProfile(context: Context, widthDp: Int): DeviceProfile {
    val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
    val totalMemMb = runCatching {
        val mi = ActivityManager.MemoryInfo()
        am?.getMemoryInfo(mi)
        mi.totalMem / (1024 * 1024)
    }.getOrDefault(2048L)
    val lowRam = am?.isLowRamDevice == true
    val cores = Runtime.getRuntime().availableProcessors()

    val tier = when {
        lowRam || totalMemMb < 3072 || cores <= 4 -> DeviceTier.LOW
        totalMemMb >= 6144 && cores >= 8 -> DeviceTier.HIGH
        else -> DeviceTier.MID
    }

    val posterColumns = when {
        widthDp >= 1100 -> 5
        widthDp >= 840 -> 4
        widthDp >= 600 -> 3
        else -> 1
    }

    return when (tier) {
        DeviceTier.LOW -> DeviceProfile(tier, posterColumns, 0, richBackdrop = false, animationsScale = 0.7f)
        DeviceTier.MID -> DeviceProfile(tier, posterColumns, 24, richBackdrop = true, animationsScale = 1f)
        DeviceTier.HIGH -> DeviceProfile(tier, posterColumns, 36, richBackdrop = true, animationsScale = 1f)
    }
}

@Composable
fun rememberHaptics(): () -> Unit {
    val view = LocalView.current
    return remember(view) {
        {
            val const = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                HapticFeedbackConstants.CONFIRM
            } else {
                HapticFeedbackConstants.KEYBOARD_TAP
            }
            view.performHapticFeedback(const)
        }
    }
}

fun Modifier.pressableScale(
    interaction: MutableInteractionSource,
    pressed: Float = 0.955f,
): Modifier = composed {
    val isPressed by interaction.collectIsPressedAsState()
    val profile = LocalDeviceProfile.current
    val target = if (isPressed) pressed else 1f
    val animated by androidx.compose.animation.core.animateFloatAsState(
        targetValue = target,
        animationSpec = androidx.compose.animation.core.spring(
            dampingRatio = 0.55f,
            stiffness = 620f,
        ),
        label = "pressScale",
    )
    val s = 1f - (1f - animated) * profile.animationsScale
    scale(s)
}

/**
 * Contorno do item focado. No celular (teclado, acessibilidade) é um traço
 * violeta discreto; na TV é branco e grosso, porque o D-pad é o único jeito de
 * saber onde se está. `radius` deve ser o mesmo do `clip` do componente: o
 * `border` desenha por dentro dos limites e acompanha os cantos.
 */
fun Modifier.focusHalo(radius: Int = 14): Modifier = composed {
    val focused = remember { mutableStateOf(false) }
    val tv = LocalFormFactor.current == FormFactor.TV
    // Dentro de um OverlayFocusHost, o item lembra que foi o último focado,
    // para o foco voltar a ele quando a ficha ou o player fecharem.
    val memory = LocalFocusMemory.current
    val requester = remember { FocusRequester() }
    (if (memory != null) Modifier.focusRequester(requester) else Modifier)
        .onFocusChanged {
            focused.value = it.isFocused
            if (memory != null) {
                if (it.isFocused) {
                    memory.last = requester
                    memory.focused = requester
                } else if (memory.focused === requester) {
                    memory.focused = null
                }
            }
        }
        .then(
            if (tv) Modifier.drawWithCache {
                val stroke = 3.dp.toPx()
                val inset = stroke / 2
                val radiusPx = radius.dp.toPx()
                // O realce do `clickable` é retangular: sem o recorte, sobram
                // cantos cinza fora do contorno arredondado. Só o item com foco
                // paga por ele.
                val shape = androidx.compose.ui.graphics.Path().apply {
                    addRoundRect(
                        androidx.compose.ui.geometry.RoundRect(
                            0f, 0f, size.width, size.height,
                            androidx.compose.ui.geometry.CornerRadius(radiusPx),
                        ),
                    )
                }
                onDrawWithContent {
                    if (!focused.value) {
                        drawContent()
                        return@onDrawWithContent
                    }
                    clipPath(shape) { this@onDrawWithContent.drawContent() }
                    drawRoundRect(
                        color = androidx.compose.ui.graphics.Color.White,
                        topLeft = androidx.compose.ui.geometry.Offset(inset, inset),
                        size = androidx.compose.ui.geometry.Size(size.width - stroke, size.height - stroke),
                        cornerRadius = androidx.compose.ui.geometry.CornerRadius((radiusPx - inset).coerceAtLeast(0f)),
                        style = androidx.compose.ui.graphics.drawscope.Stroke(stroke),
                    )
                }
            } else if (focused.value) Modifier.border(1.5.dp, SW.VioletSoft, RoundedCornerShape(radius.dp))
            else Modifier,
        )
}

@Composable
internal fun Modifier.tvFocusHalo(radius: Int): Modifier =
    if (LocalFormFactor.current == FormFactor.TV) focusHalo(radius) else this

/**
 * Emite `PressInteraction` para `interaction` ao tocar, **sem** tornar o
 * componente focável nem clicável. Serve para contêineres que só precisam
 * saber se estão sendo tocados (pausar um carrossel): um
 * `clickable(indication = null) {}` vazio vira alvo de foco no D-pad, sem
 * destaque e sem ação.
 */
fun Modifier.pressTracking(interaction: MutableInteractionSource): Modifier =
    pointerInput(interaction) {
        detectTapGestures(
            onPress = { offset ->
                val press = PressInteraction.Press(offset)
                interaction.emit(press)
                val released = tryAwaitRelease()
                interaction.emit(if (released) PressInteraction.Release(press) else PressInteraction.Cancel(press))
            },
        )
    }
