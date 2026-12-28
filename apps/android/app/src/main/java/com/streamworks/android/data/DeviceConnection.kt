package com.streamworks.android.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged

/** VPN ativa não prova que o Tailscale está autenticado ou alcança o servidor. */
data class DeviceConnection(val online: Boolean = false, val vpn: Boolean = false, val transport: String = "Sem rede")

fun deviceConnections(context: Context) = callbackFlow {
    val manager = context.getSystemService(ConnectivityManager::class.java)
    val vpnNetworks = mutableSetOf<Network>()
    fun publish() {
        val caps = manager.getNetworkCapabilities(manager.activeNetwork)
        trySend(DeviceConnection(
            online = caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true,
            vpn = synchronized(vpnNetworks) { vpnNetworks.isNotEmpty() } ||
                caps?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true,
            transport = when {
                caps?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true -> "VPN"
                caps?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true -> "Wi-Fi"
                caps?.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) == true -> "Rede móvel"
                caps?.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) == true -> "Ethernet"
                caps != null -> "Rede disponível"
                else -> "Sem rede"
            },
        ))
    }
    val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = publish()
        override fun onLost(network: Network) = publish()
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) = publish()
    }
    val vpnCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            synchronized(vpnNetworks) { vpnNetworks.add(network) }
            publish()
        }
        override fun onLost(network: Network) {
            synchronized(vpnNetworks) { vpnNetworks.remove(network) }
            publish()
        }
    }
    manager.registerDefaultNetworkCallback(callback)
    try {
        manager.registerNetworkCallback(
            NetworkRequest.Builder().removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
                .addTransportType(NetworkCapabilities.TRANSPORT_VPN).build(),
            vpnCallback,
        )
    } catch (error: Exception) {
        manager.unregisterNetworkCallback(callback)
        throw error
    }
    publish()
    awaitClose {
        manager.unregisterNetworkCallback(callback)
        manager.unregisterNetworkCallback(vpnCallback)
    }
}.distinctUntilChanged()

/**
 * URLs do Hub preservam o prefixo configurado e nunca recebem o token do catálogo.
 * Operações do pipeline não abrem a partir do app.
 */
fun remoteHubUrl(base: String, destination: String): String? {
    if (destination !in setOf("hub", "cinema")) return null
    return ControlRoomEndpoint.normalize(base, allowCleartext = true).getOrNull()
        ?.let { "$it/app/#/$destination" }
}

/** O snapshot comprova uma sincronização passada, não disponibilidade atual. */
fun catalogConnectionLabel(base: String, origin: String, phase: String): String = when {
    base.isBlank() -> "Sem servidor. O catálogo vem das listas do aplicativo."
    phase == "FETCHING" || phase == "BUILDING" -> "Atualizando o catálogo…"
    phase == "ERROR" -> "Não foi possível atualizar o catálogo. Confira a internet e tente de novo."
    origin == "published" -> "Catálogo baixado do servidor. Para saber se ele está disponível agora, teste a conexão."
    else -> "O app está usando o catálogo salvo neste aparelho."
}
