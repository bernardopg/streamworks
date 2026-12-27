package com.streamworks.android.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.BugReport
import androidx.compose.material.icons.filled.Extension
import androidx.compose.material.icons.filled.Insights
import androidx.compose.material.icons.filled.ChildCare
import androidx.compose.material.icons.filled.Church
import androidx.compose.material.icons.filled.Dns
import androidx.compose.material.icons.filled.EmojiEvents
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Newspaper
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.Radio
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.filled.Theaters
import androidx.compose.material.icons.filled.Translate
import androidx.compose.material.icons.filled.Verified
import androidx.compose.material.icons.filled.VideoLibrary
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.Text
import androidx.activity.compose.BackHandler
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.streamworks.android.catalog.Category

// Mesmos ícones por slug do Sidebar do Hub (lucide → Material).
private val CATEGORY_ICONS: Map<String, ImageVector> = mapOf(
    "destaque" to Icons.Filled.AutoAwesome,
    "esportes" to Icons.Filled.EmojiEvents,
    "noticias" to Icons.Filled.Newspaper,
    "filmes-series" to Icons.Filled.Movie,
    "infantil" to Icons.Filled.ChildCare,
    "musica" to Icons.Filled.MusicNote,
    "religiosos" to Icons.Filled.Church,
    "latam" to Icons.Filled.Translate,
    "portugues" to Icons.Filled.Radio,
    "internacional" to Icons.Filled.Public,
    "oficiais" to Icons.Filled.Verified,
    "todos" to Icons.Filled.VideoLibrary,
)

/** Contagem curta como no Hub: 1165 → 1.2k. */
internal fun compactCount(count: Int): String = when {
    count >= 1_000_000 -> "%.1fM".format(java.util.Locale.ROOT, count / 1_000_000f).replace(".0M", "M")
    count >= 1_000 -> "%.1fk".format(java.util.Locale.ROOT, count / 1_000f).replace(".0k", "k")
    else -> count.toString()
}

/**
 * Navegação no modelo do Sidebar do Hub: marca, seções e contadores.
 *
 * Controle remoto (ATV-04): aberta, a gaveta toma o foco em "Início" e o
 * prende; fechada, fica fora da tela e os itens recusam o foco (a seta para a esquerda
 * levava o foco para a gaveta invisível). Voltar fecha e devolve o foco a
 * [returnFocus], o botão que a abriu. [backEnabled] deixa o voltar com o
 * player ou a ficha quando eles estão por cima.
 */
