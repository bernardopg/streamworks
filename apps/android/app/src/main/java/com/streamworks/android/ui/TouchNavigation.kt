package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.streamworks.android.data.VodTitle

internal enum class TouchSection(val action: TvAction, val label: String = action.label) {
    HOME(TvAction.HOME),
    LIVE(TvAction.LIVE),
    CINEMA(TvAction.MOVIES, "Cinema"),
    LIBRARY(TvAction.FAVORITES, "Minha lista"),
    SEARCH(TvAction.SEARCH),
}

internal fun touchSection(category: String?, focus: HomeFocus?, search: Boolean, remote: String?) = when {
    remote == "cinema" || remote == "series" -> TouchSection.CINEMA
    search -> TouchSection.SEARCH
    category != null || focus == HomeFocus.LIVE -> TouchSection.LIVE
    focus == HomeFocus.FAVORITES || focus == HomeFocus.RECENTS -> TouchSection.LIBRARY
    else -> TouchSection.HOME
}

// As camadas (ficha, player, configurações) tratam o voltar antes da seção.
internal fun TouchSection.backDestination(): TouchSection? = TouchSection.HOME.takeUnless { this == it }

@Composable
internal fun TouchFrame(
    section: TouchSection,
    visible: Boolean,
    navigate: (TouchSection) -> Unit,
    content: @Composable () -> Unit,
) {
    val rail = LocalConfiguration.current.smallestScreenWidthDp >= 600
    val show = visible && WindowInsets.ime.getBottom(LocalDensity.current) == 0
    // A árvore do conteúdo permanece no mesmo lugar quando aparece o teclado.
    val safe = when {
        !show -> Modifier
        section == TouchSection.HOME -> Modifier.windowInsetsPadding(
            WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom),
        )
        else -> Modifier.safeAreaPadding()
    }
    Row(Modifier.fillMaxSize().then(safe)) {
        if (show && rail) {
            Column(
                Modifier.width(104.dp).fillMaxHeight().background(SW.Ink).statusBarsPadding()
                    .selectableGroup().verticalScroll(rememberScrollState()).padding(vertical = Space.dp12),
                verticalArrangement = Arrangement.spacedBy(Space.dp8),
            ) {
                TouchSection.entries.forEach { Tab(it, section, Modifier.fillMaxWidth(), navigate) }
            }
        }
        Column(Modifier.weight(1f)) {
            Box(Modifier.weight(1f).fillMaxWidth()) { content() }
            if (show && !rail) {
                Row(
                    Modifier.fillMaxWidth().background(SW.Ink).selectableGroup()
                        .height(IntrinsicSize.Min),
                ) {
                    TouchSection.entries.forEach { Tab(it, section, Modifier.weight(1f).fillMaxHeight(), navigate) }
                }
            }
        }
    }
}

@Composable
private fun Tab(item: TouchSection, section: TouchSection, modifier: Modifier, navigate: (TouchSection) -> Unit) {
    val selected = item == section
    Column(
        modifier.sizeIn(minWidth = 48.dp, minHeight = 56.dp).testTag("nav-${item.label}")
            .focusHalo(Radius.Card)
            .selectable(selected, role = Role.Tab) { navigate(item) }
            .padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Box(
            Modifier.size(48.dp, 28.dp)
                .then(if (selected) Modifier.background(SW.VioletDeep, RoundedCornerShape(Radius.Panel.dp)) else Modifier),
            contentAlignment = Alignment.Center,
        ) {
            Icon(item.action.icon, null, tint = if (selected) SW.TextPrimary else SW.TextSecondary, modifier = Modifier.size(20.dp))
        }
        Text(item.label, color = if (selected) SW.VioletSoft else SW.TextSecondary,
            style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center)
    }
}

/** As listas sobrevivem à saída da composição, inclusive quando se abre o Cinema. */
internal class TouchNavigation(private val vm: CatalogViewModel) {
    val lists = TouchSection.entries.associateWith { LazyListState() }
    val posters = LazyGridState()
    val episodes = LazyGridState()
    var showingEpisodes by mutableStateOf(false)
    val detailState = mutableStateOf<VodTitle?>(null)
    val detail by detailState
    var settings by mutableStateOf(false)
    private var category: String? = null
    private var subsection: String? = null

    private var filter: Triple<String, String, String>? = null

    fun posterFilter(kind: String, query: String, section: String) {
        val next = Triple(kind, query, section)
        if (filter != next) posters.requestScrollToItem(0)
        filter = next
    }

    // Ao desmontar uma LazyColumn o Compose pode medir a lista com o conteúdo
    // curto da seção seguinte. Capture a posição antes de trocar o catálogo.
    private val positions = mutableMapOf<TouchSection, Pair<Int, Int>>()

    suspend fun restore(section: TouchSection) {
        val (index, offset) = positions.remove(section) ?: return
        lists.getValue(section).scrollToItem(index, offset)
    }

    fun reset(section: TouchSection) {
        positions.remove(section)
        lists.getValue(section).requestScrollToItem(0)
    }

    fun select(current: TouchSection, target: TouchSection) {
        if (current == target) {
            when {
                current != TouchSection.CINEMA -> reset(current)
                showingEpisodes -> episodes.requestScrollToItem(0)
                else -> posters.requestScrollToItem(0)
            }
            return
        }
        if (current != TouchSection.CINEMA) {
            val list = lists.getValue(current)
            positions[current] = list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset
        }
        if (current == TouchSection.LIVE) {
            category = vm.selectedCategory.value
            subsection = vm.selectedSection.value
        }
        vm.closeRemote()
        if (vm.searchOpen.value) vm.hideSearch()
        when (target) {
            TouchSection.HOME -> vm.selectCategory(null)
            TouchSection.LIVE -> {
                if (category == null) vm.showLive() else vm.selectCategory(category)
                vm.selectSection(subsection)
            }
            TouchSection.LIBRARY -> vm.showFavorites()
            TouchSection.CINEMA -> vm.openRemote("cinema")
            TouchSection.SEARCH -> vm.openSearch()
        }
    }
}
