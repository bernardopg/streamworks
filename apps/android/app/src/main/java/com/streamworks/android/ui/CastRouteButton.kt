package com.streamworks.android.ui

import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.unit.dp
import androidx.mediarouter.app.MediaRouteButton
import com.google.android.gms.cast.framework.CastButtonFactory

/** Botão de Cast; some sem Google Play Services (LineageOS sem GMS). */
@Composable
fun CastRouteButton(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val castAvailable = remember {
        runCatching {
            com.google.android.gms.common.GoogleApiAvailability.getInstance()
                .isGooglePlayServicesAvailable(context) ==
                com.google.android.gms.common.ConnectionResult.SUCCESS
        }.getOrDefault(false)
    }
    if (!castAvailable) return

    // Ícone simples como os demais controles; as cores que o MediaRouter
    // exige estão no AppTheme (res/values/styles.xml).
    AndroidView(
        modifier = modifier.size(48.dp),
        factory = { ctx ->
            MediaRouteButton(ctx).apply {
                contentDescription = "Transmitir para TV ou dispositivo Google Cast"
                runCatching { CastButtonFactory.setUpMediaRouteButton(ctx, this) }
            }
        },
    )
}