@Composable
internal fun CatalogDrawer(
    categories: List<Category>, selectedCategory: String?, homeFocus: HomeFocus?,
    onHome: () -> Unit, onCategory: (String) -> Unit, onFavorites: () -> Unit,
    onRecents: () -> Unit, onConnection: () -> Unit, onSync: () -> Unit,
    onDiagnostics: () -> Unit,
    onCinema: () -> Unit = {}, onStats: () -> Unit = {}, onAddons: () -> Unit = {},
    onLive: (() -> Unit)? = null,
    open: Boolean = false,
    onClose: () -> Unit = {},
    returnFocus: FocusRequester? = null,
    backEnabled: Boolean = open,
) {
    val first = remember { FocusRequester() }
    val keyboard = wantsInitialFocus()
    var restoreOnClose by remember { mutableStateOf(false) }
    BackHandler(enabled = backEnabled) {
        restoreOnClose = true
        onClose()
    }
    LaunchedEffect(open) {
        if (open && keyboard) {
            repeat(FOCUS_TRAP_FRAMES) {
                withFrameNanos { }
                if (runCatching { first.requestFocus() }.getOrDefault(false)) return@LaunchedEffect
            }
        } else if (!open && restoreOnClose) {
            restoreOnClose = false
            withFrameNanos { }
            runCatching { returnFocus?.requestFocus() }
        }
    }
    // TV: a gaveta encosta na borda da tela; o conteúdo respeita a mesma área
    // segura de overscan do resto do app (48 dp nas laterais, 27 dp em cima e
    // embaixo), ou a TV corta o cabeçalho e o primeiro item.
    val tv = LocalFormFactor.current == FormFactor.TV
    ModalDrawerSheet(
        drawerContainerColor = Color(0xFA07070D),
        drawerShape = RoundedCornerShape(topEnd = 20.dp, bottomEnd = 20.dp),
        modifier = Modifier.width(if (tv) 340.dp else 300.dp),
    ) {
        Column(
            Modifier
                // Fechada, cada item recusa o foco (canFocus no DrawerItem) e a
                // busca segue para o conteúdo; cancelar a entrada aqui deixava
                // a primeira tecla sem foco nenhum (emulador API 34 do CI).
                .focusProperties { onExit = { if (open) cancelFocusChange() } }
                .focusGroup()
                .verticalScroll(rememberScrollState())
                .then(
                    if (tv) Modifier.padding(start = 40.dp, end = 12.dp, top = 27.dp, bottom = 27.dp)
                    else Modifier.padding(horizontal = 12.dp, vertical = 14.dp),
                ),
        ) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x09FFFFFF))
                    .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(16.dp))
                    .padding(12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                BrandMark(34.dp)
                Column {
                    Text("StreamWorks", color = Color.White, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold))
                    Text("SUA BIBLIOTECA", color = SW.Emerald, style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 1.8.sp))
                }
            }

            Spacer(Modifier.height(14.dp))
            DrawerItem(
                Icons.Filled.Home, "Início",
                focusable = open,
                active = selectedCategory == null && homeFocus == null,
                modifier = Modifier.focusRequester(first),
                onClick = onHome,
            )
            if (onLive != null) DrawerItem(
                Icons.Filled.PlayArrow, "Ao vivo", focusable = open,
                active = homeFocus == HomeFocus.LIVE || selectedCategory != null, onClick = onLive,
            )
            DrawerItem(Icons.Filled.Theaters, "Cinema", focusable = open, onClick = onCinema)
            DrawerItem(Icons.Filled.Insights, "Estatísticas", focusable = open, onClick = onStats)
            DrawerItem(Icons.Filled.Extension, "Addons", focusable = open, onClick = onAddons)

            SectionTitle("Pessoal")
            DrawerItem(Icons.Filled.Favorite, "Favoritos", focusable = open, active = homeFocus == HomeFocus.FAVORITES, onClick = onFavorites)
            DrawerItem(Icons.Filled.History, "Recentes", focusable = open, active = homeFocus == HomeFocus.RECENTS, onClick = onRecents)

            if (categories.isNotEmpty()) {
                SectionTitle("Categorias")
                categories.forEach { category ->
                    DrawerItem(
                        CATEGORY_ICONS[category.slug] ?: Icons.Filled.Layers,
                        category.title,
                        focusable = open,
                        count = category.count,
                        active = selectedCategory == category.slug,
                    ) { onCategory(category.slug) }
                }
            }

            SectionTitle("Sistema")
            DrawerItem(Icons.Filled.Dns, "Dispositivo e servidor", focusable = open, onClick = onConnection)
            DrawerItem(Icons.Filled.Sync, "Atualizar fontes", focusable = open, onClick = onSync)
            DrawerItem(Icons.Filled.BugReport, "Compartilhar diagnóstico", focusable = open, onClick = onDiagnostics)
        }
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(
        text.uppercase(),
        modifier = Modifier.padding(start = 10.dp, top = 18.dp, bottom = 6.dp),
        color = SW.TextFaint,
        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Black, letterSpacing = 2.2.sp),
    )
}

@Composable
private fun DrawerItem(
    icon: ImageVector,
    label: String,
    count: Int = 0,
    active: Boolean = false,
    focusable: Boolean = true,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val haptic = rememberHaptics()
    val shape = RoundedCornerShape(12.dp)
    Row(
        modifier
            .focusProperties { canFocus = focusable }
            .fillMaxWidth()
            .heightIn(min = 50.dp)
            .padding(vertical = 1.dp)
            .clip(shape)
            .then(
                if (active) Modifier.background(Color(0x24A78BFA)).border(1.dp, Color(0x40A78BFA), shape)
                else Modifier,
            )
            .focusHalo(12)
            .semantics { selected = active }
            .clickable { haptic(); onClick() }
            .padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Box(
            Modifier
                .size(26.dp)
                .clip(RoundedCornerShape(8.dp))
                .background(if (active) Color(0x26C4B5FD) else Color(0x33000000))
                .border(1.dp, if (active) Color(0x4DC4B5FD) else Color(0x1AFFFFFF), RoundedCornerShape(8.dp)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, contentDescription = null, tint = if (active) Color(0xFFEDE9FE) else SW.TextMuted, modifier = Modifier.size(15.dp))
        }
        Text(
            label,
            modifier = Modifier.weight(1f),
            color = if (active) Color.White else SW.TextSecondary,
            style = MaterialTheme.typography.labelLarge,
            maxLines = titleLines(),
            overflow = TextOverflow.Ellipsis,
        )
        if (count > 0) {
            Text(
                compactCount(count),
                modifier = Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(if (active) Color(0x40000000) else Color(0x09FFFFFF))
                    .padding(horizontal = 6.dp, vertical = 2.dp),
                color = if (active) Color(0xFFEDE9FE) else SW.TextFaint,
                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
            )
        }
    }
}
