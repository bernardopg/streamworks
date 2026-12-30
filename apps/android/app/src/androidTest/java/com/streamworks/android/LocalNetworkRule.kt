package com.streamworks.android

import androidx.test.rule.GrantPermissionRule
import com.streamworks.android.addons.LocalNetworkPermission

/**
 * Para teste que abre a `MainActivity`: no Android 17 ela pede o acesso à rede
 * local ao abrir, e o diálogo do sistema por cima a deixa pausada. Assim ela
 * nunca volta a RESUMED depois de recriada nem entra em PiP. Aqui a permissão já
 * está dada, como no uso normal depois da primeira abertura.
 */
internal fun localNetworkGranted(): GrantPermissionRule =
    if (LocalNetworkPermission.needed()) GrantPermissionRule.grant(LocalNetworkPermission.NAME)
    else GrantPermissionRule.grant()
