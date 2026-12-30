package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Space
import android.content.ActivityNotFoundException
import android.content.Intent
import androidx.core.net.toUri
import android.provider.Settings
import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import com.streamworks.android.data.ServerReachability
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.IndexCapability
import com.streamworks.android.catalog.IndexError
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.DeviceConnection
import com.streamworks.android.data.catalogConnectionLabel
import com.streamworks.android.data.deviceConnections
import com.streamworks.android.data.remoteHubUrl
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
internal fun ConnectionPanel(
    base: String,
    snapshot: CatalogSnapshot,
    progress: SyncProgress,
    preferencesSync: String? = null,
    onSyncPreferences: () -> Unit = {},
    indexCapability: IndexCapability? = null,
    indexCategories: Int = 0,
    indexProbing: Boolean = false,
    onRetryIndex: () -> Unit = {},
    onCinema: (() -> Unit)? = null,
    checkServer: suspend (android.content.Context, String) -> String = { context, address ->
        // O código de acesso fica fora da tela e é lido fora da thread principal.
        val bearer = withContext(Dispatchers.IO) { CatalogCredentialStore(context).bearerToken(address) }
        ServerReachability.check(address, bearer)
    },
) {
    val context = LocalContext.current
    val connections = remember(context) { deviceConnections(context.applicationContext) }
    val network = connections.collectAsStateWithLifecycle(DeviceConnection()).value
    var checking by remember(base) { mutableStateOf(false) }
    var serverResult by remember(base) { mutableStateOf<String?>(null) }
    LaunchedEffect(base, checking) {
        if (checking) {
            serverResult = checkServer(context, base)
            checking = false
        }
    }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
        Text("Rede e catálogo", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
        Text("${network.transport} · ${if (network.vpn) "VPN ativa" else "VPN não detectada"}", color = SW.TextSecondary)
        Text(catalogConnectionLabel(base, snapshot.origin, progress.phase.name), color = SW.TextMuted)
        // ATV-16: contagem e idade do catálogo saíram do cabeçalho da TV; quem
        // opera o aparelho lê aqui, nos dois formatos.
        Text(catalogSummary(snapshot), color = SW.TextMuted, style = MaterialTheme.typography.bodySmall)
        Text(
            if (LocalFormFactor.current == FormFactor.TV) "Se usa o Tailscale, confira se entrou na sua conta nesta TV."
            else "Para transmitir, a TV também precisa ter acesso ao vídeo. Se usa o Tailscale, confira a conta nos dois aparelhos.",
            color = SW.TextMuted, style = MaterialTheme.typography.bodySmall,
        )
        ConnectionAction("Abrir Tailscale ou ajustes de VPN") {
            openExternal(context, context.packageManager.getLaunchIntentForPackage("com.tailscale.ipn")
                ?: Intent(Settings.ACTION_VPN_SETTINGS))
        }
        if (base.isNotBlank()) {
            ConnectionAction(if (checking) "Testando conexão…" else "Testar conexão", enabled = !checking) {
                serverResult = null
                checking = true
            }
            serverResult?.let { Text("Último teste: $it", color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall) }
            IndexStatus(indexCapability, indexCategories, indexProbing, onRetryIndex)
            ConnectionAction("Atualizar favoritos com o Hub", onClick = onSyncPreferences)
            preferencesSync?.let {
                val message = when (it) {
                    "Favoritos atualizados a partir do Hub", "Favoritos enviados ao Hub", "Favoritos em dia com o Hub" -> it
                    else -> "Não foi possível atualizar os favoritos. Confira o acesso ao servidor e tente de novo."
                }
                Text(message, color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall)
            }
            // O Cinema abre a tela do app. Antes este botão abria o Hub no
            // navegador: na TV isso caía no seletor "Abrir com" do Android.
            if (onCinema != null) {
                ConnectionAction(CINEMA_BUTTON, Modifier.fillMaxWidth(), onClick = onCinema)
            }
            Text("O Hub abre no navegador e pode pedir que você entre de novo.", color = SW.TextMuted, style = MaterialTheme.typography.labelMedium)
            for ((route, label) in connectionBrowserLinks(nativeCinema = onCinema != null)) {
                ConnectionAction(label, Modifier.fillMaxWidth()) {
                    remoteHubUrl(base, route)?.let { openExternal(context, Intent(Intent.ACTION_VIEW, it.toUri())) }
                }
            }
        }
    }
}

