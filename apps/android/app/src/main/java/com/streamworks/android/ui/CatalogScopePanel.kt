package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.CATALOG_SCOPE_CHOICES
import com.streamworks.android.data.catalogScopeHint
import com.streamworks.android.data.catalogScopeLabel
import com.streamworks.android.data.catalogScopeNote
import com.streamworks.android.data.ScopeSync
import com.streamworks.android.catalog.ScopeFallback
import androidx.compose.ui.focus.FocusRequester

/**
 * ATV-14: escolha do escopo do catálogo no modo conectado. Cada opção é um
 * alvo de foco próprio (D-pad: setas mudam de opção, OK escolhe; o voltar é o
 * da tela de conexões) e também responde ao toque.
 *
 * "Em uso" marca o catálogo que está de fato na tela ([delivered], lido do
 * snapshot), não a escolha: quando os dois diferem, a opção escolhida fica
 * marcada como "Escolhida" e uma linha fixa diz o que está em uso e por quê.
 * O andamento só aparece para a sincronização que a troca de opção disparou.
 */
@Composable
internal fun CatalogScopePanel(
    preference: String,
    delivered: String,
    fallback: ScopeFallback,
    scopeSync: ScopeSync,
    progress: SyncProgress,
    onSelect: (String) -> Unit,
) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
        Text("Catálogo", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
        Text(
            "Em uso: ${catalogScopeLabel(delivered)}. ${catalogScopeHint(delivered)}",
            color = SW.TextSecondary,
            style = MaterialTheme.typography.bodySmall,
        )
        Column(Modifier.fillMaxWidth().selectableGroup(), verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
            for (choice in CATALOG_SCOPE_CHOICES) {
                val chosen = choice == preference
                val badge = catalogScopeBadge(choice, preference, delivered)
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(Radius.Card.dp))
                        .background(if (chosen) SW.GlassFillStrong else SW.GlassFill)
                        .focusHalo(Radius.Card)
                        .selectable(selected = chosen, role = Role.RadioButton) { onSelect(choice) }
                        .padding(horizontal = Space.dp16, vertical = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(catalogScopeLabel(choice), color = SW.TextPrimary, style = MaterialTheme.typography.bodyLarge)
                    badge?.let { Text(it, color = SW.VioletSoft, style = MaterialTheme.typography.labelLarge) }
                }
            }
        }
        catalogScopeSyncLabel(scopeSync, progress)?.let {
            Text(it, color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall)
        }
        catalogScopeNote(preference, delivered, fallback, scopeSync)?.let {
            Text(it, color = SW.Amber, style = MaterialTheme.typography.bodySmall)
        }
    }
}

/** Marca da opção: "Em uso" é o catálogo na tela; "Escolhida" é a opção que ainda não entrou. */
internal fun catalogScopeBadge(choice: String, preference: String, delivered: String): String? = when (choice) {
    delivered -> "Em uso"
    preference -> "Escolhida"
    else -> null
}

/** Andamento da troca de escopo em uma linha; nulo para qualquer outra sincronização. */
internal fun catalogScopeSyncLabel(scopeSync: ScopeSync, progress: SyncProgress): String? = when {
    scopeSync != ScopeSync.RUNNING -> null
    progress.phase == SyncPhase.FETCHING && progress.total > 0 ->
        "Atualizando o catálogo: ${progress.done} de ${progress.total}"
    progress.phase == SyncPhase.BUILDING -> "Organizando o catálogo…"
    else -> "Atualizando o catálogo…"
}

/**
 * Para onde o foco vai quando a ação da busca some: o primeiro resultado e,
 * sem resultado, o teclado da TV. [takeFocus] fica verdadeiro no clique.
 */
class SearchScopeFocus {
    val firstResult = FocusRequester()
    val keyboard = FocusRequester()
    var takeFocus = false
}

/**
 * Ação da busca que troca a opção "Catálogo" para todos os países e
 * sincroniza. Com [updating], o lugar mostra o andamento e não é clicável.
 */
@Composable
internal fun SearchAllCountriesAction(updating: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val shape = RoundedCornerShape(Radius.Card.dp)
    val base = modifier
        .fillMaxWidth()
        .padding(horizontal = 18.dp, vertical = Space.dp8)
        .clip(shape)
        .background(SW.GlassFillStrong)
    if (updating) {
        Column(base.padding(horizontal = Space.dp16, vertical = 14.dp)) {
            Text("Atualizando o catálogo…", color = SW.TextSecondary, style = MaterialTheme.typography.labelLarge)
        }
        return
    }
    Column(
        base
            .focusHalo(Radius.Card)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = Space.dp16, vertical = Space.dp12),
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text("Buscar em todos os países", color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge)
        Text(
            "Muda a opção Catálogo para Todos os países.",
            color = SW.TextMuted,
            style = MaterialTheme.typography.bodySmall,
        )
    }
}
