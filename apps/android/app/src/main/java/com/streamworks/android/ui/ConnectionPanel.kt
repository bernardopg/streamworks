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
        OutlinedButton(onClick = {
            openExternal(context, context.packageManager.getLaunchIntentForPackage("com.tailscale.ipn")
                ?: Intent(Settings.ACTION_VPN_SETTINGS))
        }) { Text("Abrir Tailscale / configurações de VPN") }
        if (base.isNotBlank()) {
            OutlinedButton(onClick = { checking = true }, enabled = !checking) {
                Text(if (checking) "Testando conexão…" else "Testar conexão com a máquina")
            }
            serverResult?.let { Text("Último teste: $it", color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall) }
            OutlinedButton(onClick = onSyncPreferences) { Text("Sincronizar favoritos com o Hub") }
            preferencesSync?.let {
                Text("Favoritos: $it", color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall)
            }
            Text("Hub no navegador · autenticação própria do servidor", color = SW.TextMuted, style = MaterialTheme.typography.labelMedium)
            for ((route, label) in listOf("hub" to "Estado do servidor", "cinema" to "Cinema · filmes, séries e programas")) {
                OutlinedButton(modifier = Modifier.fillMaxWidth(), onClick = {
                    remoteHubUrl(base, route)?.let { openExternal(context, Intent(Intent.ACTION_VIEW, it.toUri())) }
                }) { Text(label) }
            }
        }
    }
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
