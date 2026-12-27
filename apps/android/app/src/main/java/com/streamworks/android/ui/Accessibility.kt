package com.streamworks.android.ui

import androidx.compose.foundation.layout.sizeIn
import androidx.compose.foundation.layout.wrapContentSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.isTraversalGroup
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.traversalIndex
import androidx.compose.ui.unit.dp

/** Não muda as dimensões das fileiras que o D-pad percorre na TV. */
@Composable
internal fun Modifier.phoneTarget(): Modifier =
    if (LocalFormFactor.current == FormFactor.TV) this else sizeIn(minWidth = 48.dp, minHeight = 48.dp)

/** [phoneTarget] para texto: sem isto a altura extra fica toda embaixo da linha. */
@Composable
internal fun Modifier.phoneTextTarget(): Modifier =
    if (LocalFormFactor.current == FormFactor.TV) this else phoneTarget().wrapContentSize()

@Composable
internal fun titleLines(normal: Int = 1): Int =
    if (LocalDensity.current.fontScale >= 1.3f) Int.MAX_VALUE else normal

/**
 * Tela coberta por outra (Cinema, ficha, player): sai da árvore do TalkBack,
 * que senão lia e ativava os botões escondidos atrás dela. O foco do D-pad é
 * outro mecanismo e não muda.
 */
internal fun Modifier.behindOverlay(covered: Boolean): Modifier =
    if (covered) clearAndSetSemantics { } else this

internal fun Modifier.readingGroup(order: Float = 0f): Modifier = semantics {
    isTraversalGroup = true
    traversalIndex = order
}
