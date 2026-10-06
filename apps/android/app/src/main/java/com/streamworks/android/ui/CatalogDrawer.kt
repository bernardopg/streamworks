package com.streamworks.android.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.Category

/** Navegação explícita; ações de diagnóstico não disputam espaço com o título. */
@Composable
internal fun CatalogDrawer(
    categories: List<Category>, selectedCategory: String?, homeFocus: HomeFocus?,
    onHome: () -> Unit, onCategory: (String) -> Unit, onFavorites: () -> Unit,
    onRecents: () -> Unit, onConnection: () -> Unit, onSync: () -> Unit,
    onDiagnostics: () -> Unit,
    onCinema: () -> Unit = {}, onOperations: () -> Unit = {},
) {
    ModalDrawerSheet(drawerContainerColor = SW.Ink) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("StreamWorks", modifier = Modifier.padding(16.dp), color = SW.TextPrimary, style = MaterialTheme.typography.headlineSmall)
            Text("Sua biblioteca", modifier = Modifier.padding(horizontal = 16.dp), color = SW.TextMuted)
            Spacer(Modifier.height(8.dp))
            NavigationDrawerItem(label = { Text("Início · ao vivo") }, selected = selectedCategory == null && homeFocus == null, onClick = onHome)
            NavigationDrawerItem(label = { Text("Favoritos") }, selected = homeFocus == HomeFocus.FAVORITES, onClick = onFavorites)
            NavigationDrawerItem(label = { Text("Recentes") }, selected = homeFocus == HomeFocus.RECENTS, onClick = onRecents)
            HorizontalDivider()
            categories.forEach { category ->
                NavigationDrawerItem(label = { Text("${category.title} · ${category.count}") }, selected = selectedCategory == category.slug, onClick = { onCategory(category.slug) })
            }
            HorizontalDivider()
            NavigationDrawerItem(label = { Text("Cinema") }, selected = false, onClick = onCinema)
            NavigationDrawerItem(label = { Text("Operações e validações") }, selected = false, onClick = onOperations)
            NavigationDrawerItem(label = { Text("Dispositivo e servidor") }, selected = false, onClick = onConnection)
            NavigationDrawerItem(label = { Text("Atualizar fontes") }, selected = false, onClick = onSync)
            NavigationDrawerItem(label = { Text("Compartilhar diagnóstico") }, selected = false, onClick = onDiagnostics)
        }
    }
}
