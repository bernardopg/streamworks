package com.streamworks.android.ui.theme

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.ui.unit.dp

/** Espaços entre itens e recuos. Medidas de arte e espessuras têm outra escala. */
object Space {
    val dp4 = 4.dp
    val dp8 = 8.dp
    val dp12 = 12.dp
    val dp16 = 16.dp
    val dp20 = 20.dp
    val dp24 = 24.dp
    val dp32 = 32.dp
    val dp48 = 48.dp
    val dp56 = 56.dp
}

/** Em dp inteiros para compartilhar o mesmo raio com focusHalo e glassSurface. */
object Radius {
    const val Badge = 6
    const val Small = 8
    const val Chip = 10
    const val Poster = 12
    const val Card = 14
    const val Panel = 16
    const val Sheet = 18
}

object Motion {
    const val ImageFadeMs = 160
    const val ShimmerMs = 1300
    const val HeroMs = 5200L
    const val TvHeroMs = 7000L
    val ShimmerEasing = FastOutSlowInEasing
    const val PressDamping = 0.55f
    const val PressStiffness = 620f
}