/** Na TV o mesmo botão de Configurações mantém foco inclusive durante o teste. */
@Composable
private fun ConnectionAction(label: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    if (LocalFormFactor.current == FormFactor.TV) {
        TvSettingsAction(label) { if (enabled) onClick() }
    } else {
        OutlinedButton(modifier = modifier.tvFocusHalo(24), enabled = enabled, onClick = onClick) { Text(label) }
    }
}

/**
 * CAT-02: o que o servidor respondeu sobre o índice de canais, e o botão que
 * pergunta de novo. O texto só informa e não recebe foco. O botão fica sempre
 * no lugar, com o mesmo rótulo e habilitado: se sumisse ou desabilitasse
 * durante a verificação, o foco do controle remoto ficaria sem dono. O clique
 * durante uma verificação em curso não faz nada.
 */
@Composable
internal fun IndexStatus(capability: IndexCapability?, categories: Int, probing: Boolean, onRetry: () -> Unit) {
    indexStatusLabel(capability, categories, probing)?.let {
        Text(
            it,
            color = if (capability == IndexCapability.CredentialRefused && !probing) SW.Amber else SW.TextSecondary,
            style = MaterialTheme.typography.bodySmall,
        )
    }
    ConnectionAction(INDEX_RETRY_LABEL, enabled = !probing, onClick = onRetry)
}

internal const val INDEX_RETRY_LABEL = "Verificar canais"

/**
 * Estado do índice de canais em uma frase, para quem opera o aparelho. Nulo
 * enquanto não há o que dizer (a primeira verificação ainda não começou).
 * As listas da tela ainda vêm do catálogo do aparelho em todos os casos.
 */
internal fun indexStatusLabel(capability: IndexCapability?, categories: Int, probing: Boolean): String? = when {
    probing -> "Procurando canais no servidor…"
    capability == null -> null
    capability is IndexCapability.Available -> when {
        // Resposta sem a lista (304): o índice existe, a contagem não veio.
        categories <= 0 -> "Lista de canais disponível."
        categories == 1 -> "Lista de canais disponível · 1 categoria."
        else -> "Lista de canais disponível · $categories categorias."
    }
    capability == IndexCapability.CredentialRefused ->
        "O servidor recusou o acesso deste aparelho. " +
            "Confira o código de acesso e escolha Verificar canais."
    capability is IndexCapability.MobileCatalog -> when {
        capability.permanent -> "Este servidor não oferece uma lista de canais. O app usa o catálogo do aparelho."
        capability.error is IndexError.NotOffered ->
            "A lista ainda não está pronta. " +
                "O app usa o catálogo do aparelho e tenta de novo na próxima atualização."
        else ->
            "O servidor não respondeu. " +
                "O app usa o catálogo do aparelho e tenta de novo na próxima atualização."
    }
    else -> null
}

internal fun openExternal(context: android.content.Context, intent: Intent) {
    try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: ActivityNotFoundException) {
        Toast.makeText(context, "Nenhum aplicativo disponível para abrir este destino", Toast.LENGTH_LONG).show()
    } catch (_: SecurityException) {
        Toast.makeText(context, "O sistema não permitiu abrir este destino", Toast.LENGTH_LONG).show()
    }
}

internal const val CINEMA_BUTTON = "Cinema · filmes, séries e programas"

/** Atalhos do painel que abrem o Hub no navegador: rota do Hub e rótulo. */
internal fun connectionBrowserLinks(nativeCinema: Boolean): List<Pair<String, String>> =
    listOfNotNull("hub" to "Estado do servidor", ("cinema" to CINEMA_BUTTON).takeUnless { nativeCinema })
