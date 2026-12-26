package com.streamworks.android.ui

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
import androidx.compose.ui.unit.dp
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
) {
    val context = LocalContext.current
    val connections = remember(context) { deviceConnections(context.applicationContext) }
    val network = connections.collectAsStateWithLifecycle(DeviceConnection()).value
    var checking by remember(base) { mutableStateOf(false) }
    var serverResult by remember(base) { mutableStateOf<String?>(null) }
    LaunchedEffect(base, checking) {
        if (checking) {
            // Token lido fora da thread principal (Keystore); nunca exibido.
            val bearer = withContext(Dispatchers.IO) { CatalogCredentialStore(context).bearerToken() }
            serverResult = ServerReachability.check(base, bearer)
            checking = false
        }
    }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Dispositivo e servidor", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium)
        Text("${network.transport} · ${if (network.vpn) "VPN ativa" else "VPN não detectada"}", color = SW.TextSecondary)
        Text(catalogConnectionLabel(base, snapshot.origin, progress.phase.name), color = SW.TextMuted)
        // ATV-16: contagem e idade do catálogo saíram do cabeçalho da TV; quem
        // opera o aparelho lê aqui, nos dois formatos.
        Text(catalogSummary(snapshot), color = SW.TextMuted, style = MaterialTheme.typography.bodySmall)
        Text(
            "VPN ativa não confirma login no Tailscale. O endereço da máquina precisa ser acessível pelo dispositivo. " +
                "Cast exige que a TV também alcance a URL do vídeo; a VPN do celular não é compartilhada com a TV.",
            color = SW.TextMuted, style = MaterialTheme.typography.bodySmall,
        )
        OutlinedButton(modifier = Modifier.tvFocusHalo(24), onClick = {
            openExternal(context, context.packageManager.getLaunchIntentForPackage("com.tailscale.ipn")
                ?: Intent(Settings.ACTION_VPN_SETTINGS))
        }) { Text("Abrir Tailscale / configurações de VPN") }
        if (base.isNotBlank()) {
            OutlinedButton(modifier = Modifier.tvFocusHalo(24), onClick = { checking = true }, enabled = !checking || LocalFormFactor.current == FormFactor.TV) {
                Text(if (checking) "Testando conexão…" else "Testar conexão com a máquina")
            }
            serverResult?.let { Text("Último teste: $it", color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall) }
            IndexStatus(indexCapability, indexCategories, indexProbing, onRetryIndex)
            OutlinedButton(modifier = Modifier.tvFocusHalo(24), onClick = onSyncPreferences) { Text("Sincronizar favoritos com o Hub") }
            preferencesSync?.let {
                Text("Favoritos: $it", color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall)
            }
            // O Cinema abre a tela do app. Antes este botão abria o Hub no
            // navegador: na TV isso caía no seletor "Abrir com" do Android.
            if (onCinema != null) {
                OutlinedButton(modifier = Modifier.fillMaxWidth().tvFocusHalo(24), onClick = onCinema) { Text(CINEMA_BUTTON) }
            }
            Text("Hub no navegador · autenticação própria do servidor", color = SW.TextMuted, style = MaterialTheme.typography.labelMedium)
            for ((route, label) in connectionBrowserLinks(nativeCinema = onCinema != null)) {
                OutlinedButton(modifier = Modifier.fillMaxWidth().tvFocusHalo(24), onClick = {
                    remoteHubUrl(base, route)?.let { openExternal(context, Intent(Intent.ACTION_VIEW, it.toUri())) }
                }) { Text(label) }
            }
        }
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
    OutlinedButton(modifier = Modifier.tvFocusHalo(24), onClick = onRetry) { Text(INDEX_RETRY_LABEL) }
}

internal const val INDEX_RETRY_LABEL = "Verificar o índice de canais"

/**
 * Estado do índice de canais em uma frase, para quem opera o aparelho. Nulo
 * enquanto não há o que dizer (a primeira verificação ainda não começou).
 * As listas da tela ainda vêm do catálogo do aparelho em todos os casos.
 */
internal fun indexStatusLabel(capability: IndexCapability?, categories: Int, probing: Boolean): String? = when {
    probing -> "Verificando o índice de canais do servidor…"
    capability == null -> null
    capability is IndexCapability.Available -> when {
        // Resposta sem a lista (304): o índice existe, a contagem não veio.
        categories <= 0 -> "Índice de canais do servidor disponível."
        categories == 1 -> "Índice de canais do servidor disponível · 1 categoria."
        else -> "Índice de canais do servidor disponível · $categories categorias."
    }
    capability == IndexCapability.CredentialRefused ->
        "O servidor recusou o token deste aparelho ao consultar o índice de canais. " +
            "Confira o token e verifique de novo pelo botão abaixo."
    capability is IndexCapability.MobileCatalog -> when {
        capability.permanent -> "Este servidor não tem o índice de canais. O app usa o catálogo do aparelho."
        capability.error is IndexError.NotOffered ->
            "O servidor ainda não montou o índice de canais. " +
                "O app usa o catálogo do aparelho e verifica de novo na próxima atualização do catálogo."
        else ->
            "O servidor não respondeu sobre o índice de canais. " +
                "O app usa o catálogo do aparelho e verifica de novo na próxima atualização do catálogo."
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
