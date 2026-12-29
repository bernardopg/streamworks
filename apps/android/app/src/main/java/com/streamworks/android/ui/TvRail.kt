package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.*
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.*
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/** Só os comandos do controle. A seleção continua vindo do catálogo. */
internal enum class TvAction(val label: String, val icon: ImageVector) {
    HOME("Início", Icons.Filled.Home),
    LIVE("Ao vivo", Icons.Filled.LiveTv),
    MOVIES("Filmes", Icons.Filled.Movie),
    SERIES("Séries", Icons.Filled.VideoLibrary),
    FAVORITES("Favoritos", Icons.Filled.Favorite),
    SEARCH("Buscar", Icons.Filled.Search),
    SETTINGS("Configurações", Icons.Filled.Settings),
}

internal fun tvSelection(category: String?, library: HomeFocus?): TvAction = when {
    library == HomeFocus.FAVORITES -> TvAction.FAVORITES
    category != null || library == HomeFocus.LIVE -> TvAction.LIVE
    else -> TvAction.HOME
}

internal class TvRailFocus {
    val targets = TvAction.entries.associateWith { FocusRequester() }
    val content = FocusRequester()
    var last: FocusRequester? = null

    fun resumeContent() {
        if (runCatching { last?.requestFocus() }.getOrNull() != true) content.requestFocus()
    }
}

@Composable
internal fun Modifier.tvCatalogFocus(rail: TvRailFocus, selection: TvAction): Modifier {
    val memory = LocalFocusMemory.current
    return focusRequester(rail.content).focusProperties {
        // Só é saída depois de esgotar os vizinhos da fileira, inclusive os lazy.
        onExit = {
            if (requestedFocusDirection == FocusDirection.Left) {
                rail.last = memory?.last
                rail.targets.getValue(selection).requestFocus()
            }
        }
    }.focusGroup()
}

@Composable
internal fun TvRail(
    rail: TvRailFocus,
    selection: TvAction,
    active: Boolean,
    onSelect: (TvAction) -> Unit,
) {
    // Apenas entrar/sair altera a largura desta camada. Mover-se entre as
    // sete ações não invalida a composição nem mede o catálogo novamente.
    var expanded by remember { mutableStateOf(false) }
    BackHandler(active && expanded) { rail.resumeContent() }
    Column(
        Modifier.safeAreaPadding().readingGroup(-1f)
            .width(if (expanded) TV_RAIL_OPEN else TV_RAIL_ICON)
            .background(SW.Surface, RoundedCornerShape(Radius.Panel.dp))
            .onFocusChanged {
                expanded = it.hasFocus
            }
            .onPreviewKeyEvent {
                if (it.key != Key.DirectionRight) false else {
                    if (it.type == KeyEventType.KeyDown) rail.resumeContent()
                    true
                }
            }
            .focusGroup(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        for (action in TvAction.entries) {
            val current = action == selection
            Row(
                Modifier.fillMaxWidth().height(TV_RAIL_ICON)
                    // Os outros já estão sobre o fundo do trilho.
                    .then(if (current) Modifier.background(SW.Violet, RoundedCornerShape(Radius.Poster.dp)) else Modifier)
                    .testTag("rail-${action.name}")
                    .semantics { selected = current }
                    .focusRequester(rail.targets.getValue(action))
                    .focusHalo(Radius.Poster)
                    .clickable { onSelect(action) },
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(action.icon, if (expanded) null else action.label,
                    Modifier.width(TV_RAIL_ICON).size(22.dp), tint = SW.TextPrimary)
                if (expanded) Text(action.label, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium, maxLines = 1)
            }
        }
    }
}

@Composable
internal fun TvSettingsAction(label: String, onClick: () -> Unit) {
    Text(
        label, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium,
        modifier = Modifier.fillMaxWidth().focusHalo(Radius.Poster).clickable(onClick = onClick).padding(14.dp),
    )
}
