package com.streamworks.android.addons

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build

/**
 * Permissão de rede local do Android 17 (API 37). Antes dela o sistema não
 * pergunta nada. Negada, a conexão com a rede da casa não dá erro: só expira.
 */
object LocalNetworkPermission {
    const val NAME = Manifest.permission.ACCESS_LOCAL_NETWORK

    fun needed(sdk: Int = Build.VERSION.SDK_INT): Boolean = sdk >= 37

    fun granted(context: Context, sdk: Int = Build.VERSION.SDK_INT): Boolean =
        !needed(sdk) || context.checkSelfPermission(NAME) == PackageManager.PERMISSION_GRANTED
}
