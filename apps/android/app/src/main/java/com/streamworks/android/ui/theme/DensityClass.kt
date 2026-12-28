package com.streamworks.android.ui.theme

import androidx.compose.runtime.staticCompositionLocalOf
import com.streamworks.android.ui.FormFactor

/** Largura disponível antes da escala 10-foot. A TV mantém o D-pad até em janela estreita. */
enum class DensityClass { COMPACT, MEDIUM, TV }

val LocalDensityClass = staticCompositionLocalOf { DensityClass.COMPACT }

internal fun densityClassFor(widthDp: Int, formFactor: FormFactor): DensityClass = when {
    formFactor == FormFactor.TV -> DensityClass.TV
    widthDp >= 600 -> DensityClass.MEDIUM
    else -> DensityClass.COMPACT
}
